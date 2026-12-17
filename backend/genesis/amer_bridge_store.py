"""Durable transport records, separate from Genesis projects and generation state."""
import json
import logging
import hashlib
from pathlib import Path

from genesis.storage.projects import atomic_json, safe_id

LOG = logging.getLogger(__name__)


class BridgeStore:
    def __init__(self, root):
        self.root = Path(root).resolve()
        for name in ('inbox', 'receipts', 'outbox', 'state', 'diagnostics'):
            (self.root / name).mkdir(parents=True, exist_ok=True)

    def path(self, folder, identity):
        return self.root / folder / (safe_id(identity) + '.json')

    def load(self, identity):
        path = self.path('state', identity)
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None

    def records(self):
        for path in sorted((self.root / 'state').glob('*.json')):
            try:
                record = json.loads(path.read_text(encoding='utf-8'))
                if not isinstance(record, dict) or safe_id(record['submissionId']) != path.stem:
                    raise ValueError('Invalid bridge journal identity')
                safe_id(record['request']['amerProjectId'])
                if not isinstance(record['addedItemIds'], list) or not isinstance(record['state'], str):
                    raise ValueError('Invalid bridge journal receipt')
                if not isinstance(record['digest'], str) or not isinstance(record['imports'], dict):
                    raise ValueError('Invalid bridge journal request')
                if record['genesisProjectId'] is not None:
                    safe_id(record['genesisProjectId'])
                if record['queueRunId'] is not None:
                    safe_id(record['queueRunId'])
            except Exception as error:
                # One damaged transport record cannot stop unrelated submissions.
                identity = 'state-' + hashlib.sha256(path.name.encode()).hexdigest()[:32]
                diagnostic = self.path('diagnostics', identity)
                detail = {'file': path.name, 'error': str(error)}
                try:
                    if not diagnostic.exists() or json.loads(diagnostic.read_text(encoding='utf-8')) != detail:
                        atomic_json(diagnostic, detail)
                        LOG.warning('Amer bridge journal %s: %s', path.name, error)
                except Exception:
                    LOG.exception('Amer bridge journal diagnostic could not be saved')
                continue
            yield record

    def save(self, record):
        identity = record['submissionId']
        atomic_json(self.path('state', identity), record)
        receipt = {key: record.get(key) for key in (
            'submissionId', 'genesisProjectId', 'addedItemIds', 'queueRunId', 'state', 'error')}
        atomic_json(self.path('receipts', identity), receipt)

    def emit(self, record, event):
        # A receiving process keeps this file and deduplicates source + id.
        atomic_json(self.path('outbox', record['submissionId']), event)


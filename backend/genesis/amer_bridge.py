"""Opt-in same-user file transport for the existing Genesis QueueManager."""
from contextlib import asynccontextmanager
import json
import logging
from pathlib import Path
import threading

from genesis.amer_bridge_protocol import entries, request_record, terminal_event
from genesis.amer_bridge_store import BridgeStore
from genesis.contracts.projects import ProjectRecord
from genesis.jobs.manager import BusyError
from genesis.storage.projects import atomic_json, now, safe_id
from genesis.workflows.store import fingerprint

LOG = logging.getLogger(__name__)
TERMINAL = {'completed', 'failed', 'cancelled', 'interrupted'}


class AmerBridge:
    def __init__(self, projects, queue, root, *, poll_seconds=0.5):
        self.projects, self.queue, self.jobs = projects, queue, queue.jobs
        self.store = BridgeStore(root)
        self.poll_seconds = poll_seconds
        self.wake, self.closed = threading.Event(), threading.Event()
        self.lock = threading.RLock()
        self.thread = None
        self.unsubscribers = []

    def _signal(self, event=None):
        self.wake.set()

    def start(self):
        if self.thread is not None:
            return
        self.unsubscribers = [self.queue.subscribe_terminal(self._signal),
                              self.jobs.subscribe_available(self._signal)]
        self.thread = threading.Thread(target=self._loop, name='genesis-amer-files', daemon=True)
        self.thread.start()
        self.wake.set()

    def close(self):
        self.closed.set()
        self.wake.set()
        for unsubscribe in self.unsubscribers:
            unsubscribe()
        self.unsubscribers = []
        if self.thread is not None:
            self.thread.join(timeout=5)

    def _loop(self):
        while not self.closed.is_set():
            self.wake.wait(self.poll_seconds)
            self.wake.clear()
            if self.closed.is_set():
                break
            try:
                self.poll_once()
            except Exception:
                LOG.exception('Amer file transport iteration failed; Genesis generation is unchanged')

    def poll_once(self):
        with self.lock:
            for path in sorted((self.store.root / 'inbox').glob('*.json')):
                value, previous = None, None
                try:
                    value = json.loads(path.read_text(encoding='utf-8'))
                    previous = self.store.load(path.stem)
                    if previous is None:
                        self.store.save(request_record(value, path.stem))
                    elif previous['digest'] != fingerprint(value):
                        raise ValueError('A submissionId cannot be reused for different generation inputs')
                except Exception as error:
                    # These diagnostics describe transport input, not a workflow verdict.
                    try:
                        diagnostic = self.store.path('diagnostics', path.stem)
                        if not diagnostic.exists() or json.loads(diagnostic.read_text(encoding='utf-8')).get('error') != str(error):
                            LOG.warning('Amer request %s: %s', path.name, error)
                            atomic_json(diagnostic, {'error': str(error)})
                        if previous is None and isinstance(value, dict):
                            safe_id(value['amerProjectId'])
                            if safe_id(value['submissionId']) == path.stem:
                                rejected = {'submissionId': path.stem, 'request': value, 'digest': fingerprint(value),
                                            'genesisProjectId': None, 'addedItemIds': [], 'queueRunId': None,
                                            'state': 'error', 'imports': {}}
                                self._submission_error(rejected, error)
                    except Exception:
                        LOG.exception('Amer request diagnostic could not be saved')
            for record in self.store.records():
                try:
                    self._advance(record)
                except BusyError:
                    # Existing queue/GPU reservation owns admission. No timeout verdict.
                    continue
                except Exception as error:
                    LOG.exception('Amer submission %s transport error', record['submissionId'])
                    if record.get('queueRunId'):
                        # Export/reconciliation faults never change a generation result.
                        continue
                    self._submission_error(record, error)

    def _submission_error(self, record, error):
        record.update(state='error', error=str(error))
        record['submissionError'] = {
            'id': 'genesis:' + record['submissionId'] + ':submission-error', 'type': 'error',
            'source': 'genesis', 'subject': record['submissionId'],
            'projectId': record['request']['amerProjectId'],
            'data': {'state': 'error', 'outputs': [], 'error': str(error)}}
        self.store.save(record)
        self.store.emit(record, record['submissionError'])

    def _advance(self, record):
        if record['state'] == 'error':
            if not self.store.path('outbox', record['submissionId']).exists():
                self.store.emit(record, record['submissionError'])
            return
        key = 'amer:' + record['submissionId']
        if not record.get('queueRunId'):
            previous = self.queue.runs.find(key)
            if previous:
                record['queueRunId'] = previous['queue_run_id']
                record['state'] = previous['state']
                self.store.save(record)
        if record.get('queueRunId'):
            run = self.queue.get_run(record['queueRunId'])
            if record['state'] != run['state'] or record.get('error') != run.get('error'):
                record.update(state=run['state'], error=run.get('error'))
                self.store.save(record)
            if run['state'] in TERMINAL and not self.store.path('outbox', record['submissionId']).exists():
                self.store.emit(record, terminal_event(record, run, self.queue, self.projects))
            return
        owner = key
        # Same lock order as the existing production queue and operation service.
        with self.queue.lock, self.jobs.lock, self.projects.lock:
            if self.queue.active_project or self.jobs.busy_id(owner):
                if record['state'] != 'queued':
                    record['state'] = 'queued'
                    self.store.save(record)
                return
            project_id = record['genesisProjectId']
            try:
                self.projects.get(project_id)
            except FileNotFoundError:
                if record['request'].get('genesisProjectId'):
                    raise
                stamp = now()
                self.projects.save(ProjectRecord(id=project_id, name=record['request']['title'].strip(),
                                                 created_at=stamp, updated_at=stamp))
            bodies = entries(record, self.projects, self.store.save)
            self.queue.add_many(project_id, bodies, item_ids=record['addedItemIds'])
            record['state'] = 'queued'
            self.store.save(record)
            value = self.queue.start(project_id, owner=owner, submission_key=key)
            record.update(queueRunId=value.queue_run_id, state=value.state)
            self.store.save(record)
        # A fast queue can finish before the bridge binds its run receipt.
        if record['queueRunId']:
            self._signal()


def attach(app, data_root):
    """No config means no directories, thread, model call or behavior change."""
    app.state.amer_bridge = None
    config_path = Path(data_root) / 'amer-bridge.json'
    if not config_path.exists():
        return
    config = json.loads(config_path.read_text(encoding='utf-8'))
    if config.get('enabled') is not True:
        return
    root = Path(config['bridgeRoot'])
    if config.get('schemaVersion') != 1 or not root.is_absolute():
        raise ValueError('Amer bridge requires schemaVersion 1 and an absolute bridgeRoot')
    bridge = AmerBridge(app.state.projects, app.state.queue, root)
    app.state.amer_bridge = bridge
    original = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(current_app):
        async with original(current_app):
            try:
                bridge.start()
            except Exception:
                LOG.exception('Amer bridge startup failed; normal Genesis remains available')
            try:
                yield
            finally:
                try:
                    bridge.close()
                except Exception:
                    LOG.exception('Amer bridge shutdown failed; normal Genesis shutdown continues')

    app.router.lifespan_context = lifespan

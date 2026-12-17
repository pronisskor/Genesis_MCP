"""Track boundaries and paginated discovery using owned files and offline GitHub."""
import copy
import hashlib
import json
import os
from pathlib import Path
import struct
import unittest
from unittest.mock import patch
from uuid import uuid4
import zipfile

import updater as u

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = Path(os.environ.get('GENESIS_REMOTE_SYNC_EVIDENCE', ROOT / 'workspace/verification/minimax-common-update/updater')) / 'fixtures'


def asar_identity(target, track, version='0.1.1', build='20261016.1'):
    """Small real ASAR header/data fixture, not a replacement identity function."""
    contents = {'package.json': {'name': 'genesis', 'version': version},
                'dist/build-info.json': {'version': version, 'releaseTrack': track, 'buildId': build}}
    tree = {'files': {}}
    body = b''
    for name, value in contents.items():
        raw = json.dumps(value).encode()
        node = tree
        parts = name.split('/')
        for part in parts[:-1]:
            node = node['files'].setdefault(part, {'files': {}})
        node['files'][parts[-1]] = {'offset': str(len(body)), 'size': len(raw)}
        body += raw
    raw = json.dumps(tree).encode()
    header = struct.pack('<II', len(raw) + 4, len(raw)) + raw
    header += b'\0' * (-len(header) % 4)
    (target / 'resources').mkdir(parents=True, exist_ok=True)
    (target / 'resources/app.asar').write_bytes(struct.pack('<II', 4, len(header)) + header + body)
    (target / 'version').write_text('41.0.2')


def fixture(root, track):
    target = root / 'install'
    target.mkdir(parents=True)
    asar_identity(target, track)
    (target / 'Genesis.exe').write_bytes(b'old-exe')
    m = {'schemaVersion': 1, 'repository': 'pronisskor/MiniGene', 'track': track,
         'version': '0.1.2', 'buildId': '20261025.2', 'runtime': copy.deepcopy(u.RUNTIME),
         'requires': {'versions': ['0.1.1'], 'buildIds': ['20261016.1'], 'electron': '41.0.2'},
         'identityFiles': {'version': u.digest(target / 'version')},
         'files': {'Genesis.exe': {'sha256': hashlib.sha256(b'new-exe').hexdigest(), 'size': 7,
                                   'before': [u.digest(target / 'Genesis.exe')]}}}
    m['baselines'] = [{'track': track, 'version': '0.1.1', 'buildId': '20261016.1',
                       'files': {'Genesis.exe': u.digest(target / 'Genesis.exe')}}]
    raw = json.dumps(m).encode()
    archive = root / f'Genesis-{track}-0.1.2-20261025.2.zip'
    with zipfile.ZipFile(archive, 'w') as z:
        z.writestr('UPDATE_MANIFEST.json', raw)
        z.writestr('payload/Genesis.exe', b'new-exe')
    d = {key: m[key] for key in ['schemaVersion', 'repository', 'track', 'version', 'buildId', 'runtime']}
    d.update(manifestSha256=hashlib.sha256(raw).hexdigest(),
             package={'name': archive.name, 'size': archive.stat().st_size, 'sha256': u.digest(archive)})
    return target, archive, m, d


class TrackTests(unittest.TestCase):
    def setUp(self):
        self.root = EVIDENCE / uuid4().hex
        self.root.mkdir(parents=True)

    def test_installed_minimax_and_base_identity_remain_distinct(self):
        for track in ['base', 'minimax']:
            target, _, _, _ = fixture(self.root / track, track)
            self.assertEqual(u.identity(target), {'version': '0.1.1', 'buildId': '20261016.1', 'track': track})

    def test_descriptor_name_and_explicit_expected_track(self):
        for track in ['base', 'minimax']:
            _, archive, _, d = fixture(self.root / track, track)
            self.assertEqual(u.validate_descriptor(d, track)['package']['name'], archive.name)
            other = 'minimax' if track == 'base' else 'base'
            with self.assertRaises(u.UpdateError):
                u.validate_descriptor(d, other)
            wrong = copy.deepcopy(d)
            wrong['package']['name'] = f'Genesis-{other}-0.1.2-20261025.2.zip'
            with self.assertRaises(u.UpdateError):
                u.validate_descriptor(wrong)

    def test_stage_rejects_other_track_in_both_directions_before_pending(self):
        for installed, incoming in [('base', 'minimax'), ('minimax', 'base')]:
            target, _, _, _ = fixture(self.root / (installed+'-target'), installed)
            _, archive, m, d = fixture(self.root / (installed+'-incoming'), incoming)
            # Program preimage is deliberately identical: track must protect it.
            cache = self.root / f'cache-{installed}'
            with self.assertRaisesRegex(u.UpdateError, '[Tt]rack'):
                u.stage_update(target, cache, archive, d)
            self.assertFalse((cache / 'pending.json').exists())
            self.assertEqual((target / 'Genesis.exe').read_bytes(), b'old-exe')

    def test_baseline_track_cannot_disagree_with_release(self):
        target, _, m, d = fixture(self.root, 'base')
        m['baselines'][0]['track'] = 'minimax'
        with self.assertRaisesRegex(u.UpdateError, '[Tt]rack'):
            u.validate_manifest(m, d)

    def test_pending_track_tampering_is_rejected(self):
        target, archive, _, d = fixture(self.root, 'minimax')
        cache = self.root / 'cache'
        u.stage_update(target, cache, archive, d)
        pending = u.load_json(cache / 'pending.json')
        self.assertEqual(pending['track'], 'minimax')
        pending['track'] = 'base'
        u.write_json(cache / 'pending.json', pending)
        with self.assertRaisesRegex(u.UpdateError, '[Tt]rack'):
            u.pending_package(target, cache)

    def test_actual_apply_checks_track_after_replacement_and_rolls_back(self):
        target, archive, m, d = fixture(self.root, 'base')
        stage = self.root / 'stage'
        u.unpack_verified(archive, d, stage)
        real_copy = u.copy_atomic
        def replace(source, destination, **kwargs):
            real_copy(source, destination, **kwargs)
            if Path(destination) == target / 'Genesis.exe' and Path(source).is_relative_to(stage):
                asar_identity(target, 'minimax', '0.1.2', '20261025.2')
        with patch.object(u, 'copy_atomic', side_effect=replace):
            with self.assertRaises(u.UpdateError):
                u.transaction(target, stage, m, self.root / 'cache/transactions/owned')
        self.assertEqual((target / 'Genesis.exe').read_bytes(), b'old-exe')
        journal = u.load_json(self.root / 'cache/transactions/owned/journal.json')
        self.assertEqual(journal['track'], 'base')
        self.assertEqual(journal['state'], 'rolled_back')

    def test_journal_track_disagreement_blocks_recovery(self):
        target, archive, m, d = fixture(self.root, 'base')
        stage = self.root / 'stage'
        u.unpack_verified(archive, d, stage)
        tx = self.root / 'cache/transactions/owned'
        u.transaction(target, stage, m, tx, identity=False)
        journal = u.load_json(tx / 'journal.json')
        journal['track'] = 'minimax'
        u.write_json(tx / 'journal.json', journal)
        with self.assertRaisesRegex(u.UpdateError, '[Tt]rack'):
            u.rollback(target, tx)
        self.assertEqual((target / 'Genesis.exe').read_bytes(), b'new-exe')

    def test_minimax_discovery_reads_past_a_full_page_of_base_releases(self):
        target, archive, _, d = fixture(self.root, 'minimax')
        requested = []
        descriptor = json.dumps(d).encode()
        def asset(asset_id, name, raw):
            return {'id': asset_id, 'name': name, 'url': u.API + f'/releases/assets/{asset_id}',
                    'digest': 'sha256:' + hashlib.sha256(raw).hexdigest(), 'size': len(raw)}
        release = {'tag_name': 'minimax-v0.1.2-20261025.2', 'draft': False, 'prerelease': False,
                   'assets': [asset(1, 'minimax-update.json', descriptor), asset(2, archive.name, archive.read_bytes())]}
        def fetch(url, destination, limit, token, expected_size=None, expected_sha=None, **kwargs):
            requested.append(url)
            if url == u.API + '/releases?per_page=30&page=1':
                raw = json.dumps([{'tag_name': 'base-v0.1.2-20261025.9', 'draft': False, 'prerelease': False}] * 30).encode()
            elif url == u.API + '/releases?per_page=30&page=2':
                raw = json.dumps([release]).encode()
            elif url == u.API + '/releases/assets/1': raw = descriptor
            elif url == u.API + '/releases/assets/2': raw = archive.read_bytes()
            else: raise AssertionError('Unexpected offline request: ' + url)
            if expected_size is not None: self.assertEqual(len(raw), expected_size)
            if expected_sha is not None: self.assertEqual(hashlib.sha256(raw).hexdigest(), expected_sha)
            Path(destination).write_bytes(raw)
        cache = self.root / 'cache'
        u.check_github(target, cache, token_provider=lambda: 'fixture-only', fetch=fetch)
        self.assertIn(u.API + '/releases?per_page=30&page=2', requested)
        self.assertEqual(u.load_json(cache / 'pending.json')['track'], 'minimax')
        self.assertEqual((target / 'Genesis.exe').read_bytes(), b'old-exe')


if __name__ == '__main__': unittest.main(verbosity=2)

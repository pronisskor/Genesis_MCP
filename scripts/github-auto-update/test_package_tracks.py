"""Real program packaging and build stamp contracts; owned files only."""
import copy
import json
import os
from pathlib import Path
import subprocess
import unittest
from uuid import uuid4

import package as p
import updater as u
from prepare_previous import prepare
from test_tracks import asar_identity

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = Path(os.environ.get('GENESIS_REMOTE_SYNC_EVIDENCE', ROOT / 'workspace/verification/minimax-common-update/updater')) / 'package-fixtures'


class PackageTrackTests(unittest.TestCase):
    def setUp(self):
        self.root = EVIDENCE / uuid4().hex
        self.root.mkdir(parents=True)

    def build(self, track, current_track=None, version='0.1.2'):
        base = self.root / 'baseline'
        asar_identity(base, current_track or track, version, '20261025.1')
        for name in ['Genesis.exe', *p.IDENTITIES]:
            file = base / name
            file.parent.mkdir(parents=True, exist_ok=True)
            if not file.exists(): file.write_bytes(b'owned-runtime-or-program')
        build = self.root / 'build'
        program = build / 'program'
        program.mkdir(parents=True)
        (program / 'Genesis.exe').write_bytes(b'new-program')
        asar_identity(program, track, '0.1.2', '20261025.2')
        (program / 'version').unlink()
        files = {name: u.digest(program / name) for name in ['Genesis.exe', 'resources/app.asar']}
        u.write_json(build / 'BUILD.json', {'passed': True, 'program': str(program), 'version': '0.1.2',
                      'buildId': '20261025.2', 'track': track, 'files': files})
        return base, build

    def test_minimax_requires_explicit_same_track_seed_and_reconstructs_program_only(self):
        base, build = self.build('minimax')
        with self.assertRaises(u.UpdateError): p.package(base, build, track='minimax')
        d = p.package(base, build, track='minimax', seed_baseline=True)
        self.assertEqual(d['track'], 'minimax')
        self.assertEqual(d['package']['name'], 'Genesis-minimax-0.1.2-20261025.2.zip')
        self.assertEqual(set(f.name for f in (build / 'assets').iterdir()), {
            'Genesis-minimax-0.1.2-20261025.2.zip', 'Genesis-minimax-bootstrap-0.1.2-20261025.2.zip',
            'minimax-update.json', 'minimax-program-inventory.json', 'SHA256SUMS.txt'})
        previous = prepare(build / 'assets', self.root / 'previous', track='minimax')
        self.assertFalse((previous / 'resources/runtime').exists())
        self.assertEqual(u.read_asar_json(previous / 'resources/app.asar', 'dist/build-info.json')['releaseTrack'], 'minimax')
        before = u.load_json(build / 'verified-archive/manifest.json')
        self.assertEqual(before['baselines'][0]['track'], 'minimax')
        self.assertEqual(set(before['files']), {'Genesis.exe', 'resources/app.asar'})

    def test_seed_flag_never_turns_base_into_minimax(self):
        base, build = self.build('minimax', current_track='base')
        with self.assertRaisesRegex(u.UpdateError, '[Tt]rack'):
            p.package(base, build, track='minimax', seed_baseline=True)
        self.assertFalse((build / 'assets').exists())

    def test_build_receipt_track_cannot_be_overridden_by_packager(self):
        base, build = self.build('base', version='0.1.1')
        with self.assertRaisesRegex(u.UpdateError, '[Tt]rack'):
            p.package(base, build, track='minimax', seed_baseline=True)

    def test_base_011_default_names_and_legacy_baseline_are_preserved(self):
        base, build = self.build('base', version='0.1.1')
        d = p.package(base, build)
        self.assertEqual(d['package']['name'], 'Genesis-base-0.1.2-20261025.2.zip')
        self.assertTrue((build / 'assets/base-update.json').is_file())
        previous = prepare(build / 'assets', self.root / 'previous')
        self.assertTrue((previous / 'Genesis.exe').is_file())

    def test_stamp_defaults_base_and_rejects_unknown_track(self):
        env = {key: value for key, value in os.environ.items() if key not in
               {'GENESIS_RELEASE_TRACK', 'GH_TOKEN', 'GITHUB_TOKEN', 'GENESIS_SESSION_TOKEN'}}
        env['GENESIS_BUILD_ID'] = '20261025.7'
        (self.root / 'dist').mkdir()
        (self.root / 'dist/index.html').write_text('owned stamp fixture')
        (self.root / 'package.json').write_text('{"version":"0.1.2"}')
        for track, expected in [(None, 'base'), ('minimax', 'minimax'), ('wrong', None)]:
            current = {**env, **({'GENESIS_RELEASE_TRACK': track} if track else {})}
            result = subprocess.run(['node', str(ROOT / 'scripts/stamp-app-preferences-build.mjs')],
                                    cwd=self.root, env=current, capture_output=True)
            self.assertEqual(result.returncode == 0, expected is not None, result.stderr.decode())
            if expected: self.assertEqual(u.load_json(self.root / 'dist/build-info.json')['releaseTrack'], expected)
        # Avoid matching production package protection with an owned fixture name.
        (self.root / 'package.json').rename(self.root / 'fixture-package.json')


if __name__ == '__main__': unittest.main(verbosity=2)

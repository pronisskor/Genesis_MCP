"""Exercise the release modes without posting or changing a GitHub release."""
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import URLError


root = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location('mcp_release', root / 'scripts/mcp/distribution/publish.py')
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)


class PublishTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        # Match the resolved output directory used by the release CLI, including Windows short paths.
        self.output = Path(directory.name).resolve()
        self.commit = '1' * 40
        self.version = '0.9.1'
        self.archive = self.output / f'Genesis-MCP-{self.version}-program.zip'
        self.archive.write_bytes(b'Program ZIP fixture')
        self.setup = self.output / f'Genesis-MCP-{self.version}-Setup.exe'
        self.setup.write_bytes(b'Installer fixture')
        program = self.output / 'program/app'
        resources = program / 'resources'
        resources.mkdir(parents=True)
        identity = {
            'product': 'com.genesis.mcp', 'repository': publisher.REPOSITORY, 'track': 'mcp',
            'version': self.version, 'buildId': 'build-fixture', 'automatic_updates': True,
        }
        (resources / 'update-release.json').write_text(json.dumps(identity), encoding='utf-8')
        (self.output / 'BUILD.json').write_text(json.dumps({
            **identity, 'program': str(program), 'zip': str(self.archive), 'setup': str(self.setup),
            'program_bytes': self.archive.stat().st_size, 'program_sha256': publisher.digest(self.archive),
            'setup_sha256': publisher.digest(self.setup),
        }), encoding='utf-8')
        (self.output / 'RELEASE_NOTES.md').write_text('Release notes fixture', encoding='utf-8')

    def publish(self, *, include_setup):
        with patch.object(publisher, 'public_repo'), \
                patch.object(publisher, 'api', side_effect=[{'object': {'sha': self.commit}},
                                                             {'id': 7}, {'object': {'sha': self.commit}}]), \
                patch.object(publisher, 'publish', return_value={'id': 7}) as post:
            proof = publisher.publish_program('fixture-auth', self.output, self.commit, include_setup=include_setup)
        self.assertEqual(proof['source_commit'], self.commit)
        self.assertEqual(post.call_args.args[1], f'v{self.version}')
        return post.call_args.args[5]

    def test_update_mode_publishes_the_update_without_needing_the_installer(self):
        self.setup.unlink()
        files = self.publish(include_setup=False)
        self.assertEqual(files, [
            self.archive, self.output / 'mcp-program-update.json',
            self.output / 'autoupdate/SHA256SUMS.txt',
        ])
        descriptor = json.loads(files[1].read_bytes())
        self.assertEqual(files[1].read_bytes(), json.dumps(descriptor, indent=2).encode('utf-8'))
        self.assertEqual(descriptor['payload']['url'],
                         f'https://github.com/{publisher.REPOSITORY}/releases/download/v{self.version}/{self.archive.name}')
        self.assertEqual(descriptor['payload']['sha256'], publisher.digest(self.archive))
        self.assertEqual(descriptor['payload']['bytes'], self.archive.stat().st_size)
        self.assertEqual([line.split()[1] for line in files[2].read_text().splitlines()],
                         [file.name for file in files[:2]])

    def test_program_mode_keeps_the_installer_and_uses_its_own_checksums(self):
        files = self.publish(include_setup=True)
        self.assertEqual(files, [
            self.setup, self.archive, self.output / 'mcp-program-update.json',
            self.output / 'SHA256SUMS.txt',
        ])
        self.assertEqual([line.split()[1] for line in files[3].read_text().splitlines()],
                         [file.name for file in files[:3]])

    def test_manual_policy_keeps_the_update_channel_enabled(self):
        file = self.output / 'program/app/resources/update-release.json'
        identity = json.loads(file.read_bytes())
        identity.update(automatic_updates=False, updates_enabled=True, update_policy='manual')
        file.write_text(json.dumps(identity), encoding='utf-8')
        self.assertIn(self.setup, self.publish(include_setup=True))

    def test_disabled_update_channel_is_rejected(self):
        file = self.output / 'program/app/resources/update-release.json'
        identity = json.loads(file.read_bytes())
        identity.update(automatic_updates=False, updates_enabled=False, update_policy='manual')
        file.write_text(json.dumps(identity), encoding='utf-8')
        with self.assertRaises(AssertionError):
            self.publish(include_setup=True)

    def test_public_download_retries_a_transient_connection_failure(self):
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 206
        response.headers = {'Content-Range': 'bytes 0-0/64'}
        response.read.return_value = b'x'
        asset = {'browser_download_url': 'https://github.com/release-file', 'size': 64}
        with patch.object(publisher, 'urlopen', side_effect=[URLError('temporary'), response]) as open_url, \
                patch.object(publisher.time, 'sleep') as sleep:
            publisher.anonymous_asset(asset)
        self.assertEqual(open_url.call_count, 2)
        sleep.assert_called_once_with(2)

    def test_latest_verification_waits_for_public_feed_propagation(self):
        with patch.object(publisher, 'api', side_effect=[{'id': 6}, {'id': 7}]) as api, \
                patch.object(publisher.time, 'sleep') as sleep:
            publisher.verify_latest(7)
        self.assertEqual(api.call_count, 2)
        sleep.assert_called_once_with(1)

    def test_new_program_release_requires_usage_notes_before_creating_draft(self):
        tag = f'v{self.version}'
        for notes in ('Release notes fixture', '## MCP 사용 변경\n\n## 기타\n- 다른 변경'):
            with self.subTest(notes=notes), patch.object(publisher, 'api', return_value=[]) as api:
                with self.assertRaisesRegex(ValueError, 'MCP 사용 변경'):
                    publisher.publish('fixture-auth', tag, self.commit, 'Test release', notes, [self.archive])
                self.assertEqual(api.call_count, 1)
                self.assertEqual(api.call_args.args[0], 'GET')

    def test_program_draft_publishes_versioned_usage_guide(self):
        tag = f'v{self.version}'
        asset = {'name': self.archive.name, 'digest': 'sha256:' + publisher.digest(self.archive)}
        public = {'id': 7, 'tag_name': tag, 'target_commitish': self.commit,
                  'draft': False, 'prerelease': False, 'assets': [asset],
                  'html_url': 'https://github.com/example/release'}
        notes = '## MCP 사용 변경\n\n- 사용 방법 변경 없음.'
        with patch.object(publisher, 'api', side_effect=[[{**public, 'draft': True}], public, public]) as api, \
                patch.object(publisher, 'upload'), patch.object(publisher, 'anonymous_asset'):
            publisher.publish('fixture-auth', tag, self.commit, 'Test release', notes, [self.archive])
        method, _, _, changes = api.call_args_list[1].args
        self.assertEqual(method, 'PATCH')
        self.assertIn(notes, changes['body'])
        self.assertIn(f'/blob/{tag}/docs/mcp/client-setup.md', changes['body'])

    def test_published_program_can_be_reverified_with_its_original_notes(self):
        tag = f'v{self.version}'
        asset = {'name': self.archive.name, 'digest': 'sha256:' + publisher.digest(self.archive)}
        public = {'id': 7, 'tag_name': tag, 'target_commitish': self.commit,
                  'draft': False, 'prerelease': False, 'assets': [asset],
                  'html_url': 'https://github.com/example/release'}
        with patch.object(publisher, 'api', side_effect=[[public], public]) as api, \
                patch.object(publisher, 'upload'), patch.object(publisher, 'anonymous_asset'):
            publisher.publish('fixture-auth', tag, self.commit, 'Test release', 'Earlier notes', [self.archive])
        self.assertEqual([call.args[0] for call in api.call_args_list], ['GET', 'GET'])


if __name__ == '__main__':
    unittest.main()

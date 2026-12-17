import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from genesis.runtime import minigene_support as support


class SupportTests(unittest.TestCase):
    def fixture(self, root, extra=None):
        files = {'engines/h3/provider.py': b'# h3',
                 'notices/internal-engines/NOTICE.md': b'# h3 notice'}
        files.update(extra or {})
        inventory = json.dumps({'files': {name: {'size': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}
                                          for name, raw in files.items()}}, sort_keys=True).encode()
        archive = root / 'support.zip'
        with zipfile.ZipFile(archive, 'w') as out:
            out.writestr('SUPPORT.json', inventory)
            for name, raw in files.items(): out.writestr(name, raw)
        descriptor = {'schema_version': 2, 'repository': 'pronisskor/Genesis_newPY', 'archive': support.ARCHIVE,
                      'sha256': hashlib.sha256(archive.read_bytes()).hexdigest(), 'bytes': archive.stat().st_size,
                      'inventory_sha256': hashlib.sha256(inventory).hexdigest(), 'python_abi': 'cp313'}
        resources = root / 'resources'
        config = resources / 'backend/genesis/runtime/resources/minigene-support.json'
        config.parent.mkdir(parents=True); config.write_text(json.dumps(descriptor))
        return resources, archive, descriptor

    def test_install_is_confined_reusable_and_preserves_existing_runtime(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); resources, archive, descriptor = self.fixture(root)
            (resources / 'runtime').mkdir(); (resources / 'runtime/python.exe').write_bytes(b'keep')
            self.assertIsNone(support.selected_root(resources))
            selected = support.install(resources, archive=archive)
            self.assertEqual(selected, support.selected_root(resources))
            self.assertEqual(support.install(resources, archive=archive), selected)
            self.assertEqual((resources / 'runtime/python.exe').read_bytes(), b'keep')
            self.assertTrue((selected / 'engines/h3/provider.py').is_file())

    def test_path_escape_and_model_weights_are_rejected(self):
        for name in ('../escape.py', 'engines/qwen/main.py', 'qwen-dependencies/package.py', 'engines/h3/models/weights.safetensors', 'runtime/python.exe'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temp:
                resources, archive, _ = self.fixture(Path(temp), {name: b'bad'})
                with self.assertRaises(ValueError): support.install(resources, archive=archive)
                self.assertIsNone(support.selected_root(resources))

    def test_archive_digest_failure_never_activates_or_overwrites(self):
        with tempfile.TemporaryDirectory() as temp:
            resources, archive, _ = self.fixture(Path(temp))
            with archive.open('ab') as stream: stream.write(b'changed')
            with self.assertRaises(ValueError): support.install(resources, archive=archive)
            self.assertIsNone(support.selected_root(resources))

    def test_local_changes_are_preserved_and_reported(self):
        with tempfile.TemporaryDirectory() as temp:
            resources, archive, _ = self.fixture(Path(temp))
            selected = support.install(resources, archive=archive)
            self.assertEqual(support.selected_root(resources), selected)
            file = selected / 'engines/h3/provider.py'; file.write_bytes(b'local change')
            with self.assertRaises(ValueError): support.install(resources, archive=archive)
            self.assertEqual(file.read_bytes(), b'local change')
            self.assertIsNone(support.selected_root(resources))

    def test_another_repository_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            resources, archive, descriptor = self.fixture(Path(temp))
            descriptor['repository'] = 'pronisskor/Genesis'
            (resources / 'backend/genesis/runtime/resources/minigene-support.json').write_text(json.dumps(descriptor))
            with self.assertRaises(ValueError): support.install(resources, archive=archive)


if __name__ == '__main__': unittest.main()

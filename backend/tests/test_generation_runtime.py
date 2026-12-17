"""CPU fixtures check runtime identity without importing generation libraries."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from genesis.runtime.generation import ProviderContext, legacy_context, validate_runtime_context, context_from_environment


def fixture(root):
    root.mkdir(parents=True)
    files = {}
    for name in ('python.exe', 'python313.dll', 'python313.zip', 'python313._pth'):
        data = name.encode()
        (root / name).write_bytes(data)
        files[name] = hashlib.sha256(data).hexdigest()
    inventory = ''.join(f'{digest}  {name}\n' for name, digest in files.items()).encode()
    (root / 'FILES.sha256').write_bytes(inventory)
    manifest = {'schema_version': 1, 'runtime_id': 'cp313-torch210-cu130-v1',
                'python_version': '3.13.18', 'python_abi': 'cp313', 'platform': 'win_amd64',
                'python_executable': 'python.exe', 'identity_files': files,
                'inventory': {'path': 'FILES.sha256', 'sha256': hashlib.sha256(inventory).hexdigest()}}
    return save(root, manifest), manifest


def save(root, manifest):
    path = root / 'generation-runtime.json'
    path.write_text(json.dumps(manifest), encoding='utf-8')
    return ProviderContext('common', str(root / 'python.exe'), str(root), str(path),
                           hashlib.sha256(path.read_bytes()).hexdigest())


class GenerationRuntimeTests(unittest.TestCase):
    def test_absent_context_preserves_legacy_without_gpu_import(self):
        import sys
        before = set(sys.modules)
        with patch.dict('os.environ', {}, clear=True):
            self.assertEqual(context_from_environment(), legacy_context())
        self.assertNotIn('torch', set(sys.modules) - before)

    def test_pinned_common_identity_and_actual_interpreter(self):
        with TemporaryDirectory() as tmp:
            context, _ = fixture(Path(tmp) / 'runtime')
            self.assertEqual(validate_runtime_context(context, actual_executable=context.python_executable), context)
            with self.assertRaisesRegex(ValueError, 'interpreter'):
                validate_runtime_context(context, actual_executable=str(Path(tmp) / 'other.exe'))

    def test_explicit_invalid_context_never_falls_back(self):
        for raw in ('', '{}', '{"mode":"common"}', '{broken', '{"mode":"legacy","python_executable":"other"}'):
            with self.subTest(raw=raw), patch.dict('os.environ', {'GENESIS_GENERATION_RUNTIME_CONTEXT': raw}, clear=True):
                with self.assertRaises(ValueError):
                    context_from_environment()

    def test_wrong_manifest_id_abi_version_and_missing_identity_are_rejected(self):
        cases = [('runtime_id', 'other'), ('python_abi', 'cp312'), ('python_version', '3.13.17'),
                 ('platform', 'win32'), ('python_executable', '../python.exe')]
        with TemporaryDirectory() as tmp:
            context, original = fixture(Path(tmp) / 'runtime')
            for key, value in cases:
                with self.subTest(key=key):
                    candidate = save(Path(context.runtime_root), original | {key: value})
                    with self.assertRaises(ValueError):
                        validate_runtime_context(candidate, actual_executable=context.python_executable)
            candidate = save(Path(context.runtime_root), original | {'identity_files': {}})
            with self.assertRaises(ValueError):
                validate_runtime_context(candidate, actual_executable=context.python_executable)

    def test_manifest_identity_and_inventory_tampering_are_independent_failures(self):
        for name in ('generation-runtime.json', 'python313._pth', 'FILES.sha256'):
            with self.subTest(name=name), TemporaryDirectory() as tmp:
                context, _ = fixture(Path(tmp) / 'runtime')
                with (Path(context.runtime_root) / name).open('ab') as stream:
                    stream.write(b'changed')
                with self.assertRaises(ValueError):
                    validate_runtime_context(context, actual_executable=context.python_executable)

    def test_paths_cannot_escape_or_point_to_links(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / 'runtime'
            context, manifest = fixture(root)
            for relative in ('../outside', 'C:/outside', '\\outside', 'folder/../python.exe'):
                candidate = save(root, manifest | {'inventory': {'path': relative, 'sha256': '0' * 64}})
                with self.subTest(relative=relative), self.assertRaises(ValueError):
                    validate_runtime_context(candidate, actual_executable=context.python_executable)
            try:
                (root / 'linked').symlink_to(root / 'python.exe')
            except OSError:
                return  # Windows without symlink privilege: traversal tests still run.
            candidate = save(root, manifest | {'identity_files': manifest['identity_files'] | {'linked': manifest['identity_files']['python.exe']}})
            with self.assertRaises(ValueError):
                validate_runtime_context(candidate, actual_executable=context.python_executable)

    def test_create_app_revalidates_context_before_creating_data_and_checks_actual_abi(self):
        from genesis.api.app import create_app
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            context, _ = fixture(root / 'runtime')
            data = root / 'data'
            with self.assertRaisesRegex(ValueError, 'interpreter'):
                create_app(data, 'test', runtime=context)
            self.assertFalse(data.exists())
            with patch('sys.executable', context.python_executable), patch('sys.version_info', (3, 12, 0)):
                with self.assertRaisesRegex(ValueError, 'ABI'):
                    create_app(data, 'test', runtime=context)
            self.assertFalse(data.exists())
            with patch('sys.executable', context.python_executable), patch('sys.version_info', (3, 13, 18)):
                app = create_app(data, 'test', runtime=context)
            try:
                self.assertIs(app.state.generation_runtime, context)
                self.assertIs(app.state.video_providers.runtime, context)
            finally:
                app.state.queue.shutdown()
                app.state.jobs.shutdown()

    def test_windows_without_abiflags_rejects_resigned_free_threaded_interpreter(self):
        import sys
        import sysconfig
        with TemporaryDirectory() as tmp:
            # The pinned declaration still claims ordinary cp313, while the running
            # interpreter reports a free-threaded build with no Windows abiflags.
            context, _ = fixture(Path(tmp) / 'runtime')
            with patch('sys.executable', context.python_executable), patch('sys.version_info', (3, 13, 18)), \
                    patch.dict(sys.__dict__), patch.object(sysconfig, 'get_config_var', return_value=1) as get_config:
                sys.__dict__.pop('abiflags', None)
                self.assertFalse(hasattr(sys, 'abiflags'))
                with self.assertRaisesRegex(ValueError, 'ABI|GIL'):
                    validate_runtime_context(context)
                get_config.assert_called_once_with('Py_GIL_DISABLED')
                get_config.return_value = 0
                self.assertEqual(validate_runtime_context(context), context)

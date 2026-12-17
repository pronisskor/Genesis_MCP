"""CPU coverage of the optional kernel boundary; CUDA is tested separately."""
import os
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'backend'))


class KernelScopeTests(unittest.TestCase):
    def test_import_and_disabled_scope_do_not_import_torch_or_create_cache(self):
        program = """
import sys
from pathlib import Path
import importlib.util
spec = importlib.util.spec_from_file_location('isolated_gguf_kernels', sys.argv[2])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
scoped_dequantization = module.scoped_dequantization
with scoped_dequantization(Path(sys.argv[1])) as state:
    assert not state['enabled']
with scoped_dequantization(None, enabled=True) as state:
    assert not state['enabled']
assert 'torch' not in sys.modules and 'triton' not in sys.modules
assert not Path(sys.argv[1]).exists()
"""
        folder = ROOT / 'workspace/verification/generation-observability/TASK-02/kernel/cpu-uncreated'
        env = dict(os.environ, PYTHONPATH=str(ROOT / 'backend'), PYTHONDONTWRITEBYTECODE='1')
        source = ROOT / 'backend/ltx_py_engine/generation/ltx_common/gguf_kernels.py'
        value = subprocess.run([sys.executable, '-B', '-c', program, str(folder), str(source)],
                               env=env, capture_output=True, text=True)
        self.assertEqual(value.returncode, 0, value.stderr)

    def test_enabled_cpu_fallback_restores_function_environment_and_tempdir(self):
        import torch
        from diffusers.quantizers.gguf import utils
        from ltx_py_engine.generation.ltx_common import gguf_kernels as kernels
        original, before_temp = utils.dequantize_gguf_tensor, tempfile.tempdir
        keys = ('TRITON_CACHE_DIR', 'TRITON_DUMP_DIR', 'TRITON_OVERRIDE_DIR', 'TEMP', 'TMP', 'TMPDIR')
        before = {key: os.environ.get(key) for key in keys}
        folder = ROOT / 'workspace/verification/generation-observability/TASK-02/kernel/cpu-scope'
        tensor = torch.arange(8)
        prior_triton = sys.modules.get('triton')
        with self.assertRaisesRegex(ValueError, 'scope exit'), kernels.scoped_dequantization(folder, enabled=True) as state:
            self.assertEqual(os.environ['TRITON_CACHE_DIR'], str(folder.resolve() / 'compiled'))
            self.assertIs(utils.dequantize_gguf_tensor(tensor), tensor)
            self.assertIsNone(kernels.dequantize_for_compute(tensor, torch.bfloat16))
            self.assertIs(sys.modules.get('triton'), prior_triton)
            raise ValueError('scope exit')
        self.assertIs(utils.dequantize_gguf_tensor, original)
        self.assertEqual(tempfile.tempdir, before_temp)
        self.assertEqual({key: os.environ.get(key) for key in keys}, before)
        self.assertEqual(state['candidate_calls'], 0)
        self.assertFalse(torch.cuda.is_initialized())

    def test_dispatch_is_current_context_only_and_nested_disabled_scope_is_native(self):
        import torch
        from diffusers.quantizers.gguf import utils
        from ltx_py_engine.generation.ltx_common import gguf_kernels as kernels
        tensor = torch.ones(8, dtype=torch.float16)
        candidate = tensor * 2
        folder = ROOT / 'workspace/verification/generation-observability/TASK-02/kernel/cpu-context'
        outside = []
        original = utils.dequantize_gguf_tensor
        with patch.object(kernels, '_eligible', return_value=True), patch.object(kernels, '_launch', return_value=candidate), \
                kernels.scoped_dequantization(folder, enabled=True):
            self.assertIs(utils.dequantize_gguf_tensor(tensor), candidate)
            worker = threading.Thread(target=lambda: outside.append(utils.dequantize_gguf_tensor(tensor)))
            worker.start(); worker.join()
            self.assertIs(outside[0], tensor)
            with kernels.scoped_dequantization(folder, enabled=False):
                self.assertIs(utils.dequantize_gguf_tensor(tensor), tensor)
            self.assertIs(utils.dequantize_gguf_tensor(tensor), candidate)
        self.assertIs(utils.dequantize_gguf_tensor, original)

    def test_compile_failure_falls_back_once_but_oom_is_not_hidden(self):
        import torch
        from diffusers.quantizers.gguf import utils
        from ltx_py_engine.generation.ltx_common import gguf_kernels as kernels
        tensor = torch.ones(8, dtype=torch.float16)
        folder = ROOT / 'workspace/verification/generation-observability/TASK-02/kernel/cpu-fallback'
        with patch.object(kernels, '_PROCESS_FAILURE', None), patch.object(kernels, '_eligible', return_value=True), \
                patch.object(kernels, '_launch', side_effect=RuntimeError('owned compilation failure')) as launch, \
                kernels.scoped_dequantization(folder, enabled=True) as state:
            self.assertIs(utils.dequantize_gguf_tensor(tensor), tensor)
            self.assertIs(utils.dequantize_gguf_tensor(tensor), tensor)
            self.assertEqual(launch.call_count, 1)
            self.assertIn('owned compilation failure', state['first_error'])
        for error in (torch.OutOfMemoryError('owned OOM'), RuntimeError('CUDA error: illegal memory access')):
            with patch.object(kernels, '_PROCESS_FAILURE', None), patch.object(kernels, '_eligible', return_value=True), \
                    patch.object(kernels, '_launch', side_effect=error), kernels.scoped_dequantization(folder, enabled=True):
                with self.assertRaises(type(error)):
                    utils.dequantize_gguf_tensor(tensor)

    def test_ffn_direct_bf16_preserves_once_cache_and_restores_forwards(self):
        import torch
        from diffusers.quantizers.gguf import utils
        from ltx_py_engine.generation.ltx_common import gguf_kernels as kernels
        from ltx_py_engine.generation.ltx_common.ffn_memory import bounded_video_feed_forward
        spec = importlib.util.spec_from_file_location('existing_ffn_fixture', ROOT / 'tests/e2e/test_video_speed_ffn.py')
        fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture)
        layer, owner, data = fixture._fixture()
        projections = (layer.net[0].proj, layer.net[2])
        before = fixture._forward_state(projections)
        native = utils.dequantize_gguf_tensor
        folder = ROOT / 'workspace/verification/generation-observability/TASK-02/kernel/cpu-ffn'
        with torch.inference_mode():
            expected = fixture._original_chunks(layer, data)
            with patch.object(kernels, '_eligible', return_value=True), \
                    patch.object(kernels, '_launch', side_effect=lambda weight, dtype, state: native(weight).to(dtype)) as launch, \
                    kernels.scoped_dequantization(folder, enabled=True) as state, \
                    bounded_video_feed_forward(owner, token_chunk_size=5):
                for call in range(2):
                    self.assertTrue(torch.equal(layer(data), expected))
                    self.assertEqual(launch.call_count, (call + 1) * 2)
                    for projection, (forward, existed) in zip(projections, before):
                        self.assertEqual(projection.forward, forward)
                        self.assertEqual('forward' in projection.__dict__, existed)
                self.assertTrue(all(call.args[1] == torch.bfloat16 for call in launch.call_args_list))
            self.assertEqual(state['candidate_calls'], 4)

    def test_nested_enabled_scopes_restore_outer_owned_cache(self):
        from diffusers.quantizers.gguf import utils
        from ltx_py_engine.generation.ltx_common import gguf_kernels as kernels
        folder = ROOT / 'workspace/verification/generation-observability/TASK-02/kernel/cpu-nested'
        original = utils.dequantize_gguf_tensor
        with kernels.scoped_dequantization(folder / 'outer', enabled=True):
            outer = utils.dequantize_gguf_tensor
            with kernels.scoped_dequantization(folder / 'inner', enabled=True):
                self.assertNotEqual(os.environ['TRITON_CACHE_DIR'], str(folder / 'outer/compiled'))
            self.assertIs(utils.dequantize_gguf_tensor, outer)
            self.assertEqual(os.environ['TRITON_CACHE_DIR'], str(folder / 'outer/compiled'))
        self.assertIs(utils.dequantize_gguf_tensor, original)

    def test_triton_driver_cuda_errors_propagate_without_native_retry(self):
        import torch
        from diffusers.quantizers.gguf import utils
        from ltx_py_engine.generation.ltx_common import gguf_kernels as kernels
        tensor = torch.ones(8, dtype=torch.float16)
        folder = ROOT / 'workspace/verification/generation-observability/TASK-02/kernel/cpu-driver-error'
        for message in ('Triton Error [CUDA]: out of memory', 'Triton Error [CUDA]: invalid context'):
            with self.subTest(message=message), patch.object(kernels, '_PROCESS_FAILURE', None), \
                    patch.object(kernels, '_eligible', return_value=True), \
                    patch.object(kernels, '_launch', side_effect=RuntimeError(message)), \
                    kernels.scoped_dequantization(folder, enabled=True) as state:
                with self.assertRaisesRegex(RuntimeError, message.replace('[', r'\[').replace(']', r'\]')):
                    utils.dequantize_gguf_tensor(tensor)
                self.assertEqual(state['native_calls'], 0)
                self.assertIsNone(state['first_error'])

    def test_blocked_cache_file_falls_back_without_changing_environment(self):
        import torch
        from diffusers.quantizers.gguf import utils
        from ltx_py_engine.generation.ltx_common import gguf_kernels as kernels
        folder = ROOT / 'workspace/verification/generation-observability/TASK-02/kernel/cpu-blocked-cache'
        folder.mkdir(parents=True, exist_ok=True)
        blocked = folder / 'cache-file'
        blocked.write_bytes(b'owned blocked-cache fixture')
        keys = ('TRITON_CACHE_DIR', 'TRITON_DUMP_DIR', 'TRITON_OVERRIDE_DIR', 'TEMP', 'TMP', 'TMPDIR')
        before = {key: os.environ.get(key) for key in keys}
        before_temp, original = tempfile.tempdir, utils.dequantize_gguf_tensor
        tensor = torch.ones(8)
        with kernels.scoped_dequantization(blocked, enabled=True) as state:
            self.assertFalse(state['enabled'])
            self.assertIsNotNone(state['first_error'])
            self.assertIs(utils.dequantize_gguf_tensor, original)
            self.assertIs(utils.dequantize_gguf_tensor(tensor), tensor)
            self.assertIsNone(kernels.dequantize_for_compute(tensor, torch.bfloat16))
            self.assertEqual({key: os.environ.get(key) for key in keys}, before)
            self.assertEqual(tempfile.tempdir, before_temp)
        self.assertEqual({key: os.environ.get(key) for key in keys}, before)
        self.assertEqual(tempfile.tempdir, before_temp)


if __name__ == '__main__':
    unittest.main()

"""Actual bundle construction, strategy selection and output parameter regressions."""
import unittest
from genesis.video.factory import baseline_bundle_spec, baseline_model_lock
from ltx_py_engine.generation.ltx_common.gguf_job import compute_8gb_num_frames, resolve_8gb_dimensions
from ltx_py_engine.generation.ltx_common.profile_selector import AutoProfileSelector
from ltx_py_engine.generation.ltx_common.memory_probe import StaticMemoryProbe
from ltx_py_engine.generation.ltx_common.memory_types import MemorySnapshot
from ltx_py_engine.generation.ltx_common.quality_profiles import resolve_stage_seeds


class EngineBaselineTests(unittest.TestCase):
    def test_effective_bundle_and_lock_match_q4_and_six_roles(self):
        spec = baseline_bundle_spec()
        lock = baseline_model_lock()
        self.assertEqual([c.role for c in spec.components], ["transformer", "text_encoder", "text_projection", "video_vae", "audio_vae", "spatial_upscaler"])
        self.assertEqual(spec.components[0].filename, "LTX-2.3-22B-distilled-1.1-Q4_K_M.gguf")
        self.assertEqual(spec.components[0].precision, "Q4_K_M")
        self.assertEqual(spec.gguf_file_type, 15)
        self.assertEqual(len(lock["components"]), 6)
        self.assertEqual(lock["components"][0]["sha256"], spec.components[0].sha256)
        self.assertEqual(lock["components"][0]["relative_path"], "unet/LTX-2.3-22B-distilled-1.1-Q4_K_M.gguf")
        self.assertEqual(lock["components"][5]["relative_path"], "latent_upscale_models/ltx-2.3-spatial-upscaler-x2-1.1.safetensors")

    def test_auto_on_larger_gpu_still_selects_registered_gguf(self):
        snapshot = MemorySnapshot(16*1024**3, 14*1024**3, None, None, 32*1024**3, 20*1024**3, None, None, "fixture")
        self.assertEqual(AutoProfileSelector(StaticMemoryProbe(snapshot)).candidates()[0], ("12gb", "ltx-8gb-gguf"))

    def test_working_presets_and_frame_grid_remain_unchanged(self):
        self.assertEqual(resolve_8gb_dimensions({"video_resolution": "540p"}), (1024, 576))
        self.assertEqual(resolve_8gb_dimensions({"video_resolution": "720p", "aspect_ratio": "9:16"}), (704, 1280))
        self.assertEqual(compute_8gb_num_frames(5, 24), 121)
        self.assertEqual(compute_8gb_num_frames(8, 24), 193)
        self.assertEqual(resolve_stage_seeds(188), (188, 73, 44))


if __name__ == "__main__":
    unittest.main()

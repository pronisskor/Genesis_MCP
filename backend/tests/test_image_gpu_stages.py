"""Real checkpoint device/precision and stage model lifetime regressions."""
import gc
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import weakref


class ImageGpuStagesTests(unittest.TestCase):
    def test_separate_vae_stage_matches_official_complete_pipeline(self):
        import torch
        from diffusers import AutoencoderKL, FlowMatchEulerDiscreteScheduler, ZImagePipeline, ZImageTransformer2DModel
        from genesis.image import loader
        torch.manual_seed(4)
        transformer = ZImageTransformer2DModel(dim=32, n_heads=4, n_kv_heads=4,
            n_layers=1, n_refiner_layers=1, cap_feat_dim=16, axes_dims=[2, 2, 4], axes_lens=[1536, 512, 512])
        with torch.no_grad():
            transformer.x_pad_token.zero_()
            transformer.cap_pad_token.zero_()
        vae = AutoencoderKL(block_out_channels=(8, 8, 8, 8),
            down_block_types=("DownEncoderBlock2D",)*4, up_block_types=("UpDecoderBlock2D",)*4,
            latent_channels=16, norm_num_groups=4, layers_per_block=1,
            scaling_factor=0.3611, shift_factor=0.1159)
        pipeline = ZImagePipeline(vae=vae, transformer=transformer, tokenizer=None, text_encoder=None,
            scheduler=FlowMatchEulerDiscreteScheduler())
        pipeline.set_progress_bar_config(disable=True)
        caption = [torch.randn(6, 16)]
        with torch.inference_mode():
            expected = pipeline(prompt_embeds=caption, height=32, width=32, num_inference_steps=2,
                guidance_scale=0, generator=torch.Generator().manual_seed(188)).images[0]
            latents = pipeline(prompt_embeds=caption, height=32, width=32, num_inference_steps=2,
                guidance_scale=0, generator=torch.Generator().manual_seed(188), output_type="latent").images
            decoder = getattr(loader, "decode_latents", None)
            self.assertIsNotNone(decoder, "The separate VAE stage must preserve official decoding")
            actual = decoder(vae, pipeline.image_processor, latents)[0]
        self.assertEqual(actual.size, (32, 32))
        self.assertEqual(actual.tobytes(), expected.tobytes())

    def test_checkpoint_default_does_not_keep_weights_on_cpu(self):
        import torch
        from safetensors.torch import save_file
        from genesis.image import loader
        if not torch.cuda.is_available():
            self.skipTest("NVIDIA GPU required for the actual default-device regression")
        expected = torch.tensor([[0.25, -1.5], [2.0, 3.0]], dtype=torch.bfloat16)
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "tiny.safetensors"
            save_file({"weight": expected}, path)
            reader = getattr(loader, "load_checkpoint", None) or loader.load_cpu_checkpoint
            actual = reader(path)
            self.assertEqual(actual["weight"].device.type, "cuda", "The complete checkpoint must not stay on CPU by default")
            self.assertEqual(actual["weight"].dtype, torch.bfloat16)
            self.assertTrue(torch.equal(actual["weight"].cpu(), expected))

    def test_cleanup_collects_unreferenced_model_cycles(self):
        import torch
        from genesis.image.loader import clear_released_model_memory
        enabled = gc.isenabled()
        gc.disable()
        try:
            model = torch.nn.Linear(2, 2)
            model.circular_reference = model
            reference = weakref.ref(model)
            del model
            self.assertIsNotNone(reference())
            clear_released_model_memory()
            self.assertIsNone(reference())
        finally:
            if enabled:
                gc.enable()


if __name__ == "__main__":
    unittest.main()

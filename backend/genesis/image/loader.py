"""Local Qwen -> Z Turbo FP8 -> VAE stages; imports and weights are loaded on generation."""
import gc
import json
from pathlib import Path
from genesis.image.assets import ImageAssets, SUPPORT
from ltx_py_engine.contracts.engine_adapter_types import EngineCancelled


def convert_z_state(state: dict) -> dict:
    from diffusers.loaders.single_file_utils import convert_z_image_transformer_checkpoint_to_diffusers
    return convert_z_image_transformer_checkpoint_to_diffusers(dict(state))


def load_checkpoint(path: Path, device="cuda") -> dict:
    """Official safetensors 0.8 pread: per-tensor host staging, CUDA destination."""
    from safetensors.torch import load_file
    return load_file(str(path), device=str(device), backend="pread")


def clear_released_model_memory():
    """Collect offload cycles after a previous cancelled stack has unwound."""
    gc.collect()
    import torch
    if torch.cuda.is_available():
        torch.cuda.synchronize()
        torch.cuda.empty_cache()


def prepare_fp8_transformer(transformer):
    """Keep FP8 storage and use the installed Diffusers BF16 compute hooks."""
    import re
    import torch
    from diffusers.hooks.layerwise_casting import DEFAULT_SKIP_MODULES_PATTERN
    patterns = DEFAULT_SKIP_MODULES_PATTERN + tuple(transformer._skip_layerwise_casting_patterns or ())
    for name, module in transformer.named_modules():
        if name and any(re.search(pattern, name) for pattern in patterns):
            module.to(dtype=torch.bfloat16)
    for parameter in transformer.parameters(recurse=False):
        parameter.data = parameter.data.to(torch.bfloat16)
    transformer.enable_layerwise_casting(storage_dtype=torch.float8_e4m3fn, compute_dtype=torch.bfloat16)
    return transformer


def decode_latents(vae, image_processor, latents):
    """Same decode as Diffusers v0.38 ZImagePipeline, after Z has been discarded."""
    latents = latents.to(vae.dtype)
    latents = (latents / vae.config.scaling_factor) + vae.config.shift_factor
    image = vae.decode(latents, return_dict=False)[0]
    return image_processor.postprocess(image, output_type="pil")


class ImageLoader:
    def __init__(self, model_root: Path, support: Path = SUPPORT):
        self.assets = ImageAssets.discover(model_root, support)
        self.pipeline = None
        self.text_encoder = None

    def generate(self, request, emit, is_cancelled):
        def check(*args):
            if is_cancelled():
                raise EngineCancelled("이미지 생성이 취소됐습니다.")
        check()
        evidence = self.assets.validate_headers()
        import torch
        from accelerate import init_empty_weights
        from transformers import AutoTokenizer, Qwen3Config, Qwen3Model
        from diffusers import AutoencoderKL, FlowMatchEulerDiscreteScheduler, ZImagePipeline, ZImageTransformer2DModel
        from diffusers.image_processor import VaeImageProcessor
        if not torch.cuda.is_available():
            raise RuntimeError("이미지 생성에는 NVIDIA GPU가 필요합니다.")
        clear_released_model_memory()
        device = torch.device("cuda")
        emit({"phase":"encoding_text", "progress":0.03})
        tokenizer = AutoTokenizer.from_pretrained(str(self.assets.support / "tokenizer"), local_files_only=True)
        config = Qwen3Config.from_dict(json.loads((self.assets.support / "text_encoder/config.json").read_text(encoding="utf-8")))
        config.use_cache = False
        with init_empty_weights():
            text_encoder = Qwen3Model(config)
        self.text_encoder = text_encoder
        state = inputs = hidden = None
        handles = []
        try:
            state = load_checkpoint(self.assets.text_encoder, device)
            state = {key.removeprefix("model."): value for key,value in state.items()}
            text_encoder.load_state_dict(state, strict=True, assign=True)
            state = None
            text_encoder.to(device).eval()
            handles = [layer.register_forward_pre_hook(check) for layer in text_encoder.layers]
            text = tokenizer.apply_chat_template([{"role":"user", "content":request.prompt}], tokenize=False, add_generation_prompt=True, enable_thinking=True)
            inputs = tokenizer([text], padding="max_length", max_length=512, truncation=True, return_tensors="pt").to(device)
            with torch.inference_mode():
                hidden = text_encoder(input_ids=inputs.input_ids, attention_mask=inputs.attention_mask, output_hidden_states=True).hidden_states[-2]
                prompt_embeds = [hidden[0][inputs.attention_mask[0].bool()].detach()]
        finally:
            for handle in handles:
                handle.remove()
            self.text_encoder = None
            # Discard storage even if a cancellation traceback still references the model.
            text_encoder.to("meta")
            del text_encoder, state, inputs, hidden
            clear_released_model_memory()
        check()
        emit({"phase":"loading_image_model", "progress":0.15})
        transformer = pipeline = None
        latent_batches = []
        try:
            transformer = ZImageTransformer2DModel.from_single_file(load_checkpoint(self.assets.transformer, device),
                config=str(self.assets.support), subfolder="transformer", local_files_only=True,
                torch_dtype=torch.float8_e4m3fn, device=str(device))
            prepare_fp8_transformer(transformer)
            check()
            scheduler = FlowMatchEulerDiscreteScheduler.from_pretrained(str(self.assets.support), subfolder="scheduler", local_files_only=True)
            # Official latent output needs VAE geometry, not VAE weights.
            vae_config = AutoencoderKL.load_config(str(self.assets.support), subfolder="vae", local_files_only=True)
            pipeline = ZImagePipeline(vae=None, text_encoder=None, tokenizer=None, transformer=transformer, scheduler=scheduler)
            pipeline.vae_scale_factor = 2 ** (len(vae_config["block_out_channels"]) - 1)
            image_processor = VaeImageProcessor(vae_scale_factor=pipeline.vae_scale_factor * 2)
            pipeline.image_processor = image_processor
            self.pipeline = pipeline
            for index in range(request.num_images):
                check()
                def callback(pipe, step, timestep, values):
                    check()
                    emit({"phase":"generating_image", "progress":0.2 + 0.55*(index+(step+1)/request.num_steps)/request.num_images})
                    return values
                with torch.inference_mode():
                    latents = pipeline(prompt_embeds=prompt_embeds, width=request.width, height=request.height,
                        num_inference_steps=request.num_steps, guidance_scale=0,
                        generator=torch.Generator(device="cpu").manual_seed((request.seed+index) % 2**64),
                        callback_on_step_end=callback, output_type="latent").images
                latent_batches.append(latents)
        finally:
            self.pipeline = None
            if transformer is not None:
                transformer.to("meta")
            del pipeline, transformer
            clear_released_model_memory()
        del prompt_embeds
        emit({"phase":"loading_image_model", "component":"z_released", "progress":0.8})
        check()
        vae = None
        try:
            vae = AutoencoderKL.from_single_file(load_checkpoint(self.assets.vae, device), config=str(self.assets.support),
                subfolder="vae", local_files_only=True, torch_dtype=torch.bfloat16, device=str(device))
            vae.enable_tiling()
            for index, latents in enumerate(latent_batches):
                check()
                emit({"phase":"generating_image", "component":"vae", "progress":0.8 + 0.15*index/request.num_images})
                with torch.inference_mode():
                    image = decode_latents(vae, image_processor, latents)[0]
                check()
                image.info["genesis_model_variant"] = evidence["variant"]
                yield image
        finally:
            if vae is not None:
                vae.to("meta")
            del vae
            latent_batches.clear()
            clear_released_model_memory()

    def release(self):
        self.pipeline = None
        self.text_encoder = None
        clear_released_model_memory()

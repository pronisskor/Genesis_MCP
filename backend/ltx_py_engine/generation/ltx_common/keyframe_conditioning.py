from __future__ import annotations

from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from types import FunctionType, MethodType
from typing import Any, Iterator

import numpy as np
from PIL import Image


def randn_tensor(*args: Any, **kwargs: Any) -> Any:
    # Import only during generation. owner_stage_noise can still replace this
    # global in its private function binding without changing the RNG sequence.
    from diffusers.utils.torch_utils import randn_tensor as generate_noise
    return generate_noise(*args, **kwargs)


@dataclass(frozen=True, slots=True)
class LtxPreparedKeyframe:
    role: str
    path: Path
    frame_index: int
    pipeline_index: int
    strength: float


class _GuideAttentionProcessor:
    """Comfy's symmetric noisy↔guide log bias, with linear-size masks."""

    def __init__(self, delegate: Any, state: dict[str, Any], keyframes: tuple[LtxPreparedKeyframe, ...]) -> None:
        self.delegate, self.state, self.keyframes = delegate, state, keyframes

    def __call__(self, attn: Any, hidden_states: Any, encoder_hidden_states: Any = None,
                 attention_mask: Any = None, query_rotary_emb: Any = None,
                 key_rotary_emb: Any = None, perturbation_mask: Any = None, all_perturbed: Any = None) -> Any:
        import torch

        if encoder_hidden_states is not None or attention_mask is not None:
            raise ValueError("owner guide processor expects unmasked video self-attention")
        main, guide = self.state["main_tokens"], self.state["guide_tokens"]
        total, batch = hidden_states.shape[1], hidden_states.shape[0]
        if total != main+len(self.keyframes)*guide:
            raise ValueError("guide attention token count disagrees with appended latents")
        weights = hidden_states.new_tensor([item.strength for item in self.keyframes])
        finfo = torch.finfo(weights.dtype)
        logs = torch.where(weights > 0, torch.log(weights.clamp(min=finfo.tiny)), finfo.min)
        noisy_mask = hidden_states.new_zeros(batch, 1, total)
        noisy_mask[:, :, main:] = logs.repeat_interleave(guide)
        groups = [(0, main, noisy_mask)]
        for index, value in enumerate(logs):
            mask = hidden_states.new_zeros(batch, 1, total)
            mask[:, :, :main] = value
            groups.append((main+index*guide, main+(index+1)*guide, mask))
        outputs: list[Any] = []
        for start, end, mask in groups:
            query_rope = tuple(value[..., start:end, :] for value in query_rotary_emb) if query_rotary_emb is not None else None
            extra = {}
            if perturbation_mask is not None:
                extra = {"perturbation_mask":perturbation_mask, "all_perturbed":all_perturbed}
            outputs.append(self.delegate(attn, hidden_states[:, start:end], encoder_hidden_states=hidden_states,
                attention_mask=mask, query_rotary_emb=query_rope,
                key_rotary_emb=key_rotary_emb or query_rotary_emb, **extra))
        return torch.cat(outputs, dim=1)


@contextmanager
def frame_zero_guide_coordinates(
    pipeline: Any,
    keyframes: tuple[LtxPreparedKeyframe, ...],
    *, encoding_context: Any = None,
) -> Iterator[None]:
    """Append image guides for one call, then remove every temporary binding."""
    if not keyframes:
        yield
        return
    import torch

    state: dict[str, Any] = {}
    restored: list[tuple[Any, str, Any, bool]] = []
    processors: list[tuple[Any, Any]] = []

    def install(target: Any, name: str, value: Any) -> None:
        restored.append((target, name, target.__dict__.get(name), name in target.__dict__))
        setattr(target, name, value)

    def append_guides(self: Any, latents: Any, conditioning_mask: Any, condition_latents: list[Any],
                      condition_strengths: list[float], condition_indices: list[int],
                      latent_height: int, latent_width: int) -> tuple[Any, Any, Any]:
        guide_tokens = latent_height*latent_width
        if len(condition_latents) != len(keyframes) or any(value.shape[1] != guide_tokens for value in condition_latents):
            raise ValueError("each owner guide must encode exactly one in-range latent frame")
        state.update(main_tokens=latents.shape[1], guide_tokens=guide_tokens)
        guides = [value.expand(latents.shape[0], -1, -1) for value in condition_latents]
        masks = [conditioning_mask.new_full((latents.shape[0], guide_tokens, 1), strength)
                 for strength in condition_strengths]
        state.update(initial_latents=torch.cat([latents, *guides], dim=1),
                     mask=torch.cat([conditioning_mask, *masks], dim=1),
                     clean=torch.cat([torch.zeros_like(latents), *guides], dim=1))
        return state["initial_latents"], state["mask"], state["clean"]

    original_prepare = pipeline.prepare_latents

    def prepare(self: Any, conditions: Any = None, batch_size: int = 1,
                num_channels_latents: int = 128, height: int = 512, width: int = 768,
                num_frames: int = 121, noise_scale: float = 1.0, dtype: Any = None,
                device: Any = None, generator: Any = None, latents: Any = None) -> Any:
        def noise(shape: Any, **kwargs: Any) -> Any:
            # owner_stage_noise privately binds this function's randn_tensor.
            value = randn_tensor(shape, **kwargs)
            state["noise"] = value
            return value
        function = original_prepare.__func__
        isolated = FunctionType(function.__code__, {**function.__globals__, "randn_tensor":noise},
                                function.__name__, function.__defaults__, function.__closure__)
        isolated.__kwdefaults__ = function.__kwdefaults__
        # Encoding finishes inside prepare_latents; sampling does not need VAE
        # weights on GPU. Keep the existing private noise binding intact.
        with encoding_context if encoding_context is not None else nullcontext():
            _, mask, clean = MethodType(isolated, self)(conditions=conditions, batch_size=batch_size,
                num_channels_latents=num_channels_latents, height=height, width=width, num_frames=num_frames,
                noise_scale=noise_scale, dtype=dtype, device=device, generator=generator, latents=latents)
        sigma = torch.as_tensor(noise_scale, dtype=state["noise"].dtype, device=state["noise"].device)
        # Comfy keeps the scheduler state unmasked. KSamplerX0Inpaint blends the
        # guide only when each model input is formed, including every later step.
        sample = sigma*state["noise"]+(1-sigma)*state["initial_latents"]
        return sample, mask, clean

    original_forward = pipeline.transformer.forward

    def forward(self: Any, hidden_states: Any, *args: Any, **kwargs: Any) -> Any:
        # Scheduler/guide buffers remain FP32. Restore the model input dtype
        # after blending so the BF16 projection receives the pipeline's dtype.
        hidden_states = (hidden_states*(1-state["mask"])+state["clean"]*state["mask"]).to(hidden_states.dtype)
        return original_forward(*args, hidden_states=hidden_states, **kwargs)

    original_to_x0 = pipeline.convert_velocity_to_x0

    def to_x0(sample: Any, prediction: Any, step: int, scheduler: Any = None) -> Any:
        if scheduler is None or scheduler is pipeline.scheduler:
            sample = sample*(1-state["mask"])+state["clean"]*state["mask"]
        return original_to_x0(sample, prediction, step, scheduler)

    original_preprocess = pipeline.preprocess_conditions

    def preprocess(self: Any, conditions: Any = None, height: int = 512, width: int = 768,
                   num_frames: int = 121, device: Any = None) -> Any:
        if any(not 0 <= item.frame_index < num_frames for item in keyframes):
            raise ValueError("guide pixel frame index is outside the generated video")
        return original_preprocess(conditions, height, width, num_frames, device=device)

    rope = pipeline.transformer.rope
    original_coords = rope.prepare_video_coords

    def coords(batch_size: int, num_frames: int, height: int, width: int,
               device: Any = None, fps: float = 24.0) -> Any:
        main = original_coords(batch_size, num_frames, height, width, device=device, fps=fps)
        guides: list[Any] = []
        for item in keyframes:
            guide = original_coords(batch_size, 1, height, width, device=device, fps=fps)
            guide[:, 0] += item.frame_index/fps
            guides.append(guide)
        return torch.cat([main, *guides], dim=2)

    original_unpack = pipeline._unpack_latents

    def unpack(latents: Any, num_frames: int, height: int, width: int,
               patch_size: int = 1, patch_size_t: int = 1) -> Any:
        tokens = num_frames*height*width
        return original_unpack(latents[:, :tokens], num_frames, height, width, patch_size, patch_size_t)

    try:
        install(pipeline, "apply_visual_conditioning", MethodType(append_guides, pipeline))
        install(pipeline, "prepare_latents", MethodType(prepare, pipeline))
        install(pipeline, "preprocess_conditions", MethodType(preprocess, pipeline))
        install(pipeline, "_unpack_latents", unpack)
        install(pipeline, "convert_velocity_to_x0", to_x0)
        install(rope, "prepare_video_coords", coords)
        install(pipeline.transformer, "forward", MethodType(forward, pipeline.transformer))
        if all(item.path.with_suffix(".guide.npy").is_file() for item in keyframes):
            prior = pipeline.video_processor.config.do_normalize
            pipeline.video_processor.register_to_config(do_normalize=False)
            restored.append((pipeline.video_processor, "config-normalize", prior, True))
        for block in getattr(pipeline.transformer, "transformer_blocks", []):
            attention = block.attn1
            original = attention.processor
            attention.set_processor(_GuideAttentionProcessor(original, state, keyframes))
            processors.append((attention, original))
        yield
    finally:
        for attention, original in reversed(processors):
            attention.set_processor(original)
        for target, name, value, existed in reversed(restored):
            if name == "config-normalize":
                target.register_to_config(do_normalize=value)
            elif existed:
                setattr(target, name, value)
            else:
                delattr(target, name)


@contextmanager
def first_frame_with_keyframe_guides(
    pipeline: Any,
    keyframes: tuple[LtxPreparedKeyframe, ...],
    *,
    encoding_context: Any = None,
) -> Iterator[None]:
    """Apply the first image at frame zero and append later image references.

    Matches LTX combined_image_conditionings, using this installed Diffusers
    version's native noise/timestep/x0 blending rather than a second blend.
    https://github.com/Lightricks/LTX-2/blob/9ec55f9f22798a3198d9c923856824821bc3317e/packages/ltx-pipelines/src/ltx_pipelines/utils/helpers.py
    """
    if not keyframes:
        yield
        return
    import torch
    state: dict[str, Any] = {}
    restored: list[tuple[Any, str, Any, bool]] = []
    original_apply = pipeline.apply_visual_conditioning
    original_prepare = pipeline.prepare_latents
    original_preprocess = pipeline.preprocess_conditions
    original_unpack = pipeline._unpack_latents
    rope = pipeline.transformer.rope
    original_coords = rope.prepare_video_coords
    guides = tuple(item for item in keyframes if item.frame_index != 0)
    prior_normalize = pipeline.video_processor.config.do_normalize

    def install(target: Any, name: str, value: Any) -> None:
        restored.append((target, name, target.__dict__.get(name), name in target.__dict__))
        setattr(target, name, value)

    def apply(self: Any, latents: Any, conditioning_mask: Any, condition_latents: list[Any],
              condition_strengths: list[float], condition_indices: list[int],
              latent_height: int, latent_width: int) -> Any:
        if len(condition_latents) != len(keyframes):
            raise ValueError("keyframe count differs from encoded images")
        if any(value.shape[1] != latent_height * latent_width for value in condition_latents):
            raise ValueError("keyframes must encode one image each")
        first = [i for i, item in enumerate(keyframes) if item.frame_index == 0]
        latents, mask, clean = original_apply(latents, conditioning_mask,
            [condition_latents[i] for i in first], [condition_strengths[i] for i in first],
            [condition_indices[i] for i in first], latent_height, latent_width)
        state["main_tokens"] = latents.shape[1]
        extra, extra_masks = [], []
        for i, item in enumerate(keyframes):
            if item.frame_index == 0:
                continue
            value = condition_latents[i].expand(latents.shape[0], -1, -1)
            extra.append(value)
            extra_masks.append(mask.new_full((latents.shape[0], value.shape[1], 1), condition_strengths[i]))
        return torch.cat([latents, *extra], dim=1), torch.cat([mask, *extra_masks], dim=1), torch.cat([clean, *extra], dim=1)

    def prepare(self: Any, conditions: Any = None, batch_size: int = 1,
                num_channels_latents: int = 128, height: int = 512, width: int = 768,
                num_frames: int = 121, noise_scale: float = 1.0, dtype: Any = None,
                device: Any = None, generator: Any = None, latents: Any = None) -> Any:
        # owner_stage_noise replaces this binding with the stage's CPU FP32
        # noise provider. Carry it into native prepare while scoping VAE use.
        function = original_prepare.__func__
        isolated = FunctionType(function.__code__, {**function.__globals__, "randn_tensor": randn_tensor},
                                function.__name__, function.__defaults__, function.__closure__)
        isolated.__kwdefaults__ = function.__kwdefaults__
        with encoding_context if encoding_context is not None else nullcontext():
            return MethodType(isolated, self)(conditions=conditions, batch_size=batch_size,
                num_channels_latents=num_channels_latents, height=height, width=width, num_frames=num_frames,
                noise_scale=noise_scale, dtype=dtype, device=device, generator=generator, latents=latents)

    def preprocess(self: Any, conditions: Any = None, height: int = 512, width: int = 768,
                   num_frames: int = 121, device: Any = None) -> Any:
        if any(not 0 <= item.frame_index < num_frames for item in keyframes):
            raise ValueError("keyframe pixel index is outside the generated video")
        return original_preprocess(conditions, height, width, num_frames, device=device)

    def coords(batch_size: int, num_frames: int, height: int, width: int,
               device: Any = None, fps: float = 24.0) -> Any:
        main = original_coords(batch_size, num_frames, height, width, device=device, fps=fps)
        extra = []
        for item in guides:
            guide = original_coords(batch_size, 1, height, width, device=device, fps=fps)
            guide[:, 0] += item.frame_index / fps
            extra.append(guide)
        return torch.cat([main, *extra], dim=2)

    def unpack(latents: Any, num_frames: int, height: int, width: int,
               patch_size: int = 1, patch_size_t: int = 1) -> Any:
        tokens = num_frames * height * width // (patch_size_t * patch_size * patch_size)
        if tokens != state["main_tokens"]:
            raise ValueError("main video token count disagrees with unpack dimensions")
        return original_unpack(latents[:, :tokens], num_frames, height, width, patch_size, patch_size_t)

    try:
        install(pipeline, "apply_visual_conditioning", MethodType(apply, pipeline))
        install(pipeline, "prepare_latents", MethodType(prepare, pipeline))
        install(pipeline, "preprocess_conditions", MethodType(preprocess, pipeline))
        install(pipeline, "_unpack_latents", unpack)
        install(rope, "prepare_video_coords", coords)
        if all(item.path.with_suffix(".guide.npy").is_file() for item in keyframes):
            pipeline.video_processor.register_to_config(do_normalize=False)
        yield
    finally:
        pipeline.video_processor.register_to_config(do_normalize=prior_normalize)
        for target, name, value, existed in reversed(restored):
            if existed:
                setattr(target, name, value)
            else:
                delattr(target, name)


def build_diffusers_conditions(keyframes: tuple[LtxPreparedKeyframe, ...]) -> list[Any]:
    import torch
    from diffusers.pipelines.ltx2.pipeline_ltx2_condition import LTX2VideoCondition

    conditions: list[Any] = []
    for item in keyframes:
        if isinstance(item.strength, bool) or not 0 <= float(item.strength) <= 1:
            raise ValueError("guide strength must be from 0 to 1")
        companion = item.path.with_suffix(".guide.npy")
        if companion.is_file():
            frame = torch.from_numpy(np.load(companion, allow_pickle=False)).movedim(-1, 0)*2-1
        else:
            with Image.open(item.path) as opened:
                frame = opened.convert("RGB").copy()
        # This library's condition index is a latent index; the original pixel
        # coordinate remains on keyframes for the appended guide's RoPE.
        conditions.append(LTX2VideoCondition(frames=frame, index=(item.frame_index+7)//8,
                                             strength=float(item.strength)))
    return conditions


__all__ = ["LtxPreparedKeyframe", "build_diffusers_conditions", "frame_zero_guide_coordinates", "first_frame_with_keyframe_guides"]

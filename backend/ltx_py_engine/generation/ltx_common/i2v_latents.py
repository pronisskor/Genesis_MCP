from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image


def _retrieve_latent(encoded: Any) -> Any:
    latent_dist = getattr(encoded, "latent_dist", None)
    if latent_dist is not None:
        mode = getattr(latent_dist, "mode", None)
        if callable(mode):
            return mode()
    latents = getattr(encoded, "latents", None)
    if latents is not None:
        return latents
    if hasattr(encoded, "shape"):
        return encoded
    raise RuntimeError("video VAE returned an unsupported start-image latent")


def _encode_start_image(pipeline: Any, image_path: Path, *, width: int, height: int, dtype: Any, device: str) -> Any:
    with Image.open(image_path) as opened:
        image = opened.convert("RGB")
    pixels = pipeline.video_processor.preprocess(image, height=height, width=width)
    pixels = pixels.to(device=device, dtype=dtype)
    return _retrieve_latent(pipeline.vae.encode(pixels.unsqueeze(2)))


def apply_start_image_to_latents(
    pipeline: Any,
    *,
    image_path: Path,
    width: int,
    height: int,
    num_frames: int,
    strength: float,
    generator: Any,
    base_latents: Any | None = None,
    device: str = "cuda",
) -> Any:
    import torch

    if not 0.0 <= float(strength) <= 1.0:
        raise ValueError("start image strength must be from 0 to 1")
    if num_frames < 1:
        raise ValueError("num_frames must be positive")
    vae = pipeline.vae
    dtype = getattr(vae, "dtype", torch.bfloat16)
    image_latent = _encode_start_image(
        pipeline,
        Path(image_path),
        width=width,
        height=height,
        dtype=dtype,
        device=device,
    )

    if base_latents is None:
        temporal = (num_frames - 1) // pipeline.vae_temporal_compression_ratio + 1
        latent_height = height // pipeline.vae_spatial_compression_ratio
        latent_width = width // pipeline.vae_spatial_compression_ratio
        channels = int(pipeline.transformer.config.in_channels)
        model_space = torch.randn(
            (1, channels, temporal, latent_height, latent_width),
            generator=generator,
            dtype=torch.float32,
            device=device,
        )
        base = pipeline._denormalize_latents(
            model_space,
            vae.latents_mean,
            vae.latents_std,
            vae.config.scaling_factor,
        )
    else:
        base = base_latents
        if getattr(base, "ndim", None) == 3:
            temporal = (num_frames - 1) // pipeline.vae_temporal_compression_ratio + 1
            latent_height = height // pipeline.vae_spatial_compression_ratio
            latent_width = width // pipeline.vae_spatial_compression_ratio
            base = pipeline._unpack_latents(
                base,
                temporal,
                latent_height,
                latent_width,
                pipeline.transformer_spatial_patch_size,
                pipeline.transformer_temporal_patch_size,
            )
            base = pipeline._denormalize_latents(
                base,
                vae.latents_mean,
                vae.latents_std,
                vae.config.scaling_factor,
            )
        if getattr(base, "ndim", None) != 5:
            raise RuntimeError("8GB I2V expects unpacked video latents between stages")
        base = base.to(device=device)

    if tuple(image_latent.shape[-2:]) != tuple(base.shape[-2:]) or image_latent.shape[1] != base.shape[1]:
        raise RuntimeError("start image latent shape does not match the requested video stage")
    mixed = base.clone()
    first = base[:, :, :1]
    mixed[:, :, :1] = image_latent.to(device=base.device, dtype=base.dtype) * float(strength) + first * (1.0 - float(strength))
    return mixed


__all__ = ["apply_start_image_to_latents"]

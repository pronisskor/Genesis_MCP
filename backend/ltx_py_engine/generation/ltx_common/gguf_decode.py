from __future__ import annotations

from itertools import product
from typing import Any, Callable

from .memory_types import Ltx8GbMemoryPolicy


def _tile_positions(length: int, size: int, overlap: int) -> tuple[int, ...]:
    return tuple(range(0, length-overlap, size-overlap)) if length > size else (0,)


def _feather(length: int, extent: int) -> Any:
    import torch

    weights = torch.ones(length, dtype=torch.float32)
    if extent < length:
        for index in range(extent):
            value = (index+1)/extent
            weights[index] *= value
            weights[-1-index] *= value
    return weights


def decode_video_latents(
    vae: Any,
    latents: Any,
    *,
    policy: Ltx8GbMemoryPolicy,
    cancel_check: Callable[[], None],
) -> Any:
    """Use Comfy's causal tile placement and feathering for every decoder."""
    import torch

    config = getattr(vae, "config", None)
    temporal_ratio = int(getattr(vae, "temporal_compression_ratio",
                                 getattr(config, "temporal_compression_ratio", 8)))
    spatial_ratio = int(getattr(vae, "spatial_compression_ratio",
                                getattr(config, "spatial_compression_ratio", 32)))
    tile_t, overlap_t = policy.effective_temporal_tiles(temporal_ratio)
    tile_s = max(1, policy.vae_tile_size//spatial_ratio)
    overlap_s = policy.effective_spatial_overlap()//spatial_ratio
    if overlap_s >= tile_s:
        raise ValueError("effective spatial overlap must be smaller than its tile")
    tile, overlap = (tile_t, tile_s, tile_s), (overlap_t, overlap_s, overlap_s)
    shape = tuple(int(value) for value in latents.shape[2:])
    output_shape = ((shape[0]-1)*temporal_ratio+1, shape[1]*spatial_ratio, shape[2]*spatial_ratio)
    positions = [_tile_positions(length, size, blend) for length, size, blend in zip(shape, tile, overlap)]
    flags = {name:getattr(vae, name) for name in ("use_tiling", "use_framewise_decoding") if hasattr(vae, name)}
    output: torch.Tensor | None = None
    weights: torch.Tensor | None = None
    try:
        # The library's native temporal tiler adds a latent and trims a pixel per
        # later tile. Drive its native decode with the same tiles as the fallback
        # instead, so every decoder uses the owner's ranges and blend.
        for name in flags:
            setattr(vae, name, False)
        with torch.inference_mode():
            for batch in range(latents.shape[0]):
                for starts in product(*positions):
                    cancel_check()
                    lengths = tuple(min(size, length-start) for size, length, start in zip(tile, shape, starts))
                    t, h, w = starts
                    nt, nh, nw = lengths
                    part = latents[batch:batch+1, :, t:t+nt, h:h+nh, w:w+nw]
                    dtype = getattr(vae, "dtype", None)
                    if dtype is not None:
                        part = part.to(dtype=dtype)
                    decoded = vae.decode(part, None, return_dict=False)[0].float().cpu()
                    expected = ((nt-1)*temporal_ratio+1, nh*spatial_ratio, nw*spatial_ratio)
                    if tuple(decoded.shape[2:]) != expected:
                        raise RuntimeError("decoded tile dimensions disagree with causal VAE compression")
                    if output is None:
                        output = torch.zeros((latents.shape[0], decoded.shape[1], *output_shape), dtype=torch.float32)
                        weights = torch.zeros((latents.shape[0], 1, *output_shape), dtype=torch.float32)
                    assert weights is not None
                    if all(length <= size for length, size in zip(shape, tile)):
                        output[batch:batch+1].copy_(decoded)
                        weights[batch:batch+1].fill_(1)
                        continue
                    extents = (max(0, overlap_t*temporal_ratio-temporal_ratio+1),
                               overlap_s*spatial_ratio, overlap_s*spatial_ratio)
                    feather = [_feather(length, extent) for length, extent in zip(expected, extents)]
                    mask = (feather[0][:, None, None]*feather[1][None, :, None]*feather[2][None, None, :])[None, None]
                    pt, ph, pw = t*temporal_ratio, h*spatial_ratio, w*spatial_ratio
                    bounds = tuple(min(length, total-start) for length, total, start in zip(expected, output_shape, (pt, ph, pw)))
                    ft, fh, fw = bounds
                    region = (slice(batch, batch+1), slice(None), slice(pt, pt+ft), slice(ph, ph+fh), slice(pw, pw+fw))
                    mask = mask[:, :, :ft, :fh, :fw]
                    output[region].add_(decoded[:, :, :ft, :fh, :fw]*mask)
                    weights[region].add_(mask)
                    del decoded, part, mask
            if output is None or weights is None or weights.min() <= 0:
                raise RuntimeError("tiled decode left uncovered output pixels")
            output.div_(weights)
            cancel_check()
            return output
    finally:
        for name, value in flags.items():
            setattr(vae, name, value)


def decode_audio_latents(audio_codec: Any, audio_latents: Any, *, cancel_check: Callable[[], None]) -> Any:
    cancel_check()
    dtype = getattr(audio_codec.vae, "dtype", None)
    if dtype is not None:
        audio_latents = audio_latents.to(dtype=dtype)
    mel = audio_codec.vae.decode(audio_latents, return_dict=False)[0]
    cancel_check()
    return audio_codec.vocoder(mel)


__all__ = ["decode_audio_latents", "decode_video_latents"]

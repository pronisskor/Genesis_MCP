"""Keep spatially repeated video timestep projections at frame resolution.

This module independently applies row selection and PyTorch broadcasting around
the existing Apache-2.0 Diffusers modules; it does not replace their projections
or the transformer forward. The installed source is Diffusers 0.38.0 from commit
275869dcae4ebcfee6a80253fdabc56033335020:
https://github.com/huggingface/diffusers/blob/275869dcae4ebcfee6a80253fdabc56033335020/src/diffusers/models/transformers/transformer_ltx2.py
"""

from __future__ import annotations

from contextlib import contextmanager
from functools import wraps

import torch


_VIDEO_TIME_MODULES = (
    "time_embed",
    "av_cross_attn_video_scale_shift",
    "av_cross_attn_video_a2v_gate",
)
_MISSING = object()


def _frame_rows(module, timestep, batch_size):
    """Return actual frame values only when every spatial value is identical."""
    frames = getattr(module, "_genesis_frame_num_frames", None)
    if (
        frames is None
        or module.training
        or torch.is_grad_enabled()
        or timestep.ndim != 1
        or not isinstance(batch_size, int)
        or batch_size <= 0
        or timestep.numel() % batch_size
        or getattr(module.emb, "use_additional_conditions", False)
    ):
        return None
    tokens = timestep.numel() // batch_size
    if tokens == 0 or tokens % frames:
        return None
    patches = tokens // frames
    if patches <= 1:
        return None
    values = timestep.reshape(batch_size, frames, patches)
    first = values[:, :, :1]
    # Exact comparison preserves image-conditioning masks and float32 rounding.
    # A spatial mask, NaN, or mismatched frame partition uses the original path.
    if not torch.equal(values, first.expand_as(values)):
        return None
    return first.reshape(-1), patches


def _wrap_time_forward(module, original, preserve_output_embedding):
    @wraps(original)
    def forward(timestep, added_cond_kwargs=None, batch_size=None, hidden_dtype=None):
        selected = _frame_rows(module, timestep, batch_size)
        if selected is None:
            return original(
                timestep, added_cond_kwargs=added_cond_kwargs,
                batch_size=batch_size, hidden_dtype=hidden_dtype,
            )
        frame_times, patches = selected
        projected, embedded = original(
            frame_times, added_cond_kwargs=added_cond_kwargs,
            batch_size=batch_size, hidden_dtype=hidden_dtype,
        )
        if preserve_output_embedding:
            # The unchanged outer forward still modulates its output per token.
            # Only this D-wide embedding is expanded; the 9D projection stays F.
            embedded = embedded.repeat_interleave(patches, dim=0)
        return projected, embedded

    return forward


def install_frame_timestep_embeddings(transformer):
    """Install once before group offload captures the original module forwards."""
    from diffusers.models.transformers.transformer_ltx2 import LTX2AdaLayerNormSingle

    from .block_memory import install_bounded_blocks

    # Compact projections require the matching block broadcast implementation.
    install_bounded_blocks(transformer)
    for name in _VIDEO_TIME_MODULES:
        module = getattr(transformer, name, None)
        if not isinstance(module, LTX2AdaLayerNormSingle):
            continue
        if getattr(module, "_genesis_frame_forward_installed", False):
            continue
        module.forward = _wrap_time_forward(module, module.forward, name == "time_embed")
        module._genesis_frame_forward_installed = True


@contextmanager
def compact_frame_timesteps(transformer, *, num_frames: int):
    """Enable frame compression for one sampling scope; restore nested state."""
    if not isinstance(num_frames, int) or isinstance(num_frames, bool) or num_frames <= 0:
        raise ValueError("num_frames must be a positive latent frame count")
    from .block_memory import bounded_block_activations

    restored = []
    try:
        for name in _VIDEO_TIME_MODULES:
            module = getattr(transformer, name, None)
            if not getattr(module, "_genesis_frame_forward_installed", False):
                continue
            restored.append((module, getattr(module, "_genesis_frame_num_frames", _MISSING)))
            module._genesis_frame_num_frames = num_frames
        # The low-resolution stage needs the same block path as the final stage.
        with bounded_block_activations(transformer):
            yield
    finally:
        for module, previous in reversed(restored):
            if previous is _MISSING:
                delattr(module, "_genesis_frame_num_frames")
            else:
                module._genesis_frame_num_frames = previous


def _frame_operands(hidden_states, *modulations):
    """View B,N,D activations as B,F,P,D without expanding the F-wide inputs."""
    tokens = hidden_states.shape[1]
    frames = next(value.shape[1] for value in modulations if value.shape[1] not in (1, tokens))
    if tokens % frames or any(value.shape[1] not in (1, frames) for value in modulations):
        raise ValueError("frame modulation does not partition the video token sequence")
    framed = hidden_states.reshape(hidden_states.shape[0], frames, tokens // frames, hidden_states.shape[-1])
    return framed, tuple(value.unsqueeze(2) for value in modulations)


def frame_modulate(hidden_states, scale, shift):
    """Apply the existing multiply-then-add order to dense or frame-wise values."""
    tokens = hidden_states.shape[1]
    if scale.shape[1] in (1, tokens) and shift.shape[1] in (1, tokens):
        return hidden_states * (1 + scale) + shift
    framed, (frame_scale, frame_shift) = _frame_operands(hidden_states, scale, shift)
    return (framed * (1 + frame_scale) + frame_shift).flatten(1, 2)


def frame_gate(hidden_states, gate, *, gate_first=False):
    """Multiply by a dense or frame-wise gate, preserving operand order."""
    if gate.shape[1] in (1, hidden_states.shape[1]):
        return gate * hidden_states if gate_first else hidden_states * gate
    framed, (frame_gate_value,) = _frame_operands(hidden_states, gate)
    result = frame_gate_value * framed if gate_first else framed * frame_gate_value
    return result.flatten(1, 2)

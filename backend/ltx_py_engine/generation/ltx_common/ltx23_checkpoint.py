# LTX 2.3 key maps adapted from Hugging Face Diffusers (Apache-2.0).
# Source: huggingface/diffusers@275869dcae4ebcfee6a80253fdabc56033335020
# scripts/convert_ltx2_to_diffusers.py
from __future__ import annotations

from importlib import import_module
from pathlib import Path
from typing import Any, Callable
import warnings

_CONNECTOR_PREFIXES = (
    "video_embeddings_connector", "audio_embeddings_connector",
    "text_embedding_projection", "connectors.", "video_connector",
    "audio_connector", "text_proj_in", "video_text_proj_in", "audio_text_proj_in",
)
_TRANSFORMER_RENAMES = {
    "patchify_proj": "proj_in", "audio_patchify_proj": "audio_proj_in",
    "av_ca_video_scale_shift_adaln_single": "av_cross_attn_video_scale_shift",
    "av_ca_a2v_gate_adaln_single": "av_cross_attn_video_a2v_gate",
    "av_ca_audio_scale_shift_adaln_single": "av_cross_attn_audio_scale_shift",
    "av_ca_v2a_gate_adaln_single": "av_cross_attn_audio_v2a_gate",
    "scale_shift_table_a2v_ca_video": "video_a2v_cross_attn_scale_shift_table",
    "scale_shift_table_a2v_ca_audio": "audio_a2v_cross_attn_scale_shift_table",
    "q_norm": "norm_q", "k_norm": "norm_k",
    "audio_prompt_adaln_single": "audio_prompt_adaln",
    "prompt_adaln_single": "prompt_adaln",
}
_CONNECTOR_RENAMES = {
    "connectors.": "", "video_embeddings_connector": "video_connector",
    "audio_embeddings_connector": "audio_connector", "transformer_1d_blocks": "transformer_blocks",
    "text_embedding_projection.audio_aggregate_embed": "audio_text_proj_in",
    "text_embedding_projection.video_aggregate_embed": "video_text_proj_in",
    "q_norm": "norm_q", "k_norm": "norm_k",
}
_VIDEO_VAE_RENAMES = {
    "down_blocks.0": "down_blocks.0", "down_blocks.1": "down_blocks.0.downsamplers.0",
    "down_blocks.2": "down_blocks.1", "down_blocks.3": "down_blocks.1.downsamplers.0",
    "down_blocks.4": "down_blocks.2", "down_blocks.5": "down_blocks.2.downsamplers.0",
    "down_blocks.6": "down_blocks.3", "down_blocks.7": "down_blocks.3.downsamplers.0",
    "down_blocks.8": "mid_block", "up_blocks.0": "mid_block",
    "up_blocks.1": "up_blocks.0.upsamplers.0", "up_blocks.2": "up_blocks.0",
    "up_blocks.3": "up_blocks.1.upsamplers.0", "up_blocks.4": "up_blocks.1",
    "up_blocks.5": "up_blocks.2.upsamplers.0", "up_blocks.6": "up_blocks.2",
    "last_time_embedder": "time_embedder", "last_scale_shift_table": "scale_shift_table",
    "res_blocks": "resnets", "per_channel_statistics.mean-of-means": "latents_mean",
    "per_channel_statistics.std-of-means": "latents_std",
    "up_blocks.7": "up_blocks.3.upsamplers.0", "up_blocks.8": "up_blocks.3",
}
_AUDIO_VAE_RENAMES = {
    "per_channel_statistics.mean-of-means": "latents_mean",
    "per_channel_statistics.std-of-means": "latents_std",
}
_VOCODER_RENAMES = {
    "resblocks": "resnets", "conv_pre": "conv_in", "conv_post": "conv_out",
    "act_post": "act_out", "downsample.lowpass": "downsample", ".ups.": ".upsamplers.",
}

def _original_key(key: str) -> str:
    return key.removeprefix("model.diffusion_model.")

def is_connector_key(key: str) -> bool:
    return _original_key(key).startswith(_CONNECTOR_PREFIXES)

def convert_ltx23_state(state: dict[str, Any], *, role: str) -> dict[str, Any]:
    renames = {
        "transformer": _TRANSFORMER_RENAMES, "connectors": _CONNECTOR_RENAMES,
        "video_vae": _VIDEO_VAE_RENAMES, "audio_vae": _AUDIO_VAE_RENAMES,
        "vocoder": _VOCODER_RENAMES,
    }[role]
    converted: dict[str, Any] = {}
    for original, tensor in state.items():
        key = _original_key(original)
        if role in ("transformer", "connectors") and is_connector_key(key) != (role == "connectors"):
            continue
        if role == "video_vae" and key.startswith((
            "per_channel_statistics.channel", "per_channel_statistics.mean-of-stds",
        )):
            continue
        for source, target in renames.items():
            key = key.replace(source, target)
        if role == "transformer":
            if key.startswith("adaln_single."):
                key = key.replace("adaln_single.", "time_embed.", 1)
            elif key.startswith("audio_adaln_single."):
                key = key.replace("audio_adaln_single.", "audio_time_embed.", 1)
        if key in converted:
            raise ValueError(f"LTX 2.3 checkpoint key collision: {key}")
        converted[key] = tensor
    return converted

def load_ltx23_gguf(path: Path, *, connectors: bool = False) -> dict[str, Any]:
    """Read only the requested component; keep transformer weights memory mapped."""
    gguf: Any = import_module("gguf")
    import torch
    # These upstream helpers have incomplete annotations; isolate the real runtime interface.
    quantizer: Any = import_module("diffusers.quantizers.gguf.utils")
    from_numpy: Callable[[Any], Any] = getattr(torch, "from_numpy")

    # Match ComfyUI-GGUF's read-only view. On Windows, copy-on-write commits
    # the entire file even when only a few connector tensors are selected.
    reader = gguf.GGUFReader(str(path), mode="r")
    state: dict[str, Any] = {}
    for tensor in reader.tensors:
        if is_connector_key(tensor.name) != connectors:
            continue
        quant_type = tensor.tensor_type
        # Packed weights are immutable and dequantized into new tensors for
        # computation. Dense weights below get independent writable storage.
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="The given NumPy array is not writable", category=UserWarning)
            value = from_numpy(tensor.data)
        if quant_type not in (gguf.GGMLQuantizationType.F32, gguf.GGMLQuantizationType.F16):
            if quant_type not in quantizer.SUPPORTED_GGUF_QUANT_TYPES:
                raise ValueError(f"unsupported LTX 2.3 GGUF quantization: {quant_type}")
            value = quantizer.GGUFParameter(value, quant_type=quant_type)
            if connectors:
                value = quantizer.dequantize_gguf_tensor(value).to(dtype=torch.bfloat16)
        elif connectors:
            value = value.to(dtype=torch.bfloat16)
        else:
            value = value.clone()
        state[tensor.name] = value
    return state

def validate_checkpoint_state(module: Any, state: dict[str, Any]) -> None:
    expected = module.state_dict()
    missing = sorted(set(expected) - set(state))
    unexpected = sorted(set(state) - set(expected))
    mismatched = [
        key for key in set(expected) & set(state)
        if tuple(getattr(state[key], "quant_shape", state[key].shape)) != tuple(expected[key].shape)
    ]
    if missing or unexpected or mismatched:
        raise ValueError(
            f"LTX 2.3 checkpoint contract failed: missing={missing[:5]}, "
            f"unexpected={unexpected[:5]}, shape={mismatched[:5]}"
        )

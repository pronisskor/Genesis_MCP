from __future__ import annotations

from pathlib import Path
import json
import struct
from typing import Any, Iterable, Protocol, cast


class _PackedTensorReader(Protocol):
    def keys(self) -> Iterable[str]: ...
    def get_tensor(self, key: str) -> Any: ...


class QuantizedTextModelError(RuntimeError):
    pass


def move_packed_text_module(module: Any, device: str) -> None:
    import torch

    # Replacing the Parameter preserves a tensor subclass's packed data and
    # scale fields. Assigning only .data leaves those fields on the old device.
    for child in module.modules():
        for name, parameter in tuple(child.named_parameters(recurse=False)):
            if str(parameter.device) != str(device):
                child.register_parameter(name, torch.nn.Parameter(parameter.to(device), requires_grad=False))
        for name, buffer in tuple(child.named_buffers(recurse=False)):
            if str(buffer.device) != str(device):
                child.register_buffer(name, buffer.to(device),
                                      persistent=name not in child._non_persistent_buffers_set)


def _source_variants(target: str) -> tuple[str, ...]:
    variants = [target]
    prefixes = (
        "text_encoder.",
        "model.",
        "module.",
        "conditioner.embedders.0.model.",
    )
    for prefix in prefixes:
        variants.append(prefix + target)
    if target.startswith("model."):
        variants.append(target[len("model."):])
    if target.startswith("model.language_model."):
        language_target = "model." + target[len("model.language_model."):]
        variants.extend((language_target, language_target[len("model."):]))
    return tuple(dict.fromkeys(variants))


def _find_source_key(keys: set[str], target: str) -> str | None:
    for candidate in _source_variants(target):
        if candidate in keys:
            return candidate
    matches = [key for key in keys if key.endswith("." + target)]
    if len(matches) == 1:
        return matches[0]
    return None


def _allowed_missing(key: str) -> bool:
    return any(
        token in key
        for token in (
            "vision_tower",
            "multi_modal_projector",
            "lm_head",
        )
    )


def _allowed_unused(key: str) -> bool:
    return key == "spiece_model" or _allowed_missing(key) or any(
        token in key
        for token in (
            "vision_model",
            "multimodal",
        )
    )


def _logical_dtype(meta_tensor: Any) -> Any:
    import torch

    dtype = getattr(meta_tensor, "dtype", torch.bfloat16)
    return dtype if getattr(dtype, "is_floating_point", False) else torch.bfloat16


def _load_tensor(reader: Any, key: str) -> Any:
    try:
        return reader.get_tensor(key)
    except Exception as exc:
        raise QuantizedTextModelError(f"cannot read packed FP4 tensor: {key}") from exc


def _load_packed_tensor(reader: Any, keys: set[str], name: str, meta: Any) -> tuple[Any, set[str]]:
    from comfy_kitchen.tensor.base import QuantizedTensor
    from comfy_kitchen.tensor.fp8 import TensorCoreFP8Layout
    from comfy_kitchen.tensor.nvfp4 import TensorCoreNVFP4Layout

    scale_name, scale2_name = name + "_scale", name + "_scale_2"
    metadata_name = name.removesuffix(".weight") + ".comfy_quant"
    consumed = {name}
    metadata: dict[str, Any] | None = None
    if metadata_name in keys:
        metadata = json.loads(bytes(_load_tensor(reader, metadata_name).tolist()).decode("utf-8"))
        if not isinstance(metadata, dict):
            raise QuantizedTextModelError(f"invalid packed format metadata: {name}")
        consumed.add(metadata_name)
    if scale_name not in keys and scale2_name not in keys and metadata is None:
        return _load_tensor(reader, name).to(dtype=_logical_dtype(meta)), consumed
    if scale_name not in keys:
        raise QuantizedTextModelError(f"missing quantization scale: {name}")
    consumed.add(scale_name)
    common = {"orig_dtype": _logical_dtype(meta), "orig_shape": tuple(int(item) for item in meta.shape)}
    format_name = metadata.get("format") if metadata is not None else "nvfp4"
    if format_name == "nvfp4":
        if scale2_name not in keys:
            raise QuantizedTextModelError(f"incomplete NVFP4 scale pair for text tensor: {name}")
        params = TensorCoreNVFP4Layout.Params(scale=_load_tensor(reader, scale2_name),
                                             block_scale=_load_tensor(reader, scale_name), **common)
        consumed.add(scale2_name)
        layout = "TensorCoreNVFP4Layout"
    elif format_name == "float8_e4m3fn" and scale2_name not in keys:
        params = TensorCoreFP8Layout.Params(scale=_load_tensor(reader, scale_name), **common)
        layout = "TensorCoreFP8Layout"
    else:
        raise QuantizedTextModelError(f"unsupported packed format: {name}: {format_name}")
    return QuantizedTensor(_load_tensor(reader, name), layout, params), consumed


def file_word_embedding(path: Path, name: str, meta: Any, scale: Any, *, minimum_bytes: int = 64 * 1024 * 1024) -> Any | None:
    """Read exact vocabulary rows needed by inference, with a small CPU cache."""
    import torch

    if meta.numel() * meta.element_size() < minimum_bytes:
        return None
    stat = path.stat()
    fingerprint = (stat.st_size, stat.st_mtime_ns)
    with path.open("rb") as source:
        raw_size = source.read(8)
        if len(raw_size) != 8:
            raise QuantizedTextModelError("incomplete text checkpoint header")
        size = struct.unpack("<Q", raw_size)[0]
        if size > min(100 * 1024 * 1024, stat.st_size - 8):
            raise QuantizedTextModelError("invalid text checkpoint header length")
        try:
            header = json.loads(source.read(size))
        except (ValueError, UnicodeError) as exc:
            raise QuantizedTextModelError("invalid text checkpoint header") from exc
    entry = header.get(name) if isinstance(header, dict) else None
    if not isinstance(entry, dict):
        raise QuantizedTextModelError("text embedding header is missing")
    dtype = {"BF16": torch.bfloat16, "F16": torch.float16, "F32": torch.float32}.get(entry.get("dtype"))
    if dtype is None:
        return None
    shape, offsets = entry.get("shape"), entry.get("data_offsets")
    if (not isinstance(shape, list) or len(shape) != 2 or tuple(shape) != tuple(meta.shape)
            or any(type(value) is not int or value < 1 for value in shape)
            or not isinstance(offsets, list) or len(offsets) != 2
            or any(type(value) is not int for value in offsets)):
        raise QuantizedTextModelError("text embedding shape or offsets do not match the locked model")
    rows, columns = shape
    begin, end = offsets
    row_bytes = columns * torch.empty((), dtype=dtype).element_size()
    base = 8 + size
    if begin < 0 or end < begin or end - begin != rows * row_bytes or base + end > stat.st_size:
        raise QuantizedTextModelError("text embedding data bounds are invalid")
    logical_dtype = _logical_dtype(meta)

    class FileWordEmbedding(torch.nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.num_embeddings, self.embedding_dim = rows, columns
            self.register_buffer("embed_scale", scale.detach().to("cpu", copy=True), persistent=False)
            self._rows: dict[int, Any] = {}

        def forward(self, input_ids: Any) -> Any:
            current = path.stat()
            if (current.st_size, current.st_mtime_ns) != fingerprint:
                self._rows.clear()
                raise QuantizedTextModelError("text checkpoint changed during prompt encoding")
            if input_ids.dtype not in (torch.int32, torch.int64):
                raise RuntimeError("embedding indices must have integer dtype")
            ids = input_ids.detach().to("cpu").reshape(-1)
            if ids.numel() == 0:
                return torch.empty((*input_ids.shape, columns), dtype=logical_dtype, device=input_ids.device)
            if ids.min().item() < 0 or ids.max().item() >= rows:
                raise IndexError("embedding token is outside the vocabulary")
            unique, inverse = torch.unique(ids, sorted=True, return_inverse=True)
            selected = []
            with path.open("rb") as source:
                for token in unique.tolist():
                    value = self._rows.get(token)
                    if value is None:
                        source.seek(base + begin + token * row_bytes)
                        data = source.read(row_bytes)
                        if len(data) != row_bytes:
                            raise QuantizedTextModelError("incomplete text embedding row")
                        value = torch.frombuffer(bytearray(data), dtype=dtype).to(dtype=logical_dtype)
                        if len(self._rows) >= 512:
                            self._rows.pop(next(iter(self._rows)))
                        self._rows[token] = value
                    selected.append(value)
            value = torch.stack(selected).index_select(0, inverse).reshape(*input_ids.shape, columns)
            return value.to(input_ids.device) * self.embed_scale.to(device=input_ids.device, dtype=logical_dtype)

    return FileWordEmbedding()


def load_comfy_nvfp4_gemma(
    *,
    config_root: str | Path,
    weights_path: str | Path,
) -> Any:
    """Load Comfy's packed NVFP4 Gemma weights without expanding the full model in RAM."""

    import torch
    from accelerate import init_empty_weights
    from safetensors import safe_open
    from transformers import AutoConfig, Gemma3ForConditionalGeneration

    config = AutoConfig.from_pretrained(str(Path(config_root)), local_files_only=True)
    config.dtype = torch.bfloat16
    config.text_config.dtype = torch.bfloat16
    config.text_config.use_cache = False
    with init_empty_weights():
        model = Gemma3ForConditionalGeneration._from_config(config, dtype=torch.bfloat16)

    targets = model.state_dict()
    mapped: dict[str, Any] = {}
    consumed: set[str] = set()
    path = Path(weights_path)
    if not path.is_file():
        raise QuantizedTextModelError("FP4 Gemma model file is missing")
    embedding_target = "model.language_model.embed_tokens.weight"
    embedding = None

    # Read each packed tensor into its own buffer. The mapped Torch storage
    # slicing path crashed natively on Windows when a completed job reloaded it.
    with safe_open(str(path), framework="pt", device="cpu", backend="pread") as opened:
        reader = cast(_PackedTensorReader, opened)
        keys = set(reader.keys())
        for target_name, meta_tensor in targets.items():
            source_name = _find_source_key(keys, target_name)
            if source_name is None:
                continue
            if target_name == embedding_target and not any(source_name + suffix in keys for suffix in ("_scale", "_scale_2")):
                embedding = file_word_embedding(path, source_name, meta_tensor, model.model.language_model.embed_tokens.embed_scale)
                if embedding is not None:
                    consumed.add(source_name)
                    continue
            mapped[target_name], used = _load_packed_tensor(reader, keys, source_name, meta_tensor)
            consumed.update(used)

        missing = tuple(name for name in targets if name not in mapped and not _allowed_missing(name)
                        and not (embedding is not None and name == embedding_target))
        unused = tuple(
            key
            for key in keys - consumed
            if not key.endswith(("_scale", "_scale_2")) and not _allowed_unused(key)
        )
        if missing:
            raise QuantizedTextModelError(
                "FP4 Gemma weights do not match the locked text model "
                f"(missing {len(missing)} tensors)"
            )
        if unused:
            raise QuantizedTextModelError(
                "FP4 Gemma file contains unrecognised text tensors "
                f"({len(unused)} tensors)"
            )

    result = model.load_state_dict(mapped, strict=False, assign=True)
    unresolved = tuple(key for key in getattr(result, "missing_keys", ()) if not _allowed_missing(key)
                       and not (embedding is not None and key == embedding_target))
    unexpected = tuple(getattr(result, "unexpected_keys", ()))
    if unresolved or unexpected:
        raise QuantizedTextModelError(
            "FP4 Gemma assignment did not satisfy the locked model contract"
        )
    if embedding is not None:
        model.model.language_model.embed_tokens = embedding
    model.eval()
    # Prompt encoding consumes hidden states. The unused vocabulary head and
    # vision tower must not be executed or moved along with the text layers.
    return model.model.language_model


__all__ = ["QuantizedTextModelError", "load_comfy_nvfp4_gemma"]

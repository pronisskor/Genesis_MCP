from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import struct
from typing import Any


class SafetensorsFormatError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class SafetensorsTensorInfo:
    name: str
    dtype: str
    shape: tuple[int, ...]
    data_offsets: tuple[int, int]


@dataclass(frozen=True, slots=True)
class SafetensorsInspection:
    tensors: tuple[SafetensorsTensorInfo, ...]
    metadata: dict[str, str]


_MAX_HEADER_BYTES = 128 * 1024 * 1024
_MAX_TENSORS = 1_000_000
_MAX_DIMENSIONS = 16


def inspect_safetensors(path: str | Path) -> SafetensorsInspection:
    target = Path(path)
    if not target.is_file():
        raise SafetensorsFormatError("safetensors file is missing")
    size = target.stat().st_size
    if size < 10:
        raise SafetensorsFormatError("truncated safetensors file")
    with target.open("rb") as handle:
        raw_length = handle.read(8)
        if len(raw_length) != 8:
            raise SafetensorsFormatError("truncated safetensors header")
        header_length = int(struct.unpack("<Q", raw_length)[0])
        if header_length < 2 or header_length > _MAX_HEADER_BYTES or 8 + header_length > size:
            raise SafetensorsFormatError("invalid safetensors header length")
        raw_header = handle.read(header_length)
    try:
        header = json.loads(raw_header.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SafetensorsFormatError("invalid safetensors JSON header") from exc
    if not isinstance(header, dict):
        raise SafetensorsFormatError("safetensors header must be an object")

    metadata_raw = header.get("__metadata__", {})
    if metadata_raw is None:
        metadata_raw = {}
    if not isinstance(metadata_raw, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in metadata_raw.items()):
        raise SafetensorsFormatError("invalid safetensors metadata")

    tensors: list[SafetensorsTensorInfo] = []
    data_size = size - 8 - header_length
    for name, item in header.items():
        if name == "__metadata__":
            continue
        if not isinstance(name, str) or not name or not isinstance(item, dict):
            raise SafetensorsFormatError("invalid safetensors tensor entry")
        dtype = item.get("dtype")
        shape = item.get("shape")
        offsets = item.get("data_offsets")
        if not isinstance(dtype, str) or not dtype:
            raise SafetensorsFormatError(f"missing safetensors dtype for {name}")
        if not isinstance(shape, list) or not 1 <= len(shape) <= _MAX_DIMENSIONS:
            raise SafetensorsFormatError(f"invalid safetensors shape for {name}")
        if any(not isinstance(value, int) or isinstance(value, bool) or value < 0 for value in shape):
            raise SafetensorsFormatError(f"invalid safetensors shape for {name}")
        if not isinstance(offsets, list) or len(offsets) != 2:
            raise SafetensorsFormatError(f"invalid safetensors offsets for {name}")
        start, end = offsets
        if any(not isinstance(value, int) or isinstance(value, bool) for value in (start, end)):
            raise SafetensorsFormatError(f"invalid safetensors offsets for {name}")
        if start < 0 or end < start or end > data_size:
            raise SafetensorsFormatError(f"out-of-range safetensors offsets for {name}")
        tensors.append(SafetensorsTensorInfo(name, dtype, tuple(shape), (start, end)))
        if len(tensors) > _MAX_TENSORS:
            raise SafetensorsFormatError("too many safetensors tensors")
    if not tensors:
        raise SafetensorsFormatError("safetensors file contains no tensors")
    return SafetensorsInspection(tuple(tensors), dict(metadata_raw))


__all__ = ["SafetensorsFormatError", "SafetensorsInspection", "SafetensorsTensorInfo", "inspect_safetensors"]

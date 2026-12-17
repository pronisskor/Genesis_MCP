from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import struct
from typing import Any, BinaryIO


class GgufFormatError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class GgufTensorInfo:
    name: str
    dimensions: tuple[int, ...]
    type_id: int
    offset: int


@dataclass(frozen=True, slots=True)
class GgufInspection:
    version: int
    tensor_count: int
    metadata_count: int
    metadata: dict[str, Any]
    tensors: tuple[GgufTensorInfo, ...]

    @property
    def architecture(self) -> str | None:
        value = self.metadata.get("general.architecture")
        return value if isinstance(value, str) else None

    @property
    def quantization_version(self) -> int | None:
        value = self.metadata.get("general.quantization_version")
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    @property
    def alignment(self) -> int:
        value = self.metadata.get("general.alignment", 32)
        return int(value) if isinstance(value, int) and not isinstance(value, bool) else 32

    @property
    def tensor_types(self) -> frozenset[int]:
        return frozenset(tensor.type_id for tensor in self.tensors)


_MAX_STRING_BYTES = 64 * 1024 * 1024
_MAX_METADATA_ITEMS = 1_000_000
_MAX_ARRAY_ITEMS = 10_000_000
_MAX_TENSORS = 1_000_000
_MAX_DIMENSIONS = 8


def _read_exact(handle: BinaryIO, size: int) -> bytes:
    if size < 0:
        raise GgufFormatError("invalid negative read size")
    data = handle.read(size)
    if len(data) != size:
        raise GgufFormatError("truncated GGUF file")
    return data


def _unpack(handle: BinaryIO, fmt: str) -> Any:
    size = struct.calcsize(fmt)
    return struct.unpack(fmt, _read_exact(handle, size))[0]


def _read_string(handle: BinaryIO) -> str:
    length = int(_unpack(handle, "<Q"))
    if length > _MAX_STRING_BYTES:
        raise GgufFormatError("GGUF string exceeds safe limit")
    raw = _read_exact(handle, length)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise GgufFormatError("GGUF contains invalid UTF-8") from exc


def _read_metadata_value(handle: BinaryIO, value_type: int, *, depth: int = 0, keep: bool = True) -> Any:
    if depth > 4:
        raise GgufFormatError("GGUF metadata nesting is too deep")
    if value_type == 0:
        return int(_unpack(handle, "<B"))
    if value_type == 1:
        return int(_unpack(handle, "<b"))
    if value_type == 2:
        return int(_unpack(handle, "<H"))
    if value_type == 3:
        return int(_unpack(handle, "<h"))
    if value_type == 4:
        return int(_unpack(handle, "<I"))
    if value_type == 5:
        return int(_unpack(handle, "<i"))
    if value_type == 6:
        return float(_unpack(handle, "<f"))
    if value_type == 7:
        value = int(_unpack(handle, "<B"))
        if value not in {0, 1}:
            raise GgufFormatError("invalid GGUF boolean value")
        return bool(value)
    if value_type == 8:
        return _read_string(handle)
    if value_type == 9:
        element_type = int(_unpack(handle, "<I"))
        count = int(_unpack(handle, "<Q"))
        if count > _MAX_ARRAY_ITEMS:
            raise GgufFormatError("GGUF metadata array exceeds safe limit")
        if keep:
            return tuple(_read_metadata_value(handle, element_type, depth=depth + 1, keep=True) for _ in range(count))
        for _ in range(count):
            _read_metadata_value(handle, element_type, depth=depth + 1, keep=False)
        return None
    if value_type == 10:
        return int(_unpack(handle, "<Q"))
    if value_type == 11:
        return int(_unpack(handle, "<q"))
    if value_type == 12:
        return float(_unpack(handle, "<d"))
    raise GgufFormatError(f"unsupported GGUF metadata value type: {value_type}")


def inspect_gguf(path: str | Path) -> GgufInspection:
    target = Path(path)
    if not target.is_file():
        raise GgufFormatError("GGUF file is missing")
    with target.open("rb") as handle:
        if _read_exact(handle, 4) != b"GGUF":
            raise GgufFormatError("invalid GGUF magic")
        version = int(_unpack(handle, "<I"))
        if version not in {2, 3}:
            raise GgufFormatError(f"unsupported GGUF version: {version}")
        tensor_count = int(_unpack(handle, "<Q"))
        metadata_count = int(_unpack(handle, "<Q"))
        if tensor_count < 1 or tensor_count > _MAX_TENSORS:
            raise GgufFormatError("invalid GGUF tensor count")
        if metadata_count < 1 or metadata_count > _MAX_METADATA_ITEMS:
            raise GgufFormatError("invalid GGUF metadata count")

        metadata: dict[str, Any] = {}
        seen_keys: set[str] = set()
        kept_keys = {
            "general.architecture",
            "general.quantization_version",
            "general.alignment",
            "general.file_type",
            "general.name",
        }
        for _ in range(metadata_count):
            key = _read_string(handle)
            if key in seen_keys:
                raise GgufFormatError(f"duplicate GGUF metadata key: {key}")
            seen_keys.add(key)
            value_type = int(_unpack(handle, "<I"))
            value = _read_metadata_value(handle, value_type, keep=key in kept_keys)
            if key in kept_keys:
                metadata[key] = value

        tensors: list[GgufTensorInfo] = []
        names: set[str] = set()
        alignment_value = metadata.get("general.alignment", 32)
        if not isinstance(alignment_value, int) or isinstance(alignment_value, bool):
            raise GgufFormatError("invalid GGUF alignment")
        alignment = int(alignment_value)
        if alignment < 8 or alignment % 8:
            raise GgufFormatError("invalid GGUF alignment")

        for _ in range(tensor_count):
            name = _read_string(handle)
            if not name or name in names:
                raise GgufFormatError("GGUF tensor names must be unique and non-empty")
            names.add(name)
            n_dimensions = int(_unpack(handle, "<I"))
            if n_dimensions < 1 or n_dimensions > _MAX_DIMENSIONS:
                raise GgufFormatError(f"invalid GGUF tensor dimensions for {name}")
            dimensions = tuple(int(_unpack(handle, "<Q")) for _ in range(n_dimensions))
            if any(dimension < 1 for dimension in dimensions):
                raise GgufFormatError(f"invalid GGUF tensor shape for {name}")
            type_id = int(_unpack(handle, "<I"))
            offset = int(_unpack(handle, "<Q"))
            if offset % alignment:
                raise GgufFormatError(f"misaligned GGUF tensor offset for {name}")
            tensors.append(GgufTensorInfo(name, dimensions, type_id, offset))

    architecture = metadata.get("general.architecture")
    if not isinstance(architecture, str) or not architecture:
        raise GgufFormatError("GGUF general.architecture is missing")
    return GgufInspection(version, tensor_count, metadata_count, metadata, tuple(tensors))


__all__ = ["GgufFormatError", "GgufInspection", "GgufTensorInfo", "inspect_gguf"]

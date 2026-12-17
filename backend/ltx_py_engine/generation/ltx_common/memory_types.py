from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import hashlib
import json
from typing import Any, Protocol


class MemoryResource(Protocol):
    role: str
    cpu_bytes: int
    gpu_bytes: int

    @property
    def connected(self) -> bool: ...
    def move_to_cpu(self) -> None: ...
    def move_to_gpu(self) -> None: ...
    def unload(self) -> None: ...


class StreamableBlock(Protocol):
    block_id: str
    gpu_bytes: int
    workspace_gpu_bytes: int

    def move_to_gpu(self) -> None: ...
    def move_to_cpu(self) -> None: ...


@dataclass(frozen=True, slots=True)
class MemorySnapshot:
    dedicated_gpu_total_bytes: int | None
    dedicated_gpu_free_bytes: int | None
    shared_gpu_total_bytes: int | None
    shared_gpu_free_bytes: int | None
    system_ram_total_bytes: int | None
    system_ram_available_bytes: int | None
    pagefile_total_bytes: int | None
    pagefile_available_bytes: int | None
    source: str

    def canonical_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class Ltx8GbMemoryPolicy:
    max_resident_blocks: int = 2
    prefetch_blocks: int = 1
    cache_budget_bytes: int = 512 * 1024 * 1024
    allow_shared_gpu_spill: bool = False
    shared_gpu_spill_limit_bytes: int = 512 * 1024 * 1024
    allow_pagefile_fallback: bool = True
    vae_tile_size: int = 512
    vae_overlap: int = 64
    vae_temporal_size: int = 64
    vae_temporal_overlap: int = 4096

    def __post_init__(self) -> None:
        if self.max_resident_blocks < 1:
            raise ValueError("max_resident_blocks must be at least 1")
        if self.prefetch_blocks < 0 or self.prefetch_blocks >= self.max_resident_blocks:
            raise ValueError("prefetch_blocks must be from 0 to max_resident_blocks - 1")
        if self.cache_budget_bytes < 0 or self.shared_gpu_spill_limit_bytes < 0:
            raise ValueError("memory limits must be non-negative")
        if self.vae_tile_size < 1 or self.vae_overlap < 0:
            raise ValueError("invalid spatial VAE tiling policy")
        if self.vae_temporal_size < 1 or self.vae_temporal_overlap < 0:
            raise ValueError("invalid temporal VAE tiling policy")
        if self.vae_overlap >= self.vae_tile_size:
            raise ValueError("vae_overlap must be smaller than vae_tile_size")
    def effective_temporal_tiles(self, compression: int = 8) -> tuple[int, int]:
        """VAEDecodeTiled converts raw pixel values to clamped latent units."""
        if compression < 1:
            raise ValueError("temporal compression must be positive")
        overlap = self.vae_temporal_overlap
        if self.vae_temporal_size < overlap*2:
            overlap //= 2
        size = max(2, self.vae_temporal_size//compression)
        return size, max(1, min(size//2, overlap//compression))

    def effective_temporal_overlap(self) -> int:
        return self.effective_temporal_tiles()[1]*8

    def effective_spatial_overlap(self) -> int:
        return self.vae_tile_size//4 if self.vae_tile_size < self.vae_overlap*4 else self.vae_overlap

    def canonical_dict(self) -> dict[str, Any]:
        return asdict(self)

    def sha256(self) -> str:
        raw = json.dumps(self.canonical_dict(), sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True, slots=True)
class MemoryStagePlan:
    name: str
    gpu_roles: tuple[str, ...] = ()
    cpu_roles: tuple[str, ...] = ()
    release_before: tuple[str, ...] = ()
    release_after: tuple[str, ...] = ()
    temporary_gpu_bytes: int = 0
    temporary_cpu_bytes: int = 0
    cache_bytes: int = 0
    pinned_cpu_bytes: int = 0

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("memory stage name is required")
        if min(self.temporary_gpu_bytes, self.temporary_cpu_bytes, self.cache_bytes, self.pinned_cpu_bytes) < 0:
            raise ValueError("memory stage byte counts must be non-negative")
        if len(set(self.gpu_roles)) != len(self.gpu_roles) or len(set(self.cpu_roles)) != len(self.cpu_roles):
            raise ValueError("memory stage roles must be unique")
        if set(self.gpu_roles) & set(self.cpu_roles):
            raise ValueError("a memory resource cannot be both CPU and GPU resident in one stage")

    def with_estimates(
        self,
        *,
        temporary_gpu_bytes: int,
        temporary_cpu_bytes: int,
        cache_bytes: int,
    ) -> "MemoryStagePlan":
        return replace(
            self,
            temporary_gpu_bytes=max(0, int(temporary_gpu_bytes)),
            temporary_cpu_bytes=max(0, int(temporary_cpu_bytes)),
            cache_bytes=max(0, int(cache_bytes)),
        )


@dataclass(frozen=True, slots=True)
class MemoryDecision:
    accepted: bool
    stage: str
    gpu_peak_bytes: int
    cpu_peak_bytes: int
    gpu_capacity_bytes: int | None
    system_ram_capacity_bytes: int | None
    pagefile_capacity_bytes: int | None
    uses_shared_gpu: bool
    uses_pagefile: bool
    reasons: tuple[str, ...]
    snapshot: MemorySnapshot
    shared_gpu_capacity_bytes: int | None = None
    shared_gpu_overflow_bytes: int = 0
    pinned_cpu_bytes: int = 0
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Ltx8GbStageSchedule:
    prompt: MemoryStagePlan
    stage1: MemoryStagePlan
    upscale: MemoryStagePlan
    stage2: MemoryStagePlan
    decode: MemoryStagePlan

    @classmethod
    def default(cls, *, include_sulphur_lora: bool = True) -> "Ltx8GbStageSchedule":
        lora_roles = ("sulphur_lora",) if include_sulphur_lora else ()
        return cls(
            prompt=MemoryStagePlan(
                name="prompt",
                gpu_roles=(),
                cpu_roles=("text_encoder",),
                release_after=("text_encoder", "text_projection"),
            ),
            stage1=MemoryStagePlan(
                name="stage1",
                gpu_roles=(),
                cpu_roles=("transformer", "video_vae", "audio_vae", "spatial_upscaler") + lora_roles,
            ),
            upscale=MemoryStagePlan(
                name="latent-upscale",
                gpu_roles=("spatial_upscaler",),
                cpu_roles=("transformer", "video_vae", "audio_vae") + lora_roles,
                release_after=("spatial_upscaler",),
            ),
            stage2=MemoryStagePlan(
                name="stage2",
                gpu_roles=(),
                cpu_roles=("transformer", "video_vae", "audio_vae") + lora_roles,
                release_after=lora_roles,
            ),
            decode=MemoryStagePlan(
                name="decode",
                gpu_roles=(),
                cpu_roles=("transformer", "video_vae", "audio_vae"),
                release_after=("video_vae", "audio_vae", "transformer"),
            ),
        )

    def by_name(self, name: str) -> MemoryStagePlan:
        mapping = {
            "prompt": self.prompt,
            "stage1": self.stage1,
            "latent-upscale": self.upscale,
            "stage2": self.stage2,
            "decode": self.decode,
        }
        try:
            return mapping[name]
        except KeyError as exc:
            raise KeyError(f"unknown 8GB stage: {name}") from exc


__all__ = [
    "Ltx8GbMemoryPolicy",
    "Ltx8GbStageSchedule",
    "MemoryDecision",
    "MemoryResource",
    "MemorySnapshot",
    "MemoryStagePlan",
    "StreamableBlock",
]

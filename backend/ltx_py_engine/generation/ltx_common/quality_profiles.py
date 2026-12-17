from __future__ import annotations

from dataclasses import dataclass, replace
import math
from typing import Any


def validate_owner_advanced_inputs(inputs: dict[str, Any]) -> None:
    quality_profile_for_sampler(inputs.get("sampler", "euler"))
    if inputs.get("image_interpolation", "bicubic") not in {"bicubic", "bilinear"}:
        raise ValueError("image_interpolation must be bicubic or bilinear")
    for key, default, minimum, maximum in (
        ("resolution_target_mp", None, 0.01, 10.0),
        ("image_condition_strength", 0.9, 0.0, 1.0),
    ):
        value = inputs.get(key, default)
        if value is None and key not in inputs:
            continue
        if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or not minimum <= value <= maximum):
            raise ValueError(f"{key} must be finite and from {minimum} to {maximum}")


@dataclass(frozen=True, slots=True)
class LtxSamplingStageProfile:
    sigmas: tuple[float, ...]
    sampler: str
    cfg: float


@dataclass(frozen=True, slots=True)
class LtxNagProfile:
    enabled: bool
    scale: float
    alpha: float
    tau: float
    inplace: bool


@dataclass(frozen=True, slots=True)
class LtxOutputEncodingProfile:
    codec: str
    pixel_format: str
    crf: int
    audio_codec: str


@dataclass(frozen=True, slots=True)
class LtxQualityProfile:
    profile_id: str
    stage1: LtxSamplingStageProfile
    stage1_finish: LtxSamplingStageProfile
    stage2: LtxSamplingStageProfile
    nag: LtxNagProfile
    sulphur_lora_strength: float
    audio_enabled: bool
    audio_normalization_factors: tuple[float, ...]
    internal_x2_enabled: bool
    internal_x2_factor: int
    seed_policy: str
    output: LtxOutputEncodingProfile
    stage_noise_policy: str = "independent-cpu-av-streams"


def resolve_stage_seeds(seed: int) -> tuple[int, int, int]:
    """One public seed anchors the owner's 188/73/44 relative stage seeds."""
    if not 0 <= seed < 2**64:
        raise ValueError("the generation seed must be an unsigned 64-bit integer")
    return seed, (seed - 115) % (2**64), (seed - 144) % (2**64)


def quality_profile_for_sampler(sampler: str) -> LtxQualityProfile:
    if sampler not in {"euler", "heun"}:
        raise ValueError("sampler must be euler or heun")
    profile = COMFY_8GB_QUALITY_PROFILE
    return replace(profile, stage1=replace(profile.stage1, sampler=sampler),
                   stage1_finish=replace(profile.stage1_finish, sampler=sampler),
                   stage2=replace(profile.stage2, sampler=sampler))


COMFY_8GB_QUALITY_PROFILE = LtxQualityProfile(
    profile_id="comfy-ltx23-8gb-2stage-v1",
    stage1=LtxSamplingStageProfile(
        sigmas=(1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725),
        sampler="euler",
        cfg=1.0,
    ),
    stage1_finish=LtxSamplingStageProfile(
        sigmas=(0.725, 0.421875, 0.0),
        sampler="euler",
        cfg=1.0,
    ),
    stage2=LtxSamplingStageProfile(
        sigmas=(0.725, 0.421875, 0.0),
        sampler="euler",
        cfg=1.0,
    ),
    nag=LtxNagProfile(enabled=True, scale=15.0, alpha=0.4, tau=2.5, inplace=False),
    sulphur_lora_strength=1.0,
    audio_enabled=True,
    audio_normalization_factors=(1.0,),
    internal_x2_enabled=True,
    internal_x2_factor=2,
    seed_policy="single-generator-stream",  # Legacy runtime compatibility marker; see stage_noise_policy.
    output=LtxOutputEncodingProfile(codec="h264", pixel_format="yuv420p", crf=19, audio_codec="aac"),
)


__all__ = [
    "COMFY_8GB_QUALITY_PROFILE",
    "LtxNagProfile",
    "LtxOutputEncodingProfile",
    "LtxQualityProfile",
    "LtxSamplingStageProfile",
    "resolve_stage_seeds",
    "quality_profile_for_sampler",
]

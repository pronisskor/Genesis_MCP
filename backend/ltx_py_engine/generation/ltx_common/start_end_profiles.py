from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .frame_grid import actual_last_frame, compute_ltx_frame_count


@dataclass(frozen=True, slots=True)
class StartEndBehaviorProfile:
    profile_id: str
    preprocess_profile: str
    stage_profile: str
    warning_policy: str

    @staticmethod
    def frame_count(inputs: dict[str, Any]) -> int:
        duration = float(inputs.get("duration_seconds", 5.0))
        fps = int(inputs.get("fps", 24))
        return compute_ltx_frame_count(duration, fps)

    def as_metadata(self, inputs: dict[str, Any]) -> dict[str, str]:
        start_strength = float(inputs.get("start_image_strength", 0.6))
        end_strength = float(inputs.get("end_image_strength", 0.6))
        num_frames = self.frame_count(inputs)
        return {
            "ltx_start_end_profile": self.profile_id,
            "ltx_start_end_preprocess_profile": self.preprocess_profile,
            "ltx_start_end_frame_policy": "start-zero-end-actual-last-v1",
            "ltx_start_image_frame": "0",
            "ltx_end_image_frame": str(actual_last_frame(num_frames)),
            "ltx_end_image_frame_policy": "actual-last-frame",
            "ltx_start_image_strength": f"{start_strength:g}",
            "ltx_end_image_strength": f"{end_strength:g}",
            "ltx_start_end_warning_policy": self.warning_policy,
            "ltx_start_end_stage_profile": self.stage_profile,
        }


COMFY_8GB_START_END_PROFILE = StartEndBehaviorProfile(
    profile_id="comfy-8gb-start-end-v1",
    preprocess_profile="independent-stage1-long1536-h264-crf18-stage2-direct-bilinear-v1",
    stage_profile="two-keyframes-stage1-stage2-start0-endlast-v1",
    warning_policy="source-size-aspect-pixel-difference-v1",
)

OFFICIAL_START_END_PROFILE = StartEndBehaviorProfile(
    profile_id="official-start-end-v1",
    preprocess_profile="independent-official-cover-center-crop-lanczos-v1",
    stage_profile="ltx-desktop-two-keyframes-start0-endlast-v1",
    warning_policy="source-size-aspect-pixel-difference-v1",
)


__all__ = ["COMFY_8GB_START_END_PROFILE", "OFFICIAL_START_END_PROFILE", "StartEndBehaviorProfile"]

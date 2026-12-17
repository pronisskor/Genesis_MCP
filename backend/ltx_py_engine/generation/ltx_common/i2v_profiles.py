from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class I2VBehaviorProfile:
    profile_id: str
    frame_index: int
    strength: float
    preprocess_profile: str
    negative_profile: str
    nag_profile: str
    sampling_profile: str
    lora_profile: str
    stage_profile: str

    def as_metadata(self) -> dict[str, str]:
        return {
            "ltx_i2v_profile": self.profile_id,
            "ltx_i2v_preprocess_profile": self.preprocess_profile,
            "ltx_i2v_negative_profile": self.negative_profile,
            "ltx_i2v_nag_profile": self.nag_profile,
            "ltx_i2v_sampling_profile": self.sampling_profile,
            "ltx_i2v_lora_profile": self.lora_profile,
            "ltx_i2v_stage_profile": self.stage_profile,
        }


COMFY_8GB_I2V_PROFILE = I2VBehaviorProfile(
    profile_id="owner-8gb-i2v-v2",
    frame_index=0,
    strength=0.9,
    preprocess_profile="deno-2mp-stage1-long1536-h264-crf18-stage2-prepared-bilinear-guide-v2",
    negative_profile="comfy-user-negative-prompt-v1",
    nag_profile="comfy-nag-stage1-only-scale15-alpha0p4-tau2p5-v2",
    sampling_profile="owner-euler-independent-cpu-av-stage1-6-finish2-stage2-2-v2",
    lora_profile="owner-lora-off-v2",
    stage_profile="owner-appended-frame0-guide-configurable-strength-default0p9-v2",
)

OFFICIAL_I2V_PROFILE = I2VBehaviorProfile(
    profile_id="official-i2v-v1",
    frame_index=0,
    strength=1.0,
    preprocess_profile="official-cover-center-crop-lanczos-v1",
    negative_profile="official-empty-negative-v1",
    nag_profile="official-no-nag-v1",
    sampling_profile="ltx-desktop-distilled-two-stage-v1",
    lora_profile="ltx-desktop-official-distilled-stage-policy-v1",
    stage_profile="official-frame0-strength1p0-v1",
)


__all__ = ["COMFY_8GB_I2V_PROFILE", "OFFICIAL_I2V_PROFILE", "I2VBehaviorProfile"]

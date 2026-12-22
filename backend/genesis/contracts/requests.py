"""Public requests are independent of Desktop types and generation objects."""
from pathlib import Path
from typing import Literal, Annotated
from pydantic import BaseModel, ConfigDict, Field, model_validator, StringConstraints, AfterValidator

PromptText = Annotated[str, StringConstraints(strip_whitespace=False)]

def nonblank_prompt(value):
    if not value.strip():raise ValueError('프롬프트를 입력하세요.')
    return value

RATIO = Literal["1:1", "2:1", "3:2", "4:3", "5:4", "16:9", "1:2", "2:3", "3:4", "4:5", "9:16"]
VideoPreset = Literal["540p", "720p", "1080p"]
H3ReferenceRole = Literal["scene", "character", "prop"]
H3ReferenceTag = Literal["CHAR", "BG", "PROP"]
DEFAULT_NEGATIVE_PROMPT = "blurry, out of focus, overexposed, underexposed, low contrast, washed out colors, excessive noise, grainy texture, poor lighting, flickering, motion blur, distorted proportions, unnatural skin tones, deformed facial features, asymmetrical face, missing facial features, extra limbs, disfigured hands, wrong hand count, artifacts around text, inconsistent perspective, camera shake, incorrect depth of field"


class ResolutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    preset: VideoPreset = "540p"
    target_mp: float | None = Field(default=None, ge=0.01, le=10)
    ratio: RATIO = "16:9"
    ratio_basis: Literal["video", "image"] = "video"
    source_size_auto: bool = False
    source_size_explicit: bool = False


H3ReferencePixels = Annotated[int, Field(strict=True, ge=128, le=2048, multiple_of=32)]


class H3ReferenceSizeOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")
    character: H3ReferencePixels | None = Field(default=None, exclude_if=lambda value: value is None)
    background: H3ReferencePixels | None = Field(default=None, exclude_if=lambda value: value is None)
    prop: H3ReferencePixels | None = Field(default=None, exclude_if=lambda value: value is None)
    auto_offset: int | None = Field(default=None, strict=True, ge=-1920, le=1920, multiple_of=96,
                                    exclude_if=lambda value: not value)

    @model_validator(mode="before")
    @classmethod
    def drop_retired_general_size(cls, data):
        # Older drafts and queued requests can still contain this field.
        if isinstance(data, dict) and "general" in data:
            return {key: value for key, value in data.items() if key != "general"}
        return data


class VideoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False, allow_inf_nan=False)
    project_id: str = Field(min_length=1)
    model_id: str = Field(default="ltx-2.3", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,99}$")
    prompt: Annotated[PromptText, AfterValidator(nonblank_prompt)] = Field(min_length=1)
    negative_prompt: PromptText = ""
    duration_seconds: float = Field(default=5, ge=1)
    fps: int = Field(default=24, ge=1, le=60)
    seed: int = Field(default=188, ge=-(2**63), lt=2**64)
    start_image_path: str | None = None
    end_image_path: str | None = None
    reference_image_paths: list[str] = Field(default_factory=list, max_length=100)
    sampler: str = Field(default="euler", min_length=1, max_length=100)
    upscale_factor: float = Field(default=2, ge=1, le=4)
    h3_first_pass_steps: int | None = Field(default=None, strict=True, ge=1, le=6)
    h3_refine_steps: int | None = Field(default=None, strict=True, ge=0, le=1, exclude_if=lambda value: value is None)
    h3_randomize_seed: bool | None = Field(default=None, strict=True, exclude_if=lambda value: value is None)
    h3_audio_reference_ids: list[Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]] = Field(
        default_factory=list, max_length=3, exclude_if=lambda value: not value)
    h3_reference_size_overrides: dict[VideoPreset, H3ReferenceSizeOverride] = Field(
        default_factory=dict, exclude_if=lambda value: not value)
    resolution: ResolutionRequest = Field(default_factory=ResolutionRequest)
    image_interpolation: Literal["bicubic", "bilinear"] = "bicubic"
    image_condition_strength: float = Field(default=0.9, ge=0, le=1)

    @model_validator(mode="after")
    def check_builtin_settings(self):
        if self.h3_audio_reference_ids:
            if self.model_id != "minimax-h3":
                raise ValueError("참조 음성은 MiniMax H3에서만 사용할 수 있습니다.")
            if len(set(self.h3_audio_reference_ids)) != len(self.h3_audio_reference_ids):
                raise ValueError("같은 참조 음성을 두 번 선택할 수 없습니다.")
        if self.model_id != "minimax-h3" and (self.h3_first_pass_steps is not None or self.h3_refine_steps is not None):
            raise ValueError("이 계산 단계 선택은 MiniMax H3에서만 사용할 수 있습니다.")
        if self.model_id != "minimax-h3" and self.h3_reference_size_overrides:
            raise ValueError("레퍼런스 크기 설정은 MiniMax H3에서만 사용할 수 있습니다.")
        if self.model_id != "minimax-h3" and (self.seed < 0 or self.h3_randomize_seed is not None):
            raise ValueError("음수 시드와 이 시드 변경 방식은 MiniMax H3에서만 사용할 수 있습니다.")
        if self.model_id == "ltx-2.3":
            if self.upscale_factor != 2:
                raise ValueError("LTX 영상 생성은 2배 업스케일을 사용합니다.")
            if self.sampler not in {"euler", "heun"}:
                raise ValueError("지원되지 않는 LTX 샘플러입니다.")
            if self.reference_image_paths:
                raise ValueError("LTX는 시작·끝 사진을 사용합니다.")
        return self

    @model_validator(mode="after")
    def check_images(self):
        self.start_image_path = self.start_image_path or None
        self.end_image_path = self.end_image_path or None
        if self.model_id == "ltx-2.3" and self.end_image_path and not self.start_image_path:
            raise ValueError("끝 사진에는 시작 사진이 필요합니다.")
        return self


class QueuedH3Continuation(VideoRequest):
    """Internal job bound to the saved result of a preceding queue item."""
    model_id: Literal['minimax-h3'] = 'minimax-h3'
    source_result_id: str = Field(pattern=r'^[a-f0-9]{32}$')


class GeneratedArtifact(BaseModel):
    path: Path
    media_type: str
    metadata: dict = Field(default_factory=dict)


class VideoContinuationRequest(BaseModel):
    """A project result is the only source; dimensions/FPS come from its media."""
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    project_id: str = Field(min_length=1)
    source_result_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    prompt: Annotated[PromptText, AfterValidator(nonblank_prompt)] = Field(min_length=1)
    negative_prompt: PromptText = ''
    duration_seconds: float = Field(default=5, ge=1)
    seed: int = Field(default=188, ge=0, lt=2**64)
    sampler: Literal['euler', 'heun'] = 'euler'


class ImageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    project_id: str = Field(min_length=1)
    prompt: Annotated[PromptText, AfterValidator(nonblank_prompt)] = Field(min_length=1)
    model_id: Literal["z-image-turbo"] = "z-image-turbo"
    width: int = Field(default=768, ge=256, le=2048)
    height: int = Field(default=768, ge=256, le=2048)
    seed: int = Field(default=188, ge=0, lt=2**64)
    num_images: int = Field(default=1, ge=1, le=4)
    num_steps: int = Field(default=9, ge=1, le=50)

    @model_validator(mode="after")
    def check_dimensions(self):
        if self.width>2048 or self.height>2048 or self.width%16 or self.height%16:raise ValueError('이미지 크기는 256–2048 사이의 16픽셀 단위여야 합니다.')
        return self

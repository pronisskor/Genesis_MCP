from __future__ import annotations

from dataclasses import dataclass, field, replace
import math
from pathlib import Path
from typing import Any, Callable, cast

from ...contracts.engine_adapter_types import PreparedJob

from .conditioning import LtxConditioningPlan
from .frame_grid import actual_last_frame, compute_ltx_frame_count
from .gguf_models import ModelBundleValidationReport
from .i2v_preprocessing import prepare_comfy_i2v_stage_images, prepare_continuation_i2v_stage_images
from .memory_estimates import Ltx8GbStageEstimator
from .memory_manager import Ltx8GbMemoryManager
from .quality_profiles import resolve_stage_seeds, validate_owner_advanced_inputs
from .start_end_preprocessing import prepare_start_end_stage_images


_RESOLUTIONS: dict[str, tuple[int, int]] = {
    "540p": (1024, 576),
    "720p": (1280, 704),
}

OWNER_WORKFLOW_SHA256 = "681689638d9692855785f2e95793b791cec65f6f0a18c49f0e90a926deb91afa"


def owner_aligned_dimensions(source_width: int, source_height: int, target_mp: float) -> tuple[int, int]:
    """Deno Keep Input Ratio: area, ratio, then distance over 32-pixel candidates."""
    if (isinstance(target_mp, bool) or not math.isfinite(float(target_mp))
        or not 0.01 <= float(target_mp) <= 10.0 or min(source_width, source_height) <= 0):
        raise ValueError("resolution target must be finite, from 0.01 to 10 MP, with a positive source ratio")
    pixels = float(target_mp) * 1_000_000
    ratio = source_width / source_height
    scale = math.sqrt(pixels / (source_width * source_height))
    base_width, base_height = max(32.0, source_width * scale), max(32.0, source_height * scale)
    rounders: tuple[Callable[[float], int], ...] = (lambda value:max(32, math.floor(value/32)*32),
                lambda value:max(32, math.floor(value/32+0.5)*32),
                lambda value:max(32, math.ceil(value/32)*32))
    candidates: set[tuple[int, int]] = set()
    for rounder in rounders:
        width = rounder(base_width)
        height = rounder(base_height)
        for other in rounders:
            candidates.add((width, other(width/ratio)))
            candidates.add((other(height*ratio), height))
    candidates.add((rounders[1](base_width), rounders[1](base_height)))

    def score(dims: tuple[int, int]) -> tuple[float, float, float, int, int]:
        width, height = dims
        return (abs(width*height-pixels)/pixels, abs(width/height-ratio)/ratio,
                abs(width-base_width)/base_width + abs(height-base_height)/base_height, width, height)

    return min(candidates, key=score)


def preset_target_mp(preset: str) -> float:
    width, height = _RESOLUTIONS[preset]
    return width*height / 4_000_000


@dataclass
class Ltx8GbPreparedJob(PreparedJob):
    request: dict[str, Any]
    conditioning: LtxConditioningPlan
    result_path: Path
    width: int
    height: int
    low_width: int
    low_height: int
    num_frames: int
    frame_rate: float
    seed: int
    bundle_id: str
    temp_dir: Path
    stage1_start_image: Path | None = None
    stage2_start_image: Path | None = None
    start_image_strength: float | None = None
    stage1_end_image: Path | None = None
    stage2_end_image: Path | None = None
    end_image_strength: float | None = None
    start_frame: int = 0
    end_frame: int | None = None
    conditioning_warnings: tuple[str, ...] = ()
    prompt_cache_metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def stage_seeds(self) -> tuple[int, int, int]:
        return resolve_stage_seeds(self.seed)

    @property
    def sampler(self) -> str:
        return self.request["inputs"].get("sampler", "euler")

    @property
    def resolution_target_mp(self) -> float | None:
        return self.request["inputs"].get("resolution_target_mp")

    @property
    def image_interpolation(self) -> str:
        return self.request["inputs"].get("image_interpolation", "bicubic")

    @property
    def image_condition_strength(self) -> float:
        return self.request["inputs"].get("image_condition_strength", 0.9)

    def execution_metadata(self) -> dict[str, Any]:
        inputs = self.request["inputs"]
        metadata = {
            "version": 1,
            "workflowSha256": OWNER_WORKFLOW_SHA256,
            "sampler": self.sampler,
            "resolutionTargetMP": self.resolution_target_mp,
            "imageInterpolation": self.image_interpolation,
            "imageConditionStrength": self.image_condition_strength,
            "stage1Width": self.low_width, "stage1Height": self.low_height,
            "width": self.width, "height": self.height,
            "seed": str(self.seed), "stageSeeds": [str(value) for value in self.stage_seeds],
            "resolvedProfile": self.resolved_profile, "bundleId": self.bundle_id,
            "qualityProfile": f"owner-{self.sampler}-independent-cpu-av-6-2-2-v3",
            "conditioningProfile": f"owner-8gb-{self.conditioning.mode}-v2",
            "samplerEvaluations": [6, 2, 2] if self.sampler == "euler" else [12, 3, 3],
            "frameCount": self.num_frames, "fps": self.frame_rate,
            "mode": self.conditioning.mode,
            "startImageStrength": self.start_image_strength,
            "endImageStrength": self.end_image_strength,
            "startFrame": self.start_frame, "endFrame": self.end_frame,
            "negativePrompt": str(inputs.get("negative_prompt", "")),
            "imageGuideApplied": bool(self.conditioning.images),
            "promptCache": dict(self.prompt_cache_metadata),
            "nagStages": ["stage1"], "loraProfile": "owner-lora-off-v2",
            "encoding": {"codec":"h264", "pixelFormat":"yuv420p", "crf":19,
                         "audioCodec":"aac", "colorSpace":"bt709", "colorRange":"tv", "trimToAudio":False},
        }
        if inputs.get('image_preprocess_profile') is not None:
            metadata['imagePreprocessProfile'] = inputs['image_preprocess_profile']
        return metadata


def resolve_8gb_dimensions(inputs: dict[str, Any]) -> tuple[int, int]:
    width = inputs.get("width")
    height = inputs.get("height")
    if inputs.get("genesis_resolution_resolved") is True and isinstance(width, int) and isinstance(height, int):
        final = (width, height)
    elif inputs.get("resolution_target_mp") is not None:
        if inputs.get("source_width") is not None and inputs.get("source_height") is not None:
            source_width, source_height = int(inputs["source_width"]), int(inputs["source_height"])
        else:
            source_width, source_height = (int(value) for value in str(inputs.get("aspect_ratio") or "16:9").split(":"))
        low_width, low_height = owner_aligned_dimensions(source_width, source_height, inputs["resolution_target_mp"])
        final = (low_width*2, low_height*2)
        if width is not None and height is not None and (width,height) != final:
            raise ValueError("explicit output dimensions disagree with the resolution MP target")
    elif isinstance(width, int) and not isinstance(width, bool) and isinstance(height, int) and not isinstance(height, bool):
        final = (int(width), int(height))
    else:
        resolution = str(inputs.get("video_resolution") or "540p")
        try:
            final = _RESOLUTIONS[resolution]
        except KeyError as exc:
            raise ValueError("8GB video_resolution must be 540p or 720p") from exc
        if str(inputs.get("aspect_ratio") or "16:9") == "9:16":
            final = (final[1], final[0])
    if min(final) < 256 or max(final) > 8192 or final[0] % 64 or final[1] % 64:
        raise ValueError("8GB two-stage output dimensions must be from 256 to 8192 and divisible by 64")
    return final


def compute_8gb_num_frames(duration: float, fps: int) -> int:
    return compute_ltx_frame_count(duration, fps)


class Ltx8GbJobPreparer:
    """Build the resolved 8GB request and its stage-specific image inputs."""

    def __init__(
        self,
        *,
        input_resolver: Callable[[str], Path],
        estimator: Ltx8GbStageEstimator,
        memory_manager: Ltx8GbMemoryManager,
    ) -> None:
        self.input_resolver = input_resolver
        self.estimator = estimator
        self.memory_manager = memory_manager

    def prepare(
        self,
        request: dict[str, Any],
        conditioning: LtxConditioningPlan,
        workspace: Path,
        bundle: ModelBundleValidationReport,
    ) -> Ltx8GbPreparedJob:
        raw_inputs = request.get("inputs")
        inputs: dict[str, Any] = dict(cast(dict[str, Any], raw_inputs)) if isinstance(raw_inputs, dict) else {}
        validate_owner_advanced_inputs(inputs)
        if "image_condition_strength" in inputs:
            conditioning = replace(conditioning, images=tuple(
                replace(image, strength=inputs.get(f"{image.role}_image_strength", inputs["image_condition_strength"]))
                for image in conditioning.images
            ))
        if inputs.get("resolution_target_mp") is not None and conditioning.images and not inputs.get("genesis_resolution_resolved"):
            from PIL import Image, ImageOps

            with Image.open(self.input_resolver(conditioning.images[0].source)) as source:
                source_width, source_height = ImageOps.exif_transpose(source).size
            inputs["source_width"], inputs["source_height"] = owner_aligned_dimensions(source_width, source_height, 2.0)
        width, height = resolve_8gb_dimensions(inputs)
        duration = float(inputs.get("duration_seconds", 5.0))
        fps = int(inputs.get("fps", 24))
        seed = int(inputs.get("seed", 0))
        if not math.isfinite(duration) or duration < 1.0 or not 1 <= fps <= 60 or seed < 0:
            raise ValueError("invalid 8GB duration, fps, or seed")
        if conditioning.mode not in {"t2v", "i2v", "start_end"}:
            raise ValueError("unsupported 8GB LTX conditioning mode")
        image_profile = inputs.get('image_preprocess_profile')
        if image_profile is not None:
            if image_profile != 'continuation-source-geometry-v1':
                raise ValueError('unsupported image preprocessing profile')
            if conditioning.mode != 'i2v':
                raise ValueError('continuation image preprocessing requires i2v')

        job_workspace = Path(workspace) / str(request["job_id"])
        output_dir = job_workspace / "output"
        temp_dir = job_workspace / "temp" / "ltx-8gb"
        output_dir.mkdir(parents=True, exist_ok=True)
        temp_dir.mkdir(parents=True, exist_ok=True)
        result_path = output_dir / f"{request['output']['prefix']}.mp4"

        stage1_start_image: Path | None = None
        stage2_start_image: Path | None = None
        start_image_strength: float | None = None
        stage1_end_image: Path | None = None
        stage2_end_image: Path | None = None
        end_image_strength: float | None = None
        conditioning_warnings: tuple[str, ...] = ()
        num_frames = compute_8gb_num_frames(duration, fps)

        if conditioning.mode == "i2v":
            start = conditioning.images[0]
            if start.role != "start" or not 0 <= float(start.strength) <= 1:
                raise ValueError("8GB I2V requires a start guide with strength from 0 to 1")
            source_path = Path(self.input_resolver(start.source)).resolve()
            prepare_images = (prepare_continuation_i2v_stage_images
                              if image_profile is not None else prepare_comfy_i2v_stage_images)
            image_options = {} if image_profile is not None else {'interpolation': str(inputs.get('image_interpolation', 'bicubic'))}
            prepared_images = prepare_images(
                source_path,
                temp_dir / "i2v",
                stage1_width=width // 2,
                stage1_height=height // 2,
                stage2_width=width,
                stage2_height=height,
                strength=float(start.strength),
                **image_options,
            )
            stage1_start_image = prepared_images.stage1
            stage2_start_image = prepared_images.stage2
            start_image_strength = prepared_images.strength
        elif conditioning.mode == "start_end":
            start, end = conditioning.images
            if start.role != "start" or end.role != "end":
                raise ValueError("8GB start/end image roles are invalid")
            start_path = Path(self.input_resolver(start.source)).resolve()
            end_path = Path(self.input_resolver(end.source)).resolve()
            prepared_images = prepare_start_end_stage_images(
                start_path,
                end_path,
                temp_dir / "start-end",
                stage1_width=width // 2,
                stage1_height=height // 2,
                stage2_width=width,
                stage2_height=height,
                num_frames=num_frames,
                start_strength=float(start.strength),
                end_strength=float(end.strength),
                interpolation=str(inputs.get("image_interpolation", "bicubic")),
            )
            stage1_start_image = prepared_images.stage1_start
            stage2_start_image = prepared_images.stage2_start
            start_image_strength = prepared_images.start_strength
            stage1_end_image = prepared_images.stage1_end
            stage2_end_image = prepared_images.stage2_end
            end_image_strength = prepared_images.end_strength
            conditioning_warnings = prepared_images.warnings

        estimates = self.estimator.estimate(
            width=width,
            height=height,
            num_frames=num_frames,
            audio_enabled=True,
        )
        self.memory_manager.set_schedule(estimates.apply(self.memory_manager.schedule))

        return Ltx8GbPreparedJob(
            job_id=str(request["job_id"]),
            kind=str(request["kind"]),
            workspace=job_workspace,
            output_path=output_dir,
            resolved_profile=str(request.get("profile") or "8gb"),
            request={**request, "inputs": dict(inputs)},
            conditioning=conditioning,
            result_path=result_path,
            width=width,
            height=height,
            low_width=width // 2,
            low_height=height // 2,
            num_frames=num_frames,
            frame_rate=float(fps),
            seed=seed,
            bundle_id=bundle.bundle_id,
            temp_dir=temp_dir,
            stage1_start_image=stage1_start_image,
            stage2_start_image=stage2_start_image,
            start_image_strength=start_image_strength,
            stage1_end_image=stage1_end_image,
            stage2_end_image=stage2_end_image,
            end_image_strength=end_image_strength,
            start_frame=0,
            end_frame=actual_last_frame(num_frames) if conditioning.mode == "start_end" else None,
            conditioning_warnings=conditioning_warnings,
        )


__all__ = [
    "Ltx8GbJobPreparer",
    "Ltx8GbPreparedJob",
    "compute_8gb_num_frames",
    "resolve_8gb_dimensions",
    "owner_aligned_dimensions",
    "preset_target_mp",
]

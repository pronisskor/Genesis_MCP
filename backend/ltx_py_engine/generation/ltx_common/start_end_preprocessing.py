from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .i2v_preprocessing import prepare_comfy_i2v_stage_images
from .start_end_policy import assess_start_end_sources
from .frame_grid import actual_last_frame


@dataclass(frozen=True, slots=True)
class PreparedStartEndImages:
    stage1_start: Path
    stage1_end: Path
    stage2_start: Path
    stage2_end: Path
    start_frame: int
    end_frame: int
    start_strength: float
    end_strength: float
    warnings: tuple[str, ...]


def prepare_start_end_stage_images(
    start_source: Path,
    end_source: Path,
    output_dir: Path,
    *,
    stage1_width: int,
    stage1_height: int,
    stage2_width: int,
    stage2_height: int,
    num_frames: int,
    start_strength: float,
    end_strength: float,
    longer_size: int = 1536,
    crf: int = 18,
    interpolation: str = "bicubic",
) -> PreparedStartEndImages:
    if num_frames < 2:
        raise ValueError("start/end generation requires at least two frames")
    if not 0.0 <= float(start_strength) <= 1.0 or not 0.0 <= float(end_strength) <= 1.0:
        raise ValueError("start/end image strengths must be from 0 to 1")
    assessment = assess_start_end_sources(start_source, end_source, width=stage2_width, height=stage2_height)
    start = prepare_comfy_i2v_stage_images(
        Path(start_source), Path(output_dir) / "start",
        stage1_width=stage1_width, stage1_height=stage1_height,
        stage2_width=stage2_width, stage2_height=stage2_height,
        longer_size=longer_size, crf=crf, interpolation=interpolation, strength=start_strength,
    )
    end = prepare_comfy_i2v_stage_images(
        Path(end_source), Path(output_dir) / "end",
        stage1_width=stage1_width, stage1_height=stage1_height,
        stage2_width=stage2_width, stage2_height=stage2_height,
        longer_size=longer_size, crf=crf, interpolation=interpolation, strength=end_strength,
    )
    return PreparedStartEndImages(
        stage1_start=start.stage1,
        stage1_end=end.stage1,
        stage2_start=start.stage2,
        stage2_end=end.stage2,
        start_frame=0,
        end_frame=actual_last_frame(num_frames),
        start_strength=float(start_strength),
        end_strength=float(end_strength),
        warnings=assessment.warnings,
    )


__all__ = ["PreparedStartEndImages", "prepare_start_end_stage_images"]

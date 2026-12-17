from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image


@dataclass(frozen=True, slots=True)
class StartEndSourceAssessment:
    warnings: tuple[str, ...]


def _image_info(path: Path) -> tuple[int, int, np.ndarray]:
    if not Path(path).is_file():
        raise ValueError("start/end image is unavailable")
    with Image.open(path) as opened:
        image = opened.convert("RGB")
        width, height = image.size
        if min(width, height) < 64:
            raise ValueError("start/end image edge must be at least 64 pixels")
        if width * height > 80_000_000:
            raise ValueError("start/end image exceeds the supported pixel count")
        thumb = image.resize((64, 64), Image.Resampling.BILINEAR)
        array = np.asarray(thumb, dtype=np.float32) / 255.0
    return width, height, array


def _retained_fraction(source_w: int, source_h: int, target_w: int, target_h: int) -> float:
    source_ratio = source_w / source_h
    target_ratio = target_w / target_h
    if source_ratio > target_ratio:
        return target_ratio / source_ratio
    return source_ratio / target_ratio


def assess_start_end_sources(start: Path, end: Path, *, width: int, height: int) -> StartEndSourceAssessment:
    if min(width, height) < 2:
        raise ValueError("target dimensions are invalid")
    sw, sh, start_thumb = _image_info(Path(start))
    ew, eh, end_thumb = _image_info(Path(end))
    warnings: list[str] = []
    for role, iw, ih in (("START", sw, sh), ("END", ew, eh)):
        scale = max(width / iw, height / ih)
        if scale > 2.0:
            warnings.append(f"{role}_UPSCALE_OVER_2X")
        if _retained_fraction(iw, ih, width, height) < 0.70:
            warnings.append(f"{role}_HEAVY_CENTER_CROP")
    start_ratio = sw / sh
    end_ratio = ew / eh
    ratio_gap = max(start_ratio / end_ratio, end_ratio / start_ratio)
    if ratio_gap > 1.5:
        warnings.append("START_END_ASPECT_MISMATCH")
    if float(np.mean(np.abs(start_thumb - end_thumb))) > 0.45:
        warnings.append("START_END_PIXEL_DIFFERENCE")
    return StartEndSourceAssessment(tuple(warnings))


__all__ = ["StartEndSourceAssessment", "assess_start_end_sources"]

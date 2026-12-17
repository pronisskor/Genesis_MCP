from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from io import BytesIO
from typing import Any

import numpy as np
from PIL import Image, ImageOps

from .i2v_profiles import COMFY_8GB_I2V_PROFILE


@dataclass(frozen=True, slots=True)
class PreparedI2VImages:
    stage1: Path
    stage2: Path
    frame_index: int
    strength: float


def _resize(image: Any, width: int, height: int, interpolation: str) -> Any:
    import torch.nn.functional as F

    if interpolation not in {"bicubic", "bilinear"}:
        raise ValueError("image interpolation must be bicubic or bilinear")
    return F.interpolate(image, size=(height, width), mode=interpolation, align_corners=False)


def _loader_image(image: Any, width: int, height: int, interpolation: str) -> Any:
    """Deno loader: resize to cover, center crop, then clamp the prepared 2MP image."""
    source_height, source_width = image.shape[-2:]
    scale = max(width/source_width, height/source_height)
    scaled_width, scaled_height = max(1, round(source_width*scale)), max(1, round(source_height*scale))
    resized = _resize(image, scaled_width, scaled_height, interpolation)
    left, top = max(0, (scaled_width-width)//2), max(0, (scaled_height-height)//2)
    return resized[:, :, top:top+height, left:left+width].clamp(0.0, 1.0)


def _guide_image(image: Any, width: int, height: int) -> Any:
    """LTXVAddGuide: center crop first, then bilinear resize in float32."""
    source_height, source_width = image.shape[-2:]
    source_ratio, target_ratio = source_width/source_height, width/height
    left = round((source_width-source_width*target_ratio/source_ratio)/2) if source_ratio > target_ratio else 0
    top = round((source_height-source_height*source_ratio/target_ratio)/2) if source_ratio < target_ratio else 0
    return _resize(image[:, :, top:source_height-top, left:source_width-left], width, height, "bilinear")


def _h264_roundtrip(image: Any, crf: int) -> Any:
    import torch
    import av

    if crf == 0:
        return image.clone()
    if not 0 <= int(crf) <= 100:
        raise ValueError("crf must be from 0 to 100")
    height, width = image.shape[-2:]
    frame = (image[0, :, :(height//2)*2, :(width//2)*2].movedim(0, -1)*255).to(torch.uint8).numpy()
    with BytesIO() as output:
        container = av.open(output, "w", format="mp4")
        try:
            stream = container.add_stream("libx264", rate=1, options={"crf":str(int(crf)), "preset":"veryfast"})
            stream.height, stream.width = frame.shape[:2]
            encoded = av.VideoFrame.from_ndarray(frame, format="rgb24").reformat(format="yuv420p")
            container.mux(stream.encode(encoded))
            container.mux(stream.encode())
        finally:
            container.close()
        video_bytes = output.getvalue()
    with BytesIO(video_bytes) as video:
        container = av.open(video)
        try:
            stream = next(stream for stream in container.streams if stream.type == "video")
            array = next(container.decode(stream)).to_ndarray(format="rgb24")
        finally:
            container.close()
    return torch.from_numpy(array).movedim(-1, 0).unsqueeze(0).float()/255


def prepare_comfy_i2v_stage_images(
    source: Path,
    output_dir: Path,
    *,
    stage1_width: int,
    stage1_height: int,
    stage2_width: int,
    stage2_height: int,
    longer_size: int = 1536,
    crf: int = 18,
    interpolation: str = "bicubic",
    strength: float = 0.9,
) -> PreparedI2VImages:
    import torch
    from .gguf_job import owner_aligned_dimensions

    if isinstance(strength, bool) or not 0 <= float(strength) <= 1:
        raise ValueError("image strength must be from 0 to 1")
    if longer_size < 2 or min(stage1_width, stage1_height, stage2_width, stage2_height) < 2:
        raise ValueError("image dimensions must be at least 2")
    source, output_dir = Path(source), Path(output_dir)
    if not source.is_file():
        raise ValueError("start image is unavailable")
    output_dir.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as opened:
        original = ImageOps.exif_transpose(opened).convert("RGB")
        tensor = torch.from_numpy(np.asarray(original).copy()).movedim(-1, 0).unsqueeze(0).float()/255
        width, height = owner_aligned_dimensions(*original.size, 2.0)
        prepared = _loader_image(tensor, width, height, interpolation)
    scale = longer_size/max(width, height)
    long_scaled = _resize(prepared, max(2, round(width*scale)), max(2, round(height*scale)), interpolation)
    stage1 = _guide_image(_h264_roundtrip(long_scaled, crf), stage1_width, stage1_height)
    stage2 = _guide_image(prepared, stage2_width, stage2_height)
    return _save_stage_images(stage1, stage2, output_dir, float(strength))


def _save_stage_images(stage1: Any, stage2: Any, output_dir: Path, strength: float) -> PreparedI2VImages:
    paths = (output_dir/"start-image-stage1.png", output_dir/"start-image-stage2.png")
    for path, pixels in zip(paths, (stage1, stage2)):
        array = pixels[0].movedim(0, -1).numpy()
        # Keep the viewable image and the float32 encoder input in job-local temporary files.
        Image.fromarray((np.clip(array, 0, 1)*255).astype(np.uint8)).save(path, format="PNG")
        np.save(path.with_suffix(".guide.npy"), array, allow_pickle=False)
    return PreparedI2VImages(paths[0], paths[1], COMFY_8GB_I2V_PROFILE.frame_index, float(strength))


def prepare_continuation_i2v_stage_images(
    source: Path, output_dir: Path, *, stage1_width: int, stage1_height: int,
    stage2_width: int, stage2_height: int, strength: float = 1.0,
) -> PreparedI2VImages:
    """Preserve an already aligned video's full last frame, without a photo crop."""
    import torch

    if isinstance(strength, bool) or not 0 <= float(strength) <= 1:
        raise ValueError("image strength must be from 0 to 1")
    with Image.open(source) as opened:
        original = ImageOps.exif_transpose(opened).convert('RGB')
        if original.size != (stage2_width, stage2_height):
            raise ValueError('continuation source dimensions must match the final video dimensions')
        if (stage1_width*2, stage1_height*2) != original.size:
            raise ValueError('continuation stage dimensions must preserve the source ratio at x2')
        tensor = torch.from_numpy(np.asarray(original).copy()).movedim(-1, 0).unsqueeze(0).float()/255
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    stage1 = _resize(tensor, stage1_width, stage1_height, 'bilinear')
    return _save_stage_images(stage1, tensor, output_dir, float(strength))


__all__ = ["PreparedI2VImages", "prepare_comfy_i2v_stage_images", "prepare_continuation_i2v_stage_images"]

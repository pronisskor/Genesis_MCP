from __future__ import annotations

from pathlib import Path

from PIL import Image


def prepare_cover_image(source: Path, target: Path, *, width: int, height: int) -> Path:
    """Match the LTX Desktop resize-to-cover and centered-crop image preparation."""
    source = Path(source)
    target = Path(target)
    with Image.open(source) as opened:
        image = opened.convert("RGB")
        image_width, image_height = image.size
        target_ratio = width / height
        image_ratio = image_width / image_height
        if image_ratio > target_ratio:
            new_height = height
            new_width = int(image_width * (height / image_height))
        else:
            new_width = width
            new_height = int(image_height * (width / image_width))
        resized = image.resize((new_width, new_height), Image.Resampling.LANCZOS)
        left = (new_width - width) // 2
        top = (new_height - height) // 2
        prepared = resized.crop((left, top, left + width, top + height))
        target.parent.mkdir(parents=True, exist_ok=True)
        prepared.save(target, format="PNG")
    return target

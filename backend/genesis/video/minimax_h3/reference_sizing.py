"""Prepare only the temporary H3 inputs, before ComfyUI encodes references."""
import math
import shutil
from pathlib import Path, PureWindowsPath

from PIL import Image, ImageOps

from genesis.contracts.requests import H3ReferenceRole, H3ReferenceTag, VideoPreset
from genesis.resolution import PRESETS, ResolutionPlan


CHARACTER_EDGE = {"540p": 384, "720p": 512, "1080p": 640}
ROLE_METADATA = "h3_reference_role"
TAG_ROLES: dict[str, H3ReferenceRole] = {"CHAR": "character", "BG": "scene", "PROP": "prop"}


def tagged_role(name: str) -> H3ReferenceRole | None:
    prefix, _, rest = PureWindowsPath(name).name.partition("_")
    return TAG_ROLES.get(prefix.upper()) if rest else None


def tagged_name(name: str, tag: H3ReferenceTag) -> str:
    if tagged_role(name):
        name = name.partition("_")[2]
    return f"{tag}_{name}"


def reference_role(metadata: dict[str, str], filename: str = "") -> H3ReferenceRole:
    return tagged_role(metadata.get("name", filename)) or metadata.get(ROLE_METADATA, "auto")


def automatic_sizes(preset: VideoPreset, stage_short: int) -> dict[str, int]:
    preset_short = min(PRESETS[preset]) // 2
    general = min(2048, max(128, stage_short + 32))
    character = math.ceil(CHARACTER_EDGE[preset] * stage_short / (preset_short * 32)) * 32
    return {"general": general, "character": min(2048, max(general, character)),
            "background": general, "prop": general}


def reference_boxes(plan: ResolutionPlan, request) -> dict[str, int]:
    preset = request.resolution.preset
    sizes = automatic_sizes(preset, min(plan.stage1_width, plan.stage1_height))
    override = getattr(request, "h3_reference_size_overrides", {}).get(preset)
    if override:
        sizes.update(override.model_dump())
    return sizes


def reference_dimensions(width: int, height: int, role: H3ReferenceRole,
                         boxes: dict[str, int]) -> tuple[int, int]:
    group = {"character": "character", "scene": "background", "prop": "prop"}.get(role, "general")
    short_limit = boxes[group]
    long_limit = short_limit if group == "character" else 2 * short_limit
    scale = min(1.0, short_limit / min(width, height), long_limit / max(width, height))
    return max(1, round(width * scale)), max(1, round(height * scale))


def prepare_reference(source: Path, destination: Path, role: H3ReferenceRole,
                      boxes: dict[str, int]) -> tuple[Path, dict]:
    with Image.open(source) as image:
        width, height = image.size
        if image.getexif().get(274, 1) in (5, 6, 7, 8):
            width, height = height, width
        target = reference_dimensions(width, height, role, boxes)
        if target != (width, height):
            destination = destination.with_suffix(".png")
            oriented = ImageOps.exif_transpose(image)
            oriented.convert("RGB").resize(target, Image.Resampling.LANCZOS).save(destination)
        else:
            shutil.copy2(source, destination)
    return destination, {"role": role, "original": [width, height], "prepared": list(target)}

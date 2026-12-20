"""Resolution preview and generation use the same Resize Box candidate rules."""
import math
from pathlib import Path
from PIL import Image, ImageOps
from pydantic import BaseModel, Field
from genesis.contracts.requests import ResolutionRequest
from ltx_py_engine.generation.ltx_common.gguf_job import owner_aligned_dimensions

PRESETS = {"540p":(1024,576), "720p":(1280,704), "1080p":(1920,1088)}
PREFERRED = (512,720,768,1024,1088,1536,1920)


class H3ReferenceAutomaticSizes(BaseModel):
    general: int
    character: int
    background: int
    prop: int


class ResolutionPlan(BaseModel):
    upscale_factor: float = 2
    stage1_width: int
    stage1_height: int
    final_width: int
    final_height: int
    target_mp: float
    actual_stage1_mp: float
    ratio_basis: str
    selected_ratio: str
    is_custom: bool
    image_basis_fallback: bool = False
    source_width: int | None = None
    source_height: int | None = None
    h3_reference_auto: H3ReferenceAutomaticSizes | None = Field(default=None, exclude_if=lambda value: value is None)


class H3ContinuationResolution(ResolutionRequest):
    """Internal only. Plan with the dimensions of the original reference photo."""
    reference_size: tuple[int, int]


def selected_ratio_dimensions(ratio: str, target: float) -> tuple[int,int]:
    x,y = map(int, ratio.split(":"))
    area = target * 1_000_000
    bw,bh = math.sqrt(area*x/y), math.sqrt(area*y/x)
    def down(v): return max(32,math.floor(v/32)*32)
    def up(v): return math.ceil(max(v,32)/32)*32
    candidates = set()
    for w in {down(bw),up(bw)}:
        candidates.update((w,h) for h in {down(w*y/x),up(w*y/x)})
    for h in {down(bh),up(bh)}:
        candidates.update((w,h) for w in {down(h*x/y),up(h*x/y)})
    def score(dims):
        w,h = dims
        return (abs(w-bw)/bw+abs(h-bh)/bh,
                min(abs(w-v) for v in PREFERRED)+min(abs(h-v) for v in PREFERRED),
                abs(w*h-area)/area,abs(w/h-x/y)/(x/y),w,h)
    return min(candidates,key=score)


def source_size(path: str | None) -> tuple[int,int] | None:
    if not path:
        return None
    with Image.open(Path(path)) as image:
        return ImageOps.exif_transpose(image).size


def source_photo_dimensions(size: tuple[int,int], factor: float, alignment: int,
                            minimum: int) -> tuple[int,int]:
    """Prefer the source ratio among outputs within 5% of each source dimension."""
    nearest = tuple(max(32, round(value / factor / 32) * 32) for value in size)
    def output(value):
        return max(alignment, round(value * factor / alignment) * alignment)
    # Retain the existing range errors instead of silently resizing unsupported photos.
    if any(not minimum <= output(value) <= 8192 for value in nearest):
        return nearest
    def closest(source):
        limit = math.ceil((8192 + alignment / 2) / factor / 32)
        supported = (step * 32 for step in range(1, limit + 1)
                     if minimum <= output(step * 32) <= 8192)
        return min(supported, key=lambda value: (abs(output(value) - source), abs(value * factor - source), value))
    axes = []
    for source in size:
        first = max(1, math.ceil((source * .95 - alignment / 2) / factor / 32))
        last = math.floor((source * 1.05 + alignment / 2) / factor / 32)
        nearby = [step * 32 for step in range(first, last + 1)
                  if minimum <= output(step * 32) <= 8192
                  and abs(output(step * 32) / source - 1) <= .05 + 1e-12]
        if not nearby:
            return tuple(closest(source) for source in size)
        axes.append(nearby)
    def score(dims):
        width, height = map(output, dims)
        return (abs(math.log(width / size[0]) - math.log(height / size[1])),
                abs(width / size[0] - 1) + abs(height / size[1] - 1),
                abs(dims[0] * factor / size[0] - 1) + abs(dims[1] * factor / size[1] - 1),
                dims[0], dims[1])
    return min(((width, height) for width in axes[0] for height in axes[1]), key=score)


def resolve_resolution(request: ResolutionRequest, source_size: tuple[int,int] | None = None, *,
                       upscale_factor: float = 2, output_alignment: int = 32,
                       minimum_dimension: int = 256) -> ResolutionPlan:
    if not math.isfinite(upscale_factor) or not 1 <= upscale_factor <= 4:
        raise ValueError("영상 업스케일 배율은 1~4로 입력하세요.")
    if isinstance(request, H3ContinuationResolution):
        source_size = request.reference_size
    basis = "image" if request.ratio_basis == "image" and source_size else "video"
    fallback = request.ratio_basis == "image" and source_size is None
    preset = PRESETS[request.preset]
    x,y = map(int,request.ratio.split(":"))
    original = request.source_size_auto and basis == 'image' and request.target_mp is None
    if original:
        target = source_size[0]*source_size[1] / (upscale_factor**2 * 1_000_000)
        if not 0.01 <= target <= 10:
            raise ValueError('사진 원본 크기가 생성 범위를 벗어납니다. 해상도를 직접 선택하세요.')
    elif request.target_mp is not None:
        target = request.target_mp
    elif basis == "image":
        target = preset[0]*preset[1]/4_000_000
    elif request.ratio in {"16:9","9:16"}:
        target = preset[0]*preset[1]/4_000_000
    else:
        target = (min(preset)/2)**2 * max(x/y,y/x) / 1_000_000
    if original:
        low = source_photo_dimensions(source_size, upscale_factor, output_alignment, minimum_dimension)
    elif request.target_mp is None and basis == "video" and request.ratio in {"16:9","9:16"}:
        final = preset if x > y else preset[::-1]
        low = final[0]//2,final[1]//2
    elif basis == "image":
        low = owner_aligned_dimensions(*source_size,target)
        final = low[0]*2,low[1]*2
    else:
        low = selected_ratio_dimensions(request.ratio,target)
        final = low[0]*2,low[1]*2
    # Match the provider's pixel alignment, including Python ties-to-even.
    final = tuple(max(output_alignment, round(v * upscale_factor / output_alignment) * output_alignment) for v in low)
    if min(final) < minimum_dimension or max(final) > 8192:
        raise ValueError(f"이 수치의 출력 크기는 {minimum_dimension}~8192픽셀 범위를 벗어납니다. MP 값을 조절하세요.")
    return ResolutionPlan(upscale_factor=upscale_factor,stage1_width=low[0],stage1_height=low[1],final_width=final[0],final_height=final[1],
        target_mp=target,actual_stage1_mp=low[0]*low[1]/1_000_000,ratio_basis=basis,
        selected_ratio=request.ratio,is_custom=request.target_mp is not None or original,image_basis_fallback=fallback,
        source_width=source_size[0] if basis == 'image' else None,source_height=source_size[1] if basis == 'image' else None)

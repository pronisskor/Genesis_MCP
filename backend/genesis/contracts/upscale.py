from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class UpscaleRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    project_id: str
    operation: Literal['image', 'video', 'interpolate'] = 'image'
    source_id: str = Field(default='', pattern=r'^(?:(?:media|result):[a-f0-9]{32}|input:(?:0|[1-9][0-9]*))?$')
    sizing: Literal['scale', 'size'] = 'scale'
    scale: float = Field(default=2, ge=1.01, le=4)
    width: int = Field(default=1920, ge=16, le=16384)
    height: int = Field(default=1080, ge=16, le=16384)
    keep_aspect: bool = True
    quality: Literal['low', 'medium', 'high', 'ultra'] = 'high'
    target_fps: float = Field(default=30, ge=1, le=240, allow_inf_nan=False)


class MediaInfo(BaseModel):
    id: str
    name: str
    media_type: Literal['image', 'video']
    width: int
    height: int
    fps: float | None = None
    duration: float | None = None
    has_audio: bool = False
    frame_count: int | None = None


def target_size(request: UpscaleRequest, width: int, height: int) -> tuple[int, int]:
    if request.operation == 'interpolate':
        return width, height
    if request.sizing == 'scale':
        result = round(width * request.scale), round(height * request.scale)
    elif request.keep_aspect:
        factor = min(request.width / width, request.height / height)
        result = round(width * factor), round(height * factor)
    else:
        result = request.width, request.height
    if request.operation == 'video':
        result = tuple(max(2, round(n / 2) * 2) for n in result)
    if min(result) < 16 or max(result) > 16384:
        raise ValueError('최종 가로·세로 크기는 16~16384 픽셀 범위로 설정하세요.')
    if result[0] < width or result[1] < height or result == (width, height):
        raise ValueError('업스케일은 원본보다 큰 해상도로 설정하세요.')
    if max(result[0] / width, result[1] / height) > 4:
        raise ValueError('한 번에 원본의 4배까지 확대할 수 있습니다.')
    return result

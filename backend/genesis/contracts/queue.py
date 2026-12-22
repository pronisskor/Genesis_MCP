import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator, field_validator
from genesis.contracts.requests import ImageRequest, VideoRequest
from genesis.contracts.jobs import JobSnapshot
from genesis.contracts.upscale import UpscaleRequest
from genesis.contracts.cut_edit import CutRequest

PICTURE_TAG = re.compile(r'<Picture\s+([0-9]{1,9})\s*>', re.IGNORECASE)


class QueueEntryInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['image', 'video', 'upscale', 'cut']
    title: str = Field(default='', max_length=120)
    request: ImageRequest | VideoRequest | UpscaleRequest | CutRequest
    output_directory: str | None = None
    continue_from_item_id: str | None = Field(
        default=None, pattern=r'^[a-zA-Z0-9_-]{1,100}$', exclude_if=lambda value: value is None)

    @field_validator('output_directory')
    @classmethod
    def output_folder(cls,value):
        from genesis.storage.preferences import output_directory
        return output_directory(value)

    @model_validator(mode='before')
    @classmethod
    def parse_request(cls, data):
        if isinstance(data, dict) and data.get('kind') in {'image', 'video', 'upscale', 'cut'}:
            data = dict(data)
            typ = {'image': ImageRequest, 'video': VideoRequest, 'upscale': UpscaleRequest, 'cut': CutRequest}[data['kind']]
            data['request'] = typ.model_validate(data.get('request'))
        return data

    @model_validator(mode='after')
    def validate_continuation(self):
        if self.continue_from_item_id is None:
            return self
        request = self.request
        if self.kind != 'video' or request.model_id != 'minimax-h3':
            raise ValueError('연속 씬은 MiniMax H3 영상으로 등록하세요.')
        if request.start_image_path or request.end_image_path or request.negative_prompt or request.duration_seconds < 5:
            raise ValueError('연속 씬은 5초 이상과 긍정 프롬프트를 사용합니다. 시작 사진은 자동으로 연결합니다.')
        count = len(request.reference_image_paths)
        if count > 8:
            raise ValueError('연속 씬에는 레퍼런스 사진을 최대 8장까지 등록할 수 있습니다.')
        if any(not 1 <= int(number) <= count for number in PICTURE_TAG.findall(request.prompt)):
            raise ValueError('프롬프트의 사진 번호는 이 씬에 첨부한 사진의 순서와 일치해야 합니다.')
        return self


class QueueStart(BaseModel):
    model_config = ConfigDict(extra='forbid')
    current: QueueEntryInput | None = None


class QueueItem(QueueEntryInput):
    id: str
    state: Literal['pending', 'running', 'completed', 'failed', 'cancelled', 'interrupted'] = 'pending'
    job_id: str | None = None
    output_ids: list[str] = Field(default_factory=list)
    analysis_id: str | None = None
    edit_id: str | None = None
    edit_version: int | None = None
    error: str | None = None


class QueueRecord(BaseModel):
    project_id: str
    queue_run_id: str | None = None
    state: Literal['idle', 'running', 'stopping', 'paused', 'failed', 'completed'] = 'idle'
    items: list[QueueItem] = Field(default_factory=list)
    updated_at: str = ''
    error: str | None = None
    current_job: JobSnapshot | None = None


class QueueOrder(BaseModel):
    ids: list[str]

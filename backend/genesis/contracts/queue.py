from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator, field_validator
from genesis.contracts.requests import ImageRequest, VideoRequest
from genesis.contracts.jobs import JobSnapshot
from genesis.contracts.upscale import UpscaleRequest
from genesis.contracts.cut_edit import CutRequest


class QueueEntryInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['image', 'video', 'upscale', 'cut']
    title: str = Field(default='', max_length=120)
    request: ImageRequest | VideoRequest | UpscaleRequest | CutRequest
    output_directory: str | None = None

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

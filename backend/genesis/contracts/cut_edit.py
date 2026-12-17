"""Cut editing is independent of generation duration and prompt contracts."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class CutRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    project_id: str
    source_id: str
    operation: Literal['analyze', 'render', 'auto'] = 'analyze'
    preset: Literal['shorts', 'longform'] = 'shorts'
    script_id: str | None = None
    analysis_id: str | None = None
    edit_id: str | None = None
    edit_version: int | None = Field(default=None, ge=1)
    aspect: Literal['original', '9:16', '16:9', '1:1'] | None = None
    resolution: Literal['original', '540p', '720p', '1080p'] = 'original'

    @model_validator(mode='after')
    def render_version(self):
        if self.operation == 'render' and not all((self.analysis_id, self.edit_id, self.edit_version)):
            raise ValueError('출력할 분석·편집 번호와 버전이 필요합니다.')
        return self


class CutSourceImport(BaseModel):
    model_config = ConfigDict(extra='forbid')
    path: str | None = None
    result_id: str | None = None


class CutScriptImport(BaseModel):
    model_config = ConfigDict(extra='forbid')
    path: str | None = None
    text: str | None = None
    material_id: str | None = None
    document_id: str | None = None
    name: str = '대본.txt'


class CutRemoval(BaseModel):
    model_config = ConfigDict(extra='forbid')
    start: float = Field(allow_inf_nan=False)
    end: float = Field(allow_inf_nan=False)
    reason: str = 'manual'
    evidence: str = ''
    enabled: bool = True
    uncertain: bool = False
    locked: bool = False


class CutEditUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    version: int = Field(ge=1)
    removals: list[CutRemoval]

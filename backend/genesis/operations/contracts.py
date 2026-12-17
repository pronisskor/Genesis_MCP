from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field


class OperationCall(BaseModel):
    model_config = ConfigDict(extra='forbid')
    operation_id: str = Field(min_length=1, max_length=240)
    arguments: dict[str, Any] = Field(default_factory=dict)
    invocation_id: str | None = Field(default=None, pattern=r'^[a-zA-Z0-9_.:-]{1,200}$', strict=True)


class ExecutionContext(BaseModel):
    model_config = ConfigDict(extra='forbid', arbitrary_types_allowed=True)
    request_id: str = Field(min_length=1, max_length=240)
    authorization: dict = Field(default_factory=dict)
    workflow_id: str | None = None
    step_id: str | None = None
    attempt: int = Field(default=1, ge=1)
    effect_key: str = Field(min_length=1, max_length=500)
    sequence_owner: str | None = None
    cancelled: Any = None
    ui_context: dict = Field(default_factory=dict)


class UISelection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    result_id: str | None = None
    reference_folder_id: str | None = None
    reference_ids: list[str] = Field(default_factory=list)
    upscale_source_id: str | None = None
    cut_source_id: str | None = None
    cut_analysis_id: str | None = None
    cut_edit_id: str | None = None
    cut_edit_version: int | None = Field(default=None, ge=1)


class UIContext(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=0)
    project_id: str | None = None
    tab: Literal['home', 'image', 'video', 'upscale', 'cut'] = 'home'
    selection: UISelection = Field(default_factory=UISelection)


def public_value(value):
    """Project results may contain user paths; credentials and transport never do."""
    hidden = {'token', 'session_token', 'api_key', 'password', 'credential', 'credentials',
              'authorization', 'key', 'executable', 'detected_executable'}
    if isinstance(value, BaseModel):
        value = value.model_dump(mode='json')
    if isinstance(value, dict):
        return {str(k): public_value(v) for k, v in value.items()
                if str(k).lower().replace('-', '_') not in hidden}
    if isinstance(value, (list, tuple)):
        return [public_value(v) for v in value]
    return value

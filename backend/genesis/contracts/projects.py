from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class ResultRecord(BaseModel):
    id: str
    job_id: str
    path: str
    media_type: str
    size_bytes: int
    sha256: str
    created_at: str
    metadata: dict = Field(default_factory=dict)


class ReferenceFolder(BaseModel):
    id: str
    name: str
    sort: Literal['recent', 'name_numeric'] = 'recent'


class ProjectRecord(BaseModel):
    id: str
    name: str
    created_at: str
    updated_at: str
    requests: dict = Field(default_factory=dict)
    inputs: list[str] = Field(default_factory=list)
    input_metadata: dict[str, dict[str, str]] = Field(default_factory=dict)
    # Library removal does not change stable input:N links or delete owned media.
    hidden_reference_ids: list[str] = Field(default_factory=list)
    reference_folders: list[ReferenceFolder] = Field(default_factory=list)
    reference_folder_assignments: dict[str,str] = Field(default_factory=dict)
    results: list[ResultRecord] = Field(default_factory=list)


class AppSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model_root: str | None = None
    image_support_root: str | None = None

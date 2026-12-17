from typing import Literal
from pydantic import BaseModel, Field


class JobSnapshot(BaseModel):
    id: str
    kind: Literal["video", "image", "upscale", "cut"]
    project_id: str
    state: Literal["queued", "running", "completed", "failed", "cancelling", "cancelled"] = "queued"
    phase: str = "queued"
    progress: float = 0
    requested_at: str | None = None
    elapsed_seconds: float | None = None
    saved_at: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    output_ids: list[str] = Field(default_factory=list)
    analysis_id: str | None = None
    edit_id: str | None = None
    edit_version: int | None = None
    error: str | None = None

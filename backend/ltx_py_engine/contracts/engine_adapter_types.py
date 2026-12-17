from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from typing import Any,Callable,Protocol


class EngineCancelled(RuntimeError):
    """Raised when an active engine run is cooperatively cancelled."""


class EngineExecutionError(RuntimeError):
    """Raised when an engine can attribute a runtime failure to a product error code."""

    def __init__(self, code: str, *, stage: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.stage = stage

@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    errors: tuple[str,...]=()

@dataclass
class PreparedJob:
    job_id: str
    kind: str
    workspace: Path
    output_path: Path
    resolved_profile: str

@dataclass(frozen=True)
class RunHandle:
    backend_job_id: str
    process_id: int|None=None

@dataclass(frozen=True)
class OutputArtifact:
    artifact_token: str
    path: Path
    media_type: str
    size_bytes: int
    sha256: str

@dataclass(frozen=True)
class CleanupReport:
    freed_memory: bool
    removed_temp: bool
    warnings: tuple[str,...]=()

class EngineAdapter(Protocol):
    def probe(self)->dict[str,Any]: ...
    def validate(self,request:dict[str,Any])->ValidationResult: ...
    def prepare(self,request:dict[str,Any],workspace:Path)->PreparedJob: ...
    def run(self,prepared:PreparedJob,emit:Callable[[dict[str,Any]],None],cancel_token:dict[str,Any])->RunHandle: ...
    def cancel(self,job_id:str)->dict[str,Any]: ...
    def collect(self,prepared:PreparedJob,handle:RunHandle|None)->list[OutputArtifact]: ...
    def cleanup(self,prepared:PreparedJob,outcome:dict[str,Any])->CleanupReport: ...

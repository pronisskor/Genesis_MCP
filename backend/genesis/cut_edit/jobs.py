from dataclasses import dataclass


@dataclass(frozen=True)
class AnalysisCompletion:
    project_id: str
    analysis_id: str
    edit_id: str
    edit_version: int

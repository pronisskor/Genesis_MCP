from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class LtxExecutionMetadata:
    model_id: str
    text_path: str
    quality_profile: str
    memory_profile: str

    def __post_init__(self) -> None:
        for name, value in (
            ("model_id", self.model_id),
            ("text_path", self.text_path),
            ("quality_profile", self.quality_profile),
            ("memory_profile", self.memory_profile),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")

    def as_request_metadata(self) -> dict[str, str]:
        return {
            "ltx_model_id": self.model_id,
            "ltx_text_path": self.text_path,
            "ltx_quality_profile": self.quality_profile,
            "ltx_memory_profile": self.memory_profile,
        }


__all__ = ["LtxExecutionMetadata"]

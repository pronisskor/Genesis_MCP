from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .model_provenance import OfficialModelRecord, OfficialModelRecordStore


UNOFFICIAL_MODEL_WARNING = "시스템 공식 다운로드 파일이 아니므로 모델 호환성에 따라 실행 오류가 발생할 수 있습니다."
_INCOMPLETE_SUFFIXES = (
    ".part",
    ".partial",
    ".tmp",
    ".temp",
    ".download",
    ".downloading",
    ".crdownload",
    ".incomplete",
)


@dataclass(frozen=True)
class ModelTrustPolicy:
    allow_unofficial: bool = True


@dataclass(frozen=True)
class ModelCandidate:
    path: Path
    relative_path: str
    size_bytes: int
    trust: str
    allowed: bool
    warning_code: str | None = None
    warning_message: str | None = None
    block_reason: str | None = None
    official_record: OfficialModelRecord | None = None


def _is_incomplete(path: Path) -> bool:
    lowered = path.name.lower()
    return any(lowered.endswith(suffix) for suffix in _INCOMPLETE_SUFFIXES)


def _safe_readable_file(root: Path, path: Path) -> tuple[Path, int] | None:
    if _is_incomplete(path):
        return None
    try:
        resolved = path.resolve(strict=True)
        resolved.relative_to(root)
        if not resolved.is_file():
            return None
        size = int(resolved.stat().st_size)
        if size <= 0:
            return None
        with resolved.open("rb") as stream:
            if not stream.read(1):
                return None
    except (OSError, ValueError):
        return None
    return resolved, size


def discover_model_candidates(
    model_root: str | Path,
    *,
    policy: ModelTrustPolicy | None = None,
    record_store: OfficialModelRecordStore | None = None,
) -> list[ModelCandidate]:
    root = Path(model_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    active_policy = policy or ModelTrustPolicy()
    records = record_store or OfficialModelRecordStore(root)
    found: list[ModelCandidate] = []
    for path in root.rglob("*"):
        try:
            relative = path.relative_to(root)
        except ValueError:
            continue
        if relative.parts and relative.parts[0] == ".cas":
            continue
        safe = _safe_readable_file(root, path)
        if safe is None:
            continue
        resolved, size = safe
        relative_path = resolved.relative_to(root).as_posix()
        record = records.get(relative_path)
        official = bool(record and records.matches_current_file(record, resolved))
        if official:
            found.append(
                ModelCandidate(
                    path=resolved,
                    relative_path=relative_path,
                    size_bytes=size,
                    trust="official",
                    allowed=True,
                    official_record=record,
                )
            )
            continue
        allowed = bool(active_policy.allow_unofficial)
        found.append(
            ModelCandidate(
                path=resolved,
                relative_path=relative_path,
                size_bytes=size,
                trust="unofficial",
                allowed=allowed,
                warning_code="UNOFFICIAL_MODEL",
                warning_message=UNOFFICIAL_MODEL_WARNING,
                block_reason=None if allowed else "UNOFFICIAL_MODEL_BLOCKED",
            )
        )
    return sorted(found, key=lambda item: item.relative_path.casefold())


__all__ = [
    "ModelCandidate",
    "ModelTrustPolicy",
    "OfficialModelRecord",
    "OfficialModelRecordStore",
    "UNOFFICIAL_MODEL_WARNING",
    "discover_model_candidates",
]

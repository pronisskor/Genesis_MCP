from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class OfficialModelRecord:
    component_id: str
    system_downloaded: bool
    source: str
    relative_path: str
    completion_size: int
    completed_at: str
    version: str | None
    revision: str | None
    sha256: str | None
    mtime_ns: int
    ctime_ns: int

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "OfficialModelRecord":
        return cls(
            component_id=str(value.get("component_id", "")),
            system_downloaded=bool(value.get("system_downloaded", False)),
            source=str(value.get("source", "")),
            relative_path=str(value.get("relative_path", "")),
            completion_size=int(value.get("completion_size", 0) or 0),
            completed_at=str(value.get("completed_at", "")),
            version=str(value["version"]) if value.get("version") is not None else None,
            revision=str(value["revision"]) if value.get("revision") is not None else None,
            sha256=str(value["sha256"]) if value.get("sha256") else None,
            mtime_ns=int(value.get("mtime_ns", 0) or 0),
            ctime_ns=int(value.get("ctime_ns", 0) or 0),
        )


class OfficialModelRecordStore:
    def __init__(self, model_root: str | Path) -> None:
        self.model_root = Path(model_root).resolve()
        self.record_dir = self.model_root / ".cas"
        self.record_path = self.record_dir / "model-origin-records.json"

    def _load(self) -> dict[str, OfficialModelRecord]:
        if not self.record_path.is_file():
            return {}
        try:
            raw = json.loads(self.record_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return {}
        records = raw.get("records", {}) if isinstance(raw, dict) else {}
        if not isinstance(records, dict):
            return {}
        loaded: dict[str, OfficialModelRecord] = {}
        for key, value in records.items():
            if not isinstance(key, str) or not isinstance(value, dict):
                continue
            try:
                record = OfficialModelRecord.from_dict(value)
            except (TypeError, ValueError):
                continue
            if record.relative_path == key:
                loaded[key] = record
        return loaded

    def _write(self, records: dict[str, OfficialModelRecord]) -> None:
        self.record_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": 1,
            "records": {key: asdict(value) for key, value in sorted(records.items())},
        }
        temporary = self.record_path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.record_path)

    def relative_path(self, path: str | Path) -> str:
        resolved = Path(path).resolve(strict=True)
        return resolved.relative_to(self.model_root).as_posix()

    def get(self, relative_path: str) -> OfficialModelRecord | None:
        return self._load().get(str(relative_path).replace("\\", "/"))

    def record_download_completion(self, component: dict[str, Any], target: str | Path) -> OfficialModelRecord | None:
        if str(component.get("component_type", "")) != "model":
            return None
        source = str(component.get("official_source", "")).strip()
        if not source:
            return None
        resolved = Path(target).resolve(strict=True)
        relative = resolved.relative_to(self.model_root).as_posix()
        stat = resolved.stat()
        if stat.st_size <= 0:
            return None
        version_value = component.get("version", component.get("revision_or_version"))
        revision_value = component.get("revision", component.get("commit"))
        record = OfficialModelRecord(
            component_id=str(component.get("component_id", "")),
            system_downloaded=True,
            source=source,
            relative_path=relative,
            completion_size=int(stat.st_size),
            completed_at=datetime.now(timezone.utc).isoformat(),
            version=str(version_value) if version_value is not None else None,
            revision=str(revision_value) if revision_value is not None else None,
            sha256=str(component.get("sha256")) if component.get("sha256") else None,
            mtime_ns=int(stat.st_mtime_ns),
            ctime_ns=int(stat.st_ctime_ns),
        )
        records = self._load()
        records[relative] = record
        self._write(records)
        return record

    @staticmethod
    def matches_current_file(record: OfficialModelRecord, path: str | Path) -> bool:
        try:
            stat = Path(path).stat()
        except OSError:
            return False
        return bool(
            record.system_downloaded
            and stat.st_size > 0
            and int(stat.st_size) == record.completion_size
            and int(stat.st_mtime_ns) == record.mtime_ns
            and int(stat.st_ctime_ns) == record.ctime_ns
        )

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import hashlib
from pathlib import Path


@dataclass(frozen=True, slots=True)
class ProcessIdentity:
    pid: int
    creation_time: datetime
    executable_sha256: str
    command_fingerprint: str
    slot: str
    runtime_id: str


class ForeignOrReusedPid(RuntimeError):
    def __init__(self) -> None:
        super().__init__("FOREIGN_OR_REUSED_PID")
        self.code = "FOREIGN_OR_REUSED_PID"


def executable_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def assert_owned_process(expected: ProcessIdentity, observed: ProcessIdentity) -> None:
    fields = ("pid", "creation_time", "executable_sha256", "command_fingerprint", "slot", "runtime_id")
    if any(getattr(expected, field) != getattr(observed, field) for field in fields):
        raise ForeignOrReusedPid()

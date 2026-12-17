from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RuntimePaths:
    root: Path

    @property
    def temp(self) -> Path:
        return self.root / "temp"

    @property
    def python(self) -> Path:
        return self.root / "runtime" / "python.exe"

    @property
    def projects(self) -> Path:
        return self.root / "projects"

    @property
    def settings(self) -> Path:
        return self.root / "settings.json"

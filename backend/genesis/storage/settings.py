from pathlib import Path
from genesis.contracts.projects import AppSettings
from genesis.storage.projects import atomic_json


class SettingsStore:
    def __init__(self, root: Path, *, managed_model_root: Path | None = None):
        self.path = Path(root) / "settings.json"
        self.managed_model_root = Path(managed_model_root).resolve() if managed_model_root is not None else None

    def get(self) -> AppSettings:
        if self.managed_model_root is not None:
            return AppSettings(model_root=str(self.managed_model_root))
        return AppSettings.model_validate_json(self.path.read_text(encoding="utf-8")) if self.path.is_file() else AppSettings()

    def put(self, values: dict) -> AppSettings:
        if self.managed_model_root is not None:
            raise ValueError("모델 연결은 앱이 자동으로 관리합니다.")
        settings = AppSettings.model_validate(values)
        atomic_json(self.path, settings.model_dump(mode="json"))
        return settings

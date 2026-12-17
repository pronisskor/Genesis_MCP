"""App output preferences are separate from app-managed model settings."""
from pathlib import Path
import threading
from pydantic import BaseModel, ConfigDict, field_validator
from genesis.storage.projects import atomic_json


def output_directory(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError('저장 폴더 경로를 확인하세요.')
    value = value.strip()
    if len(value) > 4096 or not value or any(c in value for c in ('\0','\n','\r')):
        raise ValueError('저장 폴더의 절대 경로를 지정하세요.')
    if value[0:1] in {'"',"'",'“','‘','`'} and value[-1:] in {'"',"'",'”','’','`'}:
        value=value[1:-1].strip()
    path=Path(value)
    if not path.is_absolute() or (path.exists() and not path.is_dir()):
        raise ValueError('저장 폴더의 절대 경로를 지정하세요.')
    return str(path.resolve())


class OutputPreferences(BaseModel):
    model_config=ConfigDict(extra='forbid')
    directory: str | None = None

    @field_validator('directory')
    @classmethod
    def directory_path(cls,value):
        return output_directory(value)


class OutputPreferencesStore:
    def __init__(self,root:Path):
        self.path=Path(root)/'output-preferences.json'
        self.lock=threading.RLock()

    def get(self):
        with self.lock:
            return OutputPreferences.model_validate_json(self.path.read_text(encoding='utf-8')) if self.path.is_file() else OutputPreferences()

    def put(self,value):
        preferences=value if isinstance(value,OutputPreferences) else OutputPreferences.model_validate(value)
        with self.lock:
            atomic_json(self.path,preferences.model_dump(mode='json'))
        return preferences

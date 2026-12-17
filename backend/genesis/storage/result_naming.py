"""Names for new results; IDs and legacy paths remain independent identities."""
from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import re

from genesis.storage.projects import atomic_json


MEDIA_EXTENSIONS = {'image/png': '.png', 'video/mp4': '.mp4'}
TASK_KINDS = {'image': '이미지업스케일', 'video': '영상업스케일', 'interpolate': '영상보간', 'continue':'영상이어만들기'}
FILE_TAGS = {'이미지생성':'Img', '영상생성':'Vid', '이미지업스케일':'ImgUp',
             '영상이어만들기':'Ext', '영상보간':'Interp', '영상업스케일':'VidUp'}
_RESERVED = re.compile(r'^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])$', re.IGNORECASE)


def local_now() -> datetime:
    return datetime.now().astimezone()


def utf16_length(value: str) -> int:
    return len(value.encode('utf-16-le')) // 2


def _truncate(value: str, units: int) -> str:
    used, chars = 0, []
    for char in value:
        size = utf16_length(char)
        if used + size > units:
            break
        chars.append(char)
        used += size
    return ''.join(chars)


def safe_project_name(value: str) -> str:
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f\ud800-\udfff]', '_', value).strip(' .')
    value = value or '프로젝트'
    if _RESERVED.fullmatch(value.split('.', 1)[0].rstrip(' ')):
        value = '_' + value
    return _truncate(value, 80).rstrip(' .') or '프로젝트'


def result_task_kind(artifact) -> str | None:
    metadata = artifact.metadata
    if metadata.get('kind') == 'cut':
        return None
    operation = metadata.get('operation')
    if operation is not None:
        if operation not in TASK_KINDS:
            raise ValueError('결과 작업 종류를 확인할 수 없습니다.')
        expected = 'image/png' if operation == 'image' else 'video/mp4'
        if artifact.media_type != expected:
            raise ValueError('결과 작업 종류와 파일 형식이 일치하지 않습니다.')
        return TASK_KINDS[operation]
    return {'image/png': '이미지생성', 'video/mp4': '영상생성'}[artifact.media_type]


def validate_result_path(path: Path):
    # Keep the result usable by Windows shell without changing system settings.
    if utf16_length(path.name) > 255 or utf16_length(str(path.absolute())) > 259:
        raise ValueError('결과 저장 경로가 너무 깁니다. 더 짧은 저장 폴더를 선택하세요.')


def build_result_basename(project_name, task_kind, sequence, stamp, extension, folders=()) -> str:
    if task_kind not in FILE_TAGS:
        raise ValueError('결과 작업 종류를 확인할 수 없습니다.')
    if type(sequence) is not int or sequence < 1 or stamp.utcoffset() is None:
        raise ValueError('결과 순번 또는 로컬 시간을 확인하세요.')
    if extension not in MEDIA_EXTENSIONS.values():
        raise ValueError('지원하지 않는 결과 파일 형식입니다.')
    name = f'Genesis_{FILE_TAGS[task_kind]}_{sequence:03d}{extension}'
    for folder in folders:
        validate_result_path(Path(folder) / name)
    return name


def result_basename(record) -> str:
    basename = Path(record.path).name
    stored = record.metadata.get('result_name')
    # Never let damaged metadata introduce a path or change an existing result.
    return stored if isinstance(stored, str) and stored == basename else basename


@contextmanager
def sequence_lock(folder: Path):
    """Use a stable inode/file and byte offset while the JSON is replaced."""
    with (folder / 'result-naming.lock').open('a+b') as handle:
        handle.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == 'nt':
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def reserve_sequence(folder: Path) -> int:
    """Persist the reservation before publication, including failed attempts."""
    folder = Path(folder)
    with sequence_lock(folder):
        manifest = folder / 'result-naming.json'
        if manifest.exists():
            state = json.loads(manifest.read_text(encoding='utf-8'))
            if not isinstance(state, dict) or state.get('schema_version') != 1 or type(state.get('high_water')) is not int or state['high_water'] < 0:
                raise ValueError('결과 순번 기록이 올바르지 않아 저장하지 않았습니다.')
            sequence = state['high_water'] + 1
        else:
            sequence = 1
        atomic_json(manifest, {'schema_version': 1, 'high_water': sequence})
        return sequence

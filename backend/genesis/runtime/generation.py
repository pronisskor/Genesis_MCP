"""Lightweight, pinned generation interpreter contract; never imports GPU code."""
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import sys
import sysconfig

RUNTIME_ID = 'cp313-torch210-cu130-v1'
CONTEXT_ENV = 'GENESIS_GENERATION_RUNTIME_CONTEXT'
IDENTITY_FILES = ('python.exe', 'python313.dll', 'python313.zip', 'python313._pth')


@dataclass(frozen=True)
class ProviderContext:
    mode: str
    python_executable: str
    runtime_root: str | None
    identity_path: str | None
    identity_sha256: str | None

    def to_dict(self):
        return asdict(self)


def legacy_context():
    return ProviderContext('legacy', sys.executable, None, None, None)


def _hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _digest(value):
    if not isinstance(value, str) or not re.fullmatch('[a-fA-F0-9]{64}', value):
        raise ValueError('Invalid generation runtime SHA256')
    return value.lower()


def _unlinked(path):
    for part in (path, *path.parents):
        metadata = part.lstat()
        if stat.S_ISLNK(metadata.st_mode) or getattr(metadata, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('Linked generation runtime path')
    return path


def _file(root, relative):
    if (not isinstance(relative, str) or not relative or '\\' in relative or ':' in relative
            or PureWindowsPath(relative).is_absolute() or Path(relative).is_absolute()
            or any(part in ('', '.', '..') for part in relative.split('/'))):
        raise ValueError('Invalid generation runtime relative path')
    target = root / relative
    _unlinked(target)
    if not target.is_file() or not target.resolve().is_relative_to(root):
        raise ValueError('Invalid generation runtime file')
    return target


def _same_path(first, second):
    return os.path.normcase(str(Path(first).resolve())) == os.path.normcase(str(Path(second).resolve()))


def validate_runtime_context(context, *, actual_executable=None):
    """Recheck the desktop's declaration and interpreter before app construction.

    actual_executable is an explicit CPU-fixture seam; production uses sys.executable.
    Full inventory contents belong to the install-time verifier, not app startup.
    """
    try:
        if context is None:
            return legacy_context()
        if isinstance(context, dict):
            if set(context) != set(ProviderContext.__dataclass_fields__):
                raise ValueError('Invalid generation runtime context fields')
            context = ProviderContext(**context)
        if not isinstance(context, ProviderContext) or not isinstance(context.python_executable, str) or not context.python_executable:
            raise ValueError('Invalid generation runtime context')
        if context.mode == 'legacy':
            if any(value is not None for value in (context.runtime_root, context.identity_path, context.identity_sha256)):
                raise ValueError('Invalid legacy generation runtime context')
            return context
        if context.mode != 'common' or not isinstance(context.runtime_root, str) or not Path(context.runtime_root).is_absolute():
            raise ValueError('Invalid common generation runtime root')
        root = Path(context.runtime_root)
        _unlinked(root)
        if not root.is_dir():
            raise ValueError('Invalid generation runtime root directory')
        root = root.resolve()
        identity = _file(root, 'generation-runtime.json')
        if (not isinstance(context.identity_path, str) or not Path(context.identity_path).is_absolute()
                or not _same_path(identity, _unlinked(Path(context.identity_path)))):
            raise ValueError('Invalid generation runtime identity path')
        if _hash(identity) != _digest(context.identity_sha256):
            raise ValueError('Generation runtime manifest SHA256 mismatch')
        manifest = json.loads(identity.read_text(encoding='utf-8-sig'))
        if not isinstance(manifest, dict) or type(manifest.get('schema_version')) is not int or any(manifest.get(key) != value for key, value in {
                'schema_version': 1, 'runtime_id': RUNTIME_ID, 'python_version': '3.13.18',
                'python_abi': 'cp313', 'platform': 'win_amd64', 'python_executable': 'python.exe'}.items()):
            raise ValueError('Generation runtime ID/version/ABI mismatch')
        identities = manifest.get('identity_files')
        if not isinstance(identities, dict) or not all(name in identities for name in IDENTITY_FILES):
            raise ValueError('Generation runtime critical identity files missing')
        for name, digest in identities.items():
            if _hash(_file(root, name)) != _digest(digest):
                raise ValueError('Generation runtime identity SHA256 mismatch: ' + name)
        inventory = manifest.get('inventory')
        if not isinstance(inventory, dict) or inventory.get('path') != 'FILES.sha256':
            raise ValueError('Invalid generation runtime inventory')
        if _hash(_file(root, inventory['path'])) != _digest(inventory.get('sha256')):
            raise ValueError('Generation runtime inventory SHA256 mismatch')
        selected = _file(root, manifest['python_executable'])
        if not Path(context.python_executable).is_absolute() or not _same_path(selected, _unlinked(Path(context.python_executable))):
            raise ValueError('Generation runtime selected interpreter mismatch')
        if not _same_path(selected, actual_executable if actual_executable is not None else sys.executable):
            raise ValueError('Generation runtime actual interpreter mismatch')
        if actual_executable is None and (sys.version_info[:3] != (3, 13, 18) or sys.implementation.name != 'cpython'
                or sys.implementation.cache_tag != 'cpython-313' or 't' in getattr(sys, 'abiflags', '')
                or sysconfig.get_config_var('Py_GIL_DISABLED') in (1, '1')
                or sys.platform != 'win32' or sys.maxsize <= 2**32):
            raise ValueError('Generation runtime actual interpreter ABI mismatch')
        return context
    except (OSError, TypeError, KeyError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError('Invalid generation runtime: ' + str(error)) from error


def context_from_environment():
    raw = os.environ.get(CONTEXT_ENV)
    if raw is None:
        return legacy_context()
    try:
        value = json.loads(raw)
    except (TypeError, ValueError) as error:
        raise ValueError('Invalid generation runtime context JSON') from error
    if not isinstance(value, dict):
        raise ValueError('Invalid generation runtime context JSON')
    return validate_runtime_context(value)

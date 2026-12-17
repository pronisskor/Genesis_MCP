"""Pinned engine packages for one shared Python; also bundled as genesis_newpy_runtime."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat


def _owned(root, relative):
    path = PurePosixPath(relative)
    if path.is_absolute() or any(part in {'', '.', '..'} for part in relative.split('/')) or '\\' in relative or ':' in relative:
        raise ValueError('Invalid engine dependency path')
    target = root.joinpath(*path.parts)
    for part in (target, *target.parents):
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ValueError('Linked engine dependency path')
        if part == root:
            break
    return target


def engine_packages(runtime_root, engine, *, verify_files=True):
    root = Path(runtime_root).resolve(strict=True)
    manifest = json.loads((root / 'generation-runtime.json').read_text(encoding='utf-8'))
    entry = manifest.get('engine_dependencies', {}).get(engine)
    if entry is None:
        return None
    if entry.get('path') != 'engine-dependencies/' + engine or not re.fullmatch('[a-f0-9]{64}', entry.get('inventory_sha256', '')):
        raise ValueError('Invalid engine dependency descriptor')
    # Optional feature libraries are published as one complete directory.
    # A fresh control-only installation legitimately has none of these yet.
    if not (root / entry['path']).exists():
        return None
    folder = _owned(root, entry['path'])
    inventory = _owned(folder, 'FILES.sha256')
    raw = inventory.read_bytes()
    if hashlib.sha256(raw).hexdigest() != entry['inventory_sha256']:
        raise ValueError('Engine dependency inventory changed')
    if verify_files:
        names = set()
        for line in raw.decode('utf-8').splitlines():
            digest, name = line.split('  ', 1)
            if name in names or not re.fullmatch('[a-f0-9]{64}', digest):
                raise ValueError('Invalid engine dependency inventory')
            names.add(name)
            file = _owned(folder, name)
            with file.open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
                    raise ValueError('Engine dependency changed: ' + name)
    return folder

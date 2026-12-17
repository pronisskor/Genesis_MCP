"""Install bundled, pinned H3 support without altering Python or models."""
import argparse
from functools import lru_cache
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tempfile
import zipfile

CONFIG = 'backend/genesis/runtime/resources/minigene-support.json'
ARCHIVE = 'backend/genesis/runtime/resources/minigene-h3-support.zip'
MAX_ARCHIVE = 512 * 1024 * 1024
MAX_EXPANDED = 800 * 1024 * 1024
MAX_FILES = 12000


def digest(file):
    with Path(file).open('rb') as stream: return hashlib.file_digest(stream, 'sha256').hexdigest()


def no_links(file):
    file = Path(file).absolute()
    for part in (file, *file.parents):
        try: info = part.lstat()
        except FileNotFoundError: continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ValueError('Linked support path')
    return file


def descriptor(resources):
    file = no_links(Path(resources) / CONFIG)
    if file.stat().st_size > 4096: raise ValueError('Support descriptor too large')
    value = json.loads(file.read_text(encoding='utf-8'))
    if (value.get('schema_version') != 2 or value.get('repository') != 'pronisskor/Genesis_newPY'
            or value.get('python_abi') != 'cp313' or value.get('archive') != ARCHIVE
            or type(value.get('bytes')) is not int or not 0 < value['bytes'] <= MAX_ARCHIVE
            or any(not isinstance(value.get(key), str) or re.fullmatch(r'[0-9a-f]{64}', value[key]) is None
                   for key in ('sha256', 'inventory_sha256'))):
        raise ValueError('Invalid MiniGene support descriptor')
    return value


def relative(name):
    path = PurePosixPath(name)
    if (not isinstance(name, str) or len(name) > 220 or path.is_absolute() or path.as_posix() != name
            or re.search(r'[\\:\x00-\x1f\x7f<>"|?*]', name)
            or any(part in {'', '.', '..', '.git', '__pycache__'} or part.endswith((' ', '.'))
                   or re.fullmatch(r'(?i)(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\..*)?', part)
                   for part in name.split('/'))
            or not (path.parts[:2] == ('engines', 'h3') or path.parts[:2] == ('notices', 'internal-engines'))
            or path.suffix.lower() in {'.safetensors', '.gguf', '.onnx', '.pt', '.pth', '.pyc'}):
        raise ValueError('Invalid support member path')
    return path


def inventory(root, value):
    marker = no_links(root / 'SUPPORT.json')
    if marker.stat().st_size > 8 * 1024 * 1024 or digest(marker) != value['inventory_sha256']:
        raise ValueError('Support inventory differs')
    rows = json.loads(marker.read_text(encoding='utf-8'))['files']
    if not isinstance(rows, dict) or not 0 < len(rows) <= MAX_FILES: raise ValueError('Support file count exceeded')
    return rows


def verify(root, value):
    root = no_links(root)
    rows = inventory(root, value)
    actual = set()
    pending = [(root, '')]
    while pending:
        directory, prefix = pending.pop()
        if prefix:
            info = os.lstat(directory)
            if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise ValueError('Linked support member')
        with os.scandir(directory) as entries:
            for entry in entries:
                # Windows already returns ordinary file attributes during enumeration.
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                    raise ValueError('Linked support member')
                name = prefix + entry.name
                if stat.S_ISDIR(info.st_mode):
                    pending.append((entry.path, name + '/'))
                    continue
                if name == 'SUPPORT.json':
                    continue
                relative(name)
                actual.add(name)
                row = rows.get(name)
                if (not stat.S_ISREG(info.st_mode) or row is None or info.st_size != row['size']
                        or digest(Path(entry.path)) != row['sha256']):
                    raise ValueError('Installed support file changed: ' + name)
    if actual != set(rows): raise ValueError('Installed support members differ')


@lru_cache(maxsize=4)
def _verified_root(resources, sha256, inventory_sha256):
    root = no_links(Path(resources) / 'minigene-support' / sha256)
    try:
        verify(root, {'inventory_sha256': inventory_sha256})
        return root
    except (OSError, ValueError, KeyError, TypeError): return None


def selected_root(resources):
    try:
        value = descriptor(resources)
        return _verified_root(str(no_links(resources)), value['sha256'], value['inventory_sha256'])
    except (OSError, ValueError, KeyError, TypeError): return None


def install(resources, *, archive=None):
    resources = no_links(resources)
    value = descriptor(resources)
    parent = no_links(resources / 'minigene-support'); parent.mkdir(exist_ok=True)
    target = no_links(parent / value['sha256'])
    if target.exists():
        try: verify(target, value)
        finally: _verified_root.cache_clear()
        return target
    work = Path(tempfile.mkdtemp(prefix='.install-', dir=parent)).absolute()
    try:
        if archive is None:
            archive = resources / ARCHIVE
        archive = no_links(archive)
        if archive.stat().st_size != value['bytes'] or digest(archive) != value['sha256']:
            raise ValueError('Support archive digest/size mismatch')
        stage = work / 'tree'; stage.mkdir()
        with zipfile.ZipFile(archive) as source:
            infos = source.infolist()
            if (not 0 < len(infos) <= MAX_FILES + 1 or sum(row.file_size for row in infos) > MAX_EXPANDED
                    or len({row.filename.casefold() for row in infos}) != len(infos)):
                raise ValueError('Support archive bounds exceeded')
            for row in infos:
                if row.is_dir() or stat.S_ISLNK(row.external_attr >> 16) or row.file_size > 256 * 1024 * 1024:
                    raise ValueError('Invalid support member')
                if row.filename == 'SUPPORT.json':
                    if row.file_size > 8 * 1024 * 1024: raise ValueError('Support inventory too large')
                    path = stage / row.filename
                else: path = stage.joinpath(*relative(row.filename).parts)
                path.parent.mkdir(parents=True, exist_ok=True)
                with source.open(row) as incoming, path.open('xb') as output: shutil.copyfileobj(incoming, output)
        verify(stage, value)
        os.replace(stage, target)
        _verified_root.cache_clear()
        return target
    finally:
        no_links(work)
        if not work.resolve().is_relative_to(parent.resolve()): raise ValueError('Support cleanup escaped root')
        shutil.rmtree(work)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('--resources', required=True); parser.add_argument('--archive')
    args = parser.parse_args()
    print('MINIGENE_SUPPORT_READY', install(Path(args.resources), archive=Path(args.archive) if args.archive else None))

"""Install the pinned H3 workflow engine using the app's GitHub connection."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import runpy
import shutil
import stat
import tempfile
from zipfile import ZipFile
from concurrent.futures import ThreadPoolExecutor


MAX_PART = 768 * 1024**2
MAX_EXPANDED = 9 * 1024**3
MAX_FILES = 100_000
PIN = re.compile(r'[0-9a-f]{64}\Z')


def unpack(path, destination, part, seen):
    with ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) != part['files'] or sum(entry.file_size for entry in entries) != part['expanded_bytes']:
            raise ValueError('H3 engine archive has unexpected contents')
        for entry in entries:
            name = entry.filename
            relative = PurePosixPath(name)
            key = name.casefold()
            if (entry.is_dir() or entry.flag_bits & 1 or entry.external_attr & 0x400
                    or stat.S_IFMT(entry.external_attr >> 16) not in {0, stat.S_IFREG}
                    or relative.is_absolute() or relative.as_posix() != name or key in seen
                    or re.search(r'[\\:\x00-\x1f\x7f<>"|?*]', name)
                    or any(p in {'.', '..'} or p.endswith(('.', ' ')) or
                           re.fullmatch(r'[^.]*~[0-9]+(?:\.[^.]*)?', p) or
                           re.fullmatch(r'(?i)(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\..*)?', p)
                           for p in relative.parts)):
                raise ValueError('H3 engine archive path is invalid')
            seen.add(key)
            target = destination.joinpath(*relative.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as source, target.open('xb') as output:
                shutil.copyfileobj(source, output, 1024**2)


def validate(value, expected):
    parts = value['assets']
    if value['schema_version'] != 1 or value['engine_sha256'] != expected or not PIN.fullmatch(expected):
        raise ValueError('H3 download manifest does not match the pinned engine')
    if not 1 <= len(parts) <= 32:
        raise ValueError('H3 download part count is invalid')
    for index, part in enumerate(parts, 1):
        if (part['name'] != f'MiniGene-H3-engine-{expected[:12]}-{index:02}.zip'
                or not PIN.fullmatch(part['sha256'])
                or type(part['id']) is not int or part['id'] <= 0
                or any(type(part[k]) is not int or not 0 < part[k] <= limit for k, limit in
                       [('bytes', MAX_PART + 64 * 1024**2), ('expanded_bytes', MAX_PART), ('files', MAX_FILES)])):
            raise ValueError('H3 download part is invalid')
    if (sum(p['expanded_bytes'] for p in parts) > MAX_EXPANDED or sum(p['files'] for p in parts) > MAX_FILES
            or len({part['id'] for part in parts}) != len(parts)):
        raise ValueError('H3 engine download exceeds its bounds')
    return parts


def windows_long_path(path):
    value = str(path)
    if os.name == 'nt' and not value.startswith('\\\\?\\'):
        value = '\\\\?\\UNC\\' + value[2:] if value.startswith('\\\\') else '\\\\?\\' + value
    return Path(value)


def install(resources, *, fetch=None, token_provider=None):
    resources = Path(resources).resolve(strict=True)
    adapter = resources / 'backend/genesis/video/minimax_h3'
    identity = runpy.run_path(str(adapter / 'runtime_identity.py'))
    verify = identity['verify_workflow_engine']
    config = resources / 'backend/genesis/runtime/resources/h3-engine-assets.json'
    if config.stat().st_size > 32_768:
        raise ValueError('H3 download manifest is too large')
    manifest = json.loads(config.read_bytes())
    pin = manifest['engine_sha256']
    u = runpy.run_path(str(resources / 'updater/updater.py'))
    parent = u['no_links'](resources.parent.parent / 'h3-workflow-engines')
    local = parent.with_name('h3-workflow-engine')
    target = parent / pin[:12]
    for path in (local, target):
        try:
            verify(path, pin)
            return path
        except (OSError, ValueError, KeyError):
            pass
    parts = validate(manifest, pin)
    cache = u['cache_for'](resources.parent) / 'h3-engine' / pin[:12]
    with u['installation_lock'](cache):
        status = cache / 'status.json'
        write = lambda state, **fields: u['write_json'](status, {'state': state, **fields})
        token = (token_provider or u['runtime_token'])()
        if not token:
            write('authentication_required')
            return None
        fetch = fetch or u['fetch_to']
        try:
            parent.mkdir(exist_ok=True)
            if target.exists():
                verify(target, pin)
                return target
            required = sum(part['expanded_bytes'] for part in parts)
            outstanding = sum(part['bytes'] for part in parts if not (cache / part['name']).is_file())
            if (shutil.disk_usage(parent).free < required or shutil.disk_usage(cache).free < outstanding
                    or parent.drive == cache.drive and shutil.disk_usage(parent).free < required + outstanding):
                write('insufficient_space')
                return None
            with tempfile.TemporaryDirectory(prefix='.h3-', dir=windows_long_path(parent)) as temp:
                stage = Path(temp) / 'engine'
                stage.mkdir()

                def download(part):
                    archive = u['secure_path'](cache, part['name'])
                    if (not archive.is_file() or archive.stat().st_size != part['bytes']
                            or u['digest'](archive) != part['sha256']):
                        fetch(u['API'] + '/releases/assets/' + str(part['id']), archive, part['bytes'],
                              token=token, expected_size=part['bytes'], expected_sha=part['sha256'])
                    return archive

                seen = set()
                write('downloading', part=1, total=len(parts))
                with ThreadPoolExecutor(max_workers=3) as pool:
                    for index, (part, archive) in enumerate(zip(parts, pool.map(download, parts)), 1):
                        write('downloading', part=index, total=len(parts))
                        unpack(archive, stage, part, seen)
                write('verifying')
                verify(stage, pin)
                rows = {}
                inventory = stage / 'WORKFLOW-FILES.sha256'
                for line in inventory.read_text(encoding='utf-8').splitlines():
                    sha, name = line.split('  ', 1)
                    if name in rows or not PIN.fullmatch(sha):
                        raise ValueError('H3 engine inventory is invalid')
                    rows[name] = sha
                if len(rows) != len(seen) - 2 or {name.casefold() for name in rows} != seen - {'workflow-engine.json', 'workflow-files.sha256'}:
                    raise ValueError('H3 engine inventory does not match the extracted files')

                def verify_file(item):
                    name, sha = item
                    with (stage / name).open('rb') as stream:
                        actual = hashlib.file_digest(stream, 'sha256').hexdigest()
                    if actual != sha:
                        raise ValueError('H3 engine file digest mismatch: ' + name)

                with ThreadPoolExecutor(max_workers=8) as pool:
                    for _ in pool.map(verify_file, rows.items()):
                        pass
                stage.rename(windows_long_path(target))
            for part in parts:
                u['secure_path'](cache, part['name']).unlink(missing_ok=True)
            write('ready')
            return target
        except Exception:
            write('failed')
            raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--resources', type=Path, required=True)
    try:
        install(parser.parse_args().resources)
    except Exception as error:
        print(type(error).__name__, str(error))
        raise SystemExit(1) from None

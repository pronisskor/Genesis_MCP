"""Assemble the verified common Python and private engine packages; never alter the inputs."""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil

ROOT = Path(__file__).resolve().parents[2]


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def relative_file(root, name):
    path = PurePosixPath(name)
    if path.is_absolute() or '..' in path.parts or '\\' in name or ':' in name:
        raise ValueError('Invalid runtime inventory path')
    file = root.joinpath(*path.parts)
    if file.is_symlink() or not file.resolve().is_relative_to(root.resolve()):
        raise ValueError('Linked runtime inventory path')
    return file


def assemble(base, h3, tts, output, *, link_files=False):
    assert not output.exists(), 'Runtime outputs are immutable; select a fresh output'
    manifest = json.loads((base / 'generation-runtime.json').read_text(encoding='utf-8'))
    assert manifest['python_version'] == '3.13.18' and manifest['runtime_id'] == 'cp313-torch210-cu130-v1'
    assert digest(base / 'FILES.sha256') == manifest['inventory']['sha256']
    output.mkdir(parents=True)
    count = 0
    for line in (base / 'FILES.sha256').read_text(encoding='utf-8').splitlines():
        expected, name = line.split('  ', 1)
        source = relative_file(base, name)
        assert digest(source) == expected, 'Base runtime changed: ' + name
        target = relative_file(output, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        if link_files:
            os.link(source, target)
        else:
            shutil.copy2(source, target)
        count += 1
        if count % 10000 == 0:
            print('COMMON_RUNTIME_FILES_VERIFIED', count, flush=True)
    result = copy.deepcopy(manifest)
    result['engine_dependencies'] = {}
    for engine, source in (('h3', h3), ('tts', tts)):
        folder = output / 'engine-dependencies' / engine
        folder.mkdir(parents=True)
        rows = {}
        for file in sorted(source.rglob('*')):
            if not file.is_file() or '__pycache__' in file.parts or file.suffix == '.pyc':
                continue
            if file.is_symlink() or 'cp312' in file.name or file.name.lower().startswith(('python.exe', 'pythonw.exe', 'python312')):
                raise ValueError('Engine dependencies must not contain another Python: ' + file.name)
            name = file.relative_to(source).as_posix()
            target = relative_file(folder, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file, target)
            rows[name] = digest(target)
        inventory = folder / 'FILES.sha256'
        inventory.write_text(''.join(value + '  ' + name + '\n' for name, value in sorted(rows.items())), encoding='utf-8')
        result['engine_dependencies'][engine] = {'path': 'engine-dependencies/' + engine,
                                                'inventory_sha256': digest(inventory)}
    helper_name = 'Lib/site-packages/genesis_newpy_runtime.py'
    helper = relative_file(output, helper_name)
    assert not helper.exists()
    shutil.copy2(ROOT / 'backend/genesis/runtime/engine_packages.py', helper)
    result['identity_files'][helper_name] = digest(helper)
    result['provenance'].get('sdk', {}).pop('sdk', None)
    result['provenance']['newpy'] = {'repository': 'pronisskor/Genesis_newPY',
        'python': '3.13.18', 'h3': {'comfy-kitchen': '0.2.40', 'comfy-aimdo': '0.6.0'},
        'tts': {'voxcpm': '2.0.3', 'soundfile': '0.14.0', 'librosa': '1.0.1'}}
    inventory = {path.relative_to(output).as_posix(): digest(path) for path in output.rglob('*') if path.is_file()}
    (output / 'FILES.sha256').write_text(''.join(value + '  ' + name + '\n' for name, value in sorted(inventory.items())), encoding='utf-8')
    result['inventory']['sha256'] = digest(output / 'FILES.sha256')
    (output / 'generation-runtime.json').write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    print('NEWPY_RUNTIME_READY', json.dumps({'files': len(inventory), 'manifest_sha256': digest(output / 'generation-runtime.json'),
                                           'python': result['python_version']}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for name in ('base', 'h3', 'tts', 'out'):
        parser.add_argument('--' + name, required=True, type=Path)
    parser.add_argument('--link-files', action='store_true', help='Build-machine optimization only; ZIP assets contain ordinary independent files')
    args = parser.parse_args()
    assemble(args.base.resolve(), args.h3.resolve(), args.tts.resolve(), args.out.resolve(), link_files=args.link_files)

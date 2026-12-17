"""Build immutable, hash-verified program updates and a split portable installation."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import updater as u


def write(file, value):
    file.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')


def package(distribution, baseline, output, portable_base=None, zip_tool=None):
    assert not output.exists(), 'Artifact output must be fresh'
    output.mkdir(parents=True)
    app = distribution / 'app'
    info = json.loads((distribution / 'BUILD.json').read_bytes())
    # Retired members cannot survive by updating an older portable ZIP in place.
    if info.get('qwen_image_packaged') is False:
        portable_base = None
    current = u.identity(app)
    previous = u.identity(baseline)
    assert current['track'] == previous['track']
    files = {}
    before = {}
    for name in info['files']:
        if name in {'resources/backend/genesis/video/minimax_h3/NOTICE.md',
                    'resources/backend/genesis/video/minimax_h3/prompt_guide.md'}:
            # Static SDK documentation ships outside mutable program payloads.
            continue
        assert u.allowed_payload(name), name
        file = app / name
        original = baseline / name
        value = u.digest(original) if original.is_file() else None
        before[name] = value
        files[name] = {'sha256': u.digest(file), 'size': file.stat().st_size, 'before': [value]}
    metadata = {key: info[key] for key in ('version', 'buildId', 'repository', 'track')}
    metadata.update(schemaVersion=1, runtime=u.RUNTIME)
    manifest = {**metadata, 'requires': {'electron': u.RUNTIME['electron'], 'versions': [previous['version']],
        'buildIds': [previous['buildId']]}, 'files': files,
        'baselines': [{**previous, 'files': before}],
        'identityFiles': {name: u.digest(app / name) for name in ('version', 'resources/default_app.asar',
            'resources/runtime/python.exe','resources/runtime/python313.dll','resources/runtime/python313.zip')}}
    raw = json.dumps(manifest, indent=2).encode('utf-8')
    archive = output / f"Genesis-{info['track']}-{info['version']}-{info['buildId']}.zip"
    with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zipped:
        zipped.writestr('UPDATE_MANIFEST.json', raw)
        for name in files:
            zipped.write(app / name, 'payload/' + name)
    descriptor = {**metadata, 'manifestSha256': hashlib.sha256(raw).hexdigest(),
        'package': {'name': archive.name, 'sha256': u.digest(archive), 'size': archive.stat().st_size}}
    u.validate_descriptor(descriptor)
    u.validate_manifest(manifest, descriptor)
    u.check_baseline(baseline, manifest)
    write(output / (info['track'] + '-update.json'), descriptor)
    print('NEWPY_UPDATE_PACKAGED', archive.stat().st_size, flush=True)

    # Never publish installation-local paths, photos, outputs, user data or intermediate source trees.
    excluded = {'app/installation.json','app/h3-models.json','app/resources/voxcpm2-runtime.json','app/resources/music-runtime.json'}
    portable = output / f"Genesis_newPY-{info['version']}-Windows-x64.zip"
    count = 0
    if portable_base is not None:
        assert zip_tool is not None and zip_tool.is_file()
        shutil.copyfile(portable_base, portable)
        # Preserve already-compressed immutable runtime bytes; update only program entries.
        subprocess.run([str(zip_tool), 'u', '-tzip', '-mx=3', str(portable),
            *('app/' + name for name in info['files']), 'Genesis_newPY.cmd'],
            cwd=distribution, check=True, stdout=subprocess.DEVNULL)
        with zipfile.ZipFile(portable) as zipped:
            names = zipped.namelist()
            assert len(names) == len(set(names))
            assert not any(name in names for name in excluded)
            count = len(names) - 4
    else:
      with zipfile.ZipFile(portable, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=3) as zipped:
        for root in ('app', 'h3-workflow-engine'):
            for file in sorted((distribution / root).rglob('*')):
                if not file.is_file():
                    continue
                name = file.relative_to(distribution).as_posix()
                if name in excluded:
                    continue
                assert '.venv' not in file.parts and '/build/runtime/' not in name
                assert file.suffix.lower() not in {'.safetensors','.gguf'}, name
                assert file.suffix.lower() != '.pth' or file.stat().st_size < 1024 * 1024, name
                zipped.write(file, name)
                count += 1
                if count % 10000 == 0:
                    print('NEWPY_PORTABLE_FILES', count, flush=True)
        zipped.write(distribution / 'Genesis_newPY.cmd', 'Genesis_newPY.cmd')
        zipped.write(HERE / 'configure.py', 'scripts/configure.py')
        zipped.write(HERE / 'Setup.cmd', 'Setup.cmd')
        zipped.write(HERE.parents[1] / 'README.md', 'README.md')
    # GitHub has a per-asset limit; byte parts are reconstructed and hashed before extraction.
    part_size = 1800 * 1024 * 1024
    parts = []
    if portable.stat().st_size > part_size:
        with portable.open('rb') as source:
            index = 1
            while source.tell() < portable.stat().st_size:
                part = output / (portable.name + f'.{index:03d}')
                remaining = part_size
                with part.open('xb') as target:
                    while remaining and (chunk := source.read(min(8 * 1024 * 1024, remaining))):
                        target.write(chunk)
                        remaining -= len(chunk)
                parts.append({'name': part.name, 'size': part.stat().st_size, 'sha256': u.digest(part)})
                index += 1
    else:
        parts.append({'name': portable.name, 'size': portable.stat().st_size, 'sha256': u.digest(portable)})
    inventory = {'schemaVersion': 1, **metadata, 'portable': {'name': portable.name,
        'size': portable.stat().st_size, 'sha256': u.digest(portable)}, 'parts': parts,
        'python': '3.13.18', 'torch': '2.10.0+cu130', 'files': count,
        'modelsIncluded': False, 'userDataIncluded': False, 'automaticUpdatesEnabled': True}
    write(output / 'INSTALLATION.json', inventory)
    shutil.copyfile(HERE / 'Install.ps1', output / 'Install.ps1')
    print('NEWPY_PORTABLE_PACKAGED', json.dumps({'bytes': portable.stat().st_size, 'parts': len(parts), 'files': count}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--distribution', type=Path, required=True)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--portable-base', type=Path)
    parser.add_argument('--zip-tool', type=Path)
    args = parser.parse_args()
    package(args.distribution.resolve(), args.baseline.resolve(), args.out.resolve(),
            args.portable_base.resolve() if args.portable_base else None,
            args.zip_tool.resolve() if args.zip_tool else None)

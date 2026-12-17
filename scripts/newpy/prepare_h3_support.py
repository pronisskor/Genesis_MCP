"""Retain unchanged H3 support; never copy retired image engines or libraries."""
import argparse,hashlib,importlib.util,json,zipfile
from pathlib import Path


def digest(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def prepare(baseline,resources):
    config='backend/genesis/runtime/resources/minigene-support.json'
    previous=json.loads((baseline/config).read_text(encoding='utf-8'))
    source=baseline/'minigene-support'/previous['sha256']
    marker=source/'SUPPORT.json'
    assert digest(marker)==previous['inventory_sha256'],'Existing H3 support inventory changed'
    original=json.loads(marker.read_text(encoding='utf-8'))['files']
    rows={name:dict(value) for name,value in original.items() if name.startswith(('engines/h3/','notices/internal-engines/'))}
    assert rows and any(name.startswith('engines/h3/') for name in rows)
    for name,row in rows.items():
        path=source/name
        assert not path.is_symlink() and not path.is_junction()
        assert path.stat().st_size==row['size'] and digest(path)==row['sha256'],name
    changes={}
    if previous['schema_version']==1:
        replacements={
            'engines/h3/owned_server.py':[(b'from genesis.image import qwen_bootstrap',b'from genesis.runtime import comfy_bootstrap'),
                                          (b'Path(qwen_bootstrap.__file__)',b'Path(comfy_bootstrap.__file__)')],
            'engines/h3/provider.py':[(b"dependencies / 'qwen-dependencies.json'",b"dependencies / 'generation-runtime.json'"),
                                      (b'from genesis.runtime.engines import child_dependencies',b'from genesis.runtime.engines import child_dependencies\n    from genesis_newpy_runtime import engine_packages'),
                                      (b'if not (dependencies / relative).is_file():',b"if not any((base / relative).is_file() for base in (dependencies / 'Lib/site-packages', engine_packages(dependencies, 'h3', verify_files=False)) if base is not None):")],
        }
        for name,pairs in replacements.items():
            raw=(source/name).read_bytes()
            for old,new in pairs:
                assert raw.count(old)==1,(name,old)
                raw=raw.replace(old,new)
            changes[name]=raw
            rows[name]={'size':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}
    inventory=json.dumps({'schema_version':1,'components':['h3'],'files':rows},sort_keys=True).encode('utf-8')
    archive_name='backend/genesis/runtime/resources/minigene-h3-support.zip'
    archive=resources/archive_name;archive.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(archive,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as target:
        def member(name,raw):
            info=zipfile.ZipInfo(name,(2026,1,1,0,0,0));info.create_system=3;info.external_attr=0o100644<<16
            target.writestr(info,raw,compress_type=zipfile.ZIP_DEFLATED,compresslevel=6)
        member('SUPPORT.json',inventory)
        for name in sorted(rows):
            member(name,changes[name] if name in changes else (source/name).read_bytes())
    value={'schema_version':2,'repository':'pronisskor/Genesis_newPY','python_abi':'cp313',
           'archive':archive_name,'bytes':archive.stat().st_size,'sha256':digest(archive),
           'inventory_sha256':hashlib.sha256(inventory).hexdigest()}
    (resources/config).write_text(json.dumps(value,indent=2),encoding='utf-8')
    module_path=Path(__file__).resolve().parents[2]/'backend/genesis/runtime/minigene_support.py'
    spec=importlib.util.spec_from_file_location('h3_support_packager',module_path)
    support=importlib.util.module_from_spec(spec);spec.loader.exec_module(support)
    selected=support.install(resources)
    assert support.selected_root(resources)==selected
    assert not (selected/'engines/qwen').exists() and not (selected/'qwen-dependencies').exists()
    return {'passed':True,'h3_files_unchanged':len(rows)-len(changes),'shared_bootstrap_references_updated':list(changes),
            'archive_bytes':value['bytes'],'sha256':value['sha256']}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('baseline',type=Path);parser.add_argument('resources',type=Path)
    args=parser.parse_args();print('H3_ONLY_SUPPORT_READY',json.dumps(prepare(args.baseline.resolve(),args.resources.resolve())),flush=True)

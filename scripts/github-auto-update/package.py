"""Bounded program-only release and bootstrap; never traverses runtimes/data."""
import argparse
import json
from pathlib import Path
import shutil
import zipfile
import updater as u

FILES=['Genesis.exe','resources/app.asar','resources/updater/updater.py','resources/update-release.json']
IDENTITIES=['version','resources/default_app.asar','resources/runtime/python.exe','resources/runtime/python313.dll','resources/runtime/python313.zip']


def zip_entry(archive,name,source=None,data=None,build_id='20000101.0'):
    date=build_id[:8];info=zipfile.ZipInfo(name,(int(date[:4]),int(date[4:6]),int(date[6:8]),0,0,0))
    info.compress_type=zipfile.ZIP_DEFLATED;info.create_system=3;info.external_attr=0o100644<<16
    with archive.open(info,'w') as out:
        if source is not None:
            with Path(source).open('rb') as incoming:shutil.copyfileobj(incoming,out,1024*1024)
        else:out.write(data)


def package(base,build,track='base',seed_baseline=False,migration_baseline=False):
    track=u.release_track(track)
    receipt=u.load_json(build/'BUILD.json')
    if receipt.get('track','base')!=track:raise u.UpdateError('Build receipt track mismatch')
    previous=base.parent/'manifest.json'
    old=None
    if previous.is_file() and not (base/'version').exists():
        old=u.load_json(previous)
        if old.get('track')!=track:raise u.UpdateError('Previous release track mismatch')
        current={'version':old['version'],'buildId':old['buildId'],'track':old['track']}
        runtime_identities=old['identityFiles']
        previous_files={name:row['sha256'] for name,row in old['files'].items()}
    else:
        current=u.identity(base)
        if current['track']!=track:raise u.UpdateError('Seed baseline track mismatch')
        if migration_baseline:
            metadata=u.load_json(base/'resources/update-release.json')
            if seed_baseline or track!='minimax' or current['version']!='0.1.3' or metadata.get('repository')!='pronisskor/Genesis' or metadata.get('track')!='minimax':
                raise u.UpdateError('Only explicit legacy Genesis MiniMax 0.1.3 migration is supported')
        elif seed_baseline:
            if track!='minimax' or current['version']!=receipt['version']:raise u.UpdateError('Explicit seed baseline must be a same-version MiniMax installation')
        elif track!='base' or current['version']!='0.1.1':raise u.UpdateError('Use previous verified same-track release assets or an explicit MiniMax seed baseline')
        runtime_identities={name:u.digest(u.secure_path(base,name)) for name in IDENTITIES}
        previous_files=None
    version=receipt['version'];build_id=receipt['buildId']
    if not u.newer(version,build_id,current['version'],current['buildId']):raise u.UpdateError('Release must advance identity')
    program=Path(receipt['program']);assets=build/'assets';assets.mkdir()
    baseline_rows=[] if old is None else list(old.get('baselines',[]))
    current_hashes={}
    files={}
    selected=sorted(receipt['files'])
    if previous_files is not None and set(previous_files)-set(selected):raise u.UpdateError('Program removal requires an explicit reviewed migration')
    for name in selected:
        f=u.secure_path(program,name);before=u.secure_path(base,name)
        if not u.allowed_payload(name) or u.digest(f)!=receipt['files'][name]:raise u.UpdateError('Build file mismatch')
        if previous_files is not None and name in previous_files and (not before.is_file() or u.digest(before)!=previous_files[name]):raise u.UpdateError('Previous program baseline changed')
        files[name]={'sha256':u.digest(f),'size':f.stat().st_size,'before':[u.digest(before) if before.is_file() else None]}
        current_hashes[name]=files[name]['before'][0]
    baseline_rows=[row for row in baseline_rows if (row['version'],row['buildId'])!=(current['version'],current['buildId'])]
    baseline_rows.append({'track':track,'version':current['version'],'buildId':current['buildId'],'files':current_hashes})
    for row in baseline_rows:
        if row.get('track','base')!=track:raise u.UpdateError('Transitive baseline track mismatch')
        row['track']=track
        row['files']={name:row['files'].get(name) for name in selected}
    for name,row in files.items():row['before']=list(dict.fromkeys(base['files'][name] for base in baseline_rows))
    manifest={'schemaVersion':1,'repository':u.REPOSITORY,'track':track,'version':version,'buildId':build_id,
              'runtime':u.RUNTIME,'requires':{'versions':sorted({row['version'] for row in baseline_rows}),
              'buildIds':sorted({row['buildId'] for row in baseline_rows}),'electron':'41.0.2'},
              'baselines':baseline_rows,'identityFiles':runtime_identities,'files':files}
    raw=(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n').encode()
    archive=assets/f'Genesis-{track}-{version}-{build_id}.zip'
    with zipfile.ZipFile(archive,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        zip_entry(z,'UPDATE_MANIFEST.json',data=raw,build_id=build_id)
        for name in selected:zip_entry(z,'payload/'+name,source=program/name,build_id=build_id)
    d={key:manifest[key] for key in ['schemaVersion','repository','track','version','buildId','runtime']}
    import hashlib
    d.update(manifestSha256=hashlib.sha256(raw).hexdigest(),package={'name':archive.name,'size':archive.stat().st_size,'sha256':u.digest(archive)})
    inventory={'schemaVersion':1,'repository':u.REPOSITORY,'track':track,'version':version,'buildId':build_id,
               'runtime':u.RUNTIME,'identityFiles':runtime_identities,'files':{name:{'sha256':row['sha256'],'size':row['size']} for name,row in files.items()}}
    inventory_name=track+'-program-inventory.json';descriptor_name=track+'-update.json'
    u.write_json(assets/inventory_name,inventory)
    d['inventorySha256']=u.digest(assets/inventory_name);d['requires']=manifest['requires']
    u.validate_descriptor(d,track);u.write_json(assets/descriptor_name,d)
    check=build/'verified-archive';u.unpack_verified(archive,d,check)
    bootstrap=build/'bootstrap';bootstrap.mkdir()
    shutil.copyfile(Path(__file__).with_name('updater.py'),bootstrap/'updater.py')
    shutil.copyfile(Path(__file__).with_name('Bootstrap.ps1'),bootstrap/'Bootstrap.ps1')
    shutil.copyfile(assets/descriptor_name,bootstrap/descriptor_name)
    (bootstrap/'BOOTSTRAP.sha256').write_text('\n'.join(f'{u.digest(bootstrap/name)}  {name}' for name in ['updater.py','Bootstrap.ps1',descriptor_name])+'\n',encoding='ascii')
    (bootstrap/'README_KO.md').write_text(f'기존 {track} 앱을 종료한 뒤 이 ZIP을 별도 폴더에 풉니다. 프로그램 ZIP도 같은 폴더에 두세요.\nPowerShell: .\\Bootstrap.ps1 -Target "기존 같은 계열 Genesis 폴더"\n모델·설정·전용 Python·외부 H3는 교체하지 않습니다. 완료 뒤 기존 Genesis.exe를 직접 실행하세요.\n',encoding='utf-8-sig')
    bootzip=assets/f'Genesis-{track}-bootstrap-{version}-{build_id}.zip'
    with zipfile.ZipFile(bootzip,'x',compression=zipfile.ZIP_DEFLATED) as z:
        for f in sorted(bootstrap.iterdir()):zip_entry(z,f.name,source=f,build_id=build_id)
    hashes={p.name:u.digest(p) for p in assets.iterdir() if p.is_file()}
    (assets/'SHA256SUMS.txt').write_text(''.join(f'{value}  {name}\n' for name,value in sorted(hashes.items())),encoding='ascii')
    u.write_json(build/'PACKAGE.json',{'passed':True,'version':version,'buildId':build_id,'track':track,'assets':str(assets),
        'files':{str(p.relative_to(build)):u.digest(p) for p in assets.iterdir() if p.is_file()},
        'sizes':{p.name:p.stat().st_size for p in assets.iterdir() if p.is_file()},'runtimeIncluded':False,'modelsIncluded':False,
        'accountDataIncluded':False,'externalAddonIncluded':False,'explicitSeedBaseline':seed_baseline,'payloadFiles':selected,'exeAsarIntegrityVerified':True})
    return d


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--base',required=True);parser.add_argument('--build',required=True)
    parser.add_argument('--track',choices=sorted(u.TRACKS),default='base');parser.add_argument('--seed-baseline',action='store_true')
    parser.add_argument('--migration-baseline',action='store_true')
    args=parser.parse_args();package(Path(args.base),Path(args.build),args.track,args.seed_baseline,args.migration_baseline);print('PROGRAM_PACKAGE_AND_BOOTSTRAP_VERIFIED')

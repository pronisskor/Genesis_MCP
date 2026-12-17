"""Prepare small pinned SDK/code components; large libraries remain vendor wheels."""
import hashlib,json,os,sys,zipfile,importlib.metadata
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
RUNTIME=Path(sys.executable).resolve().parent
OUT=ROOT/'build/mcp-components'
OUT.mkdir(parents=True,exist_ok=True)
def sha(file):
    with file.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def archive(name,files,license):
    target=OUT/(name+'.zip');rows={}
    with zipfile.ZipFile(target,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=3) as zipped:
        for relative,file in sorted(files.items()):
            assert not file.is_symlink() and file.is_file()
            info=zipfile.ZipInfo(relative,(2026,12,16,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED
            with file.open('rb') as source,zipped.open(info,'w',force_zip64=True) as destination:
                import shutil
                shutil.copyfileobj(source,destination,1024*1024)
            rows[relative]={'sha256':sha(file),'bytes':file.stat().st_size}
        info=zipfile.ZipInfo('COMPONENT.json',(2026,12,16,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED
        zipped.writestr(info,json.dumps({'schema':1,'id':name,'files':rows,'license':license},indent=2))
    record={'id':name,'bytes':target.stat().st_size,'sha256':sha(target),'expanded_bytes':sum(r['bytes'] for r in rows.values())+1024*1024,'files':len(rows)+1,'license':license,'url':f'https://github.com/pronisskor/Genesis_MCP/releases/download/components-0.1.0/{target.name}','published':False}
    (OUT/(name+'.json')).write_text(json.dumps(record,indent=2),encoding='utf-8');print(json.dumps({**record,'url':None}),flush=True);return record
def tree(directory,prefix=''):
    return {prefix+p.relative_to(directory).as_posix():p for p in directory.rglob('*') if p.is_file() and '__pycache__' not in p.parts and '.git' not in p.parts and p.suffix not in {'.pyc','.pyo'} and p.name!='direct_url.json'}
def main():
    inventory=json.loads((ROOT/'docs/mcp/wheel-sources.json').read_text())
    files={p.name:p for p in RUNTIME.iterdir() if p.is_file() and p.name not in {'FILES.sha256','generation-runtime.json','pythonw.exe'}}
    for name in ('include','libs'):files.update(tree(RUNTIME/name,name+'/'))
    helper=RUNTIME/'Lib/site-packages/genesis_newpy_runtime.py';files[helper.relative_to(RUNTIME).as_posix()]=helper
    records=[archive('python-3.13.18-cp313-win-amd64',files,'PSF-2.0')]
    covered=set();overrides={}
    for row in inventory:
        if row['source']!='official-wheel':continue
        dist=importlib.metadata.distribution(row['name'])
        for relative in dist.files or []:
            file=Path(os.path.abspath(dist.locate_file(relative)));covered.add(file)
            if row['name'].lower()=='av' or file.suffix not in {'.py','.pth','.json'} or not relative.hash or relative.hash.mode!='sha256' or not file.is_file():continue
            import base64
            actual=base64.urlsafe_b64encode(bytes.fromhex(sha(file))).decode().rstrip('=')
            if actual!=relative.hash.value and file.is_relative_to(RUNTIME/'Lib'):
                overrides[file.relative_to(RUNTIME).as_posix()]=file
    custom={name:file for name,file in tree(RUNTIME/'Lib','Lib/').items() if file.absolute() not in covered}
    records.append(archive('common-code-cp313',custom,'Original pinned distributions; notices preserved'))
    records.append(archive('compatibility-overlays',overrides,'Original approved runtime modifications; upstream notices'))
    (OUT/'compatibility-overlays.json').write_text(json.dumps({name:sha(file) for name,file in overrides.items()},indent=2),encoding='utf-8')
    for name in ('h3','tts'):
        folder=RUNTIME/'engine-dependencies'/name
        records.append(archive('engine-dependencies-'+name,tree(folder), 'Original pinned package licenses; notices preserved'))
    original=ROOT.parent/'Genesis_newPY/build/installed-v020-final'
    engine=original/'h3-workflow-engine'
    records.append(archive('h3-workflow-code',tree(engine),'GPL-3.0; upstream component notices'))
    source=original/'app/resources/backend/genesis/runtime/resources/minigene-h3-support.zip'
    records.append({'id':'h3-support','bytes':source.stat().st_size,'sha256':sha(source),'expanded_bytes':800*1024*1024,'files':12000,'license':'Upstream H3/ComfyUI notices','url':'https://github.com/pronisskor/Genesis_MCP/releases/download/components-0.1.0/minigene-h3-support.zip','published':False})
    import shutil
    shutil.copyfile(source,OUT/'minigene-h3-support.zip')
    template=json.loads((RUNTIME/'generation-runtime.json').read_text())
    (OUT/'runtime-template.json').write_text(json.dumps(template,indent=2),encoding='utf-8')
    (OUT/'components.json').write_text(json.dumps(records,indent=2),encoding='utf-8')
if __name__=='__main__':main()

"""Resolve only missing CUT dependencies; installed common versions are immutable."""
import hashlib,importlib.metadata as md,json,os,subprocess,sys,urllib.request
from pathlib import Path
root=Path(__file__).resolve().parents[3]
work=json.loads((root/'docs/mcp/feature-links/working.json').read_text())
runtime=Path(work['runtime']);assert Path(sys.executable).resolve()==(runtime/'python.exe').resolve()
folder=Path(work['out'])/'cut-dependencies';folder.mkdir(parents=True,exist_ok=True)
env={k:v for k,v in os.environ.items() if not any(s in k.upper() for s in ['TOKEN','SECRET','PASSWORD','CREDENTIAL','API_KEY'])}
env.update(PIP_CONFIG_FILE=os.devnull,PYTHONDONTWRITEBYTECODE='1',PYTHONIOENCODING='utf-8',HF_HUB_DISABLE_IMPLICIT_TOKEN='1')
before={d.metadata['Name'].lower().replace('_','-'):d.version for d in md.distributions()}
constraints=folder/'constraints.txt'
missing_pins=[]
for line in (root/'backend/requirements-cut-edit-runtime.txt').read_text(encoding='utf-8').splitlines():
    if not line or line.startswith('#'):continue
    name,version=line.split('==')
    if name not in before and name not in {'soundfile','torch','torchaudio','av'}:missing_pins.append(line)
constraints.write_text('\n'.join([*(f'{k}=={v}' for k,v in sorted(before.items())),*missing_pins,'soundfile==0.14.0'])+'\n')
command=[sys.executable,'-I','-B','-m','pip','install','--isolated','--index-url','https://pypi.org/simple','--only-binary=:all:','--no-binary=stable-ts-whisperless','--no-build-isolation','--disable-pip-version-check','--no-cache-dir','--constraint',str(constraints)]
report=folder/'resolve.json'
subprocess.run(command+['--dry-run','--report',str(report),'faster-whisper==1.2.1','ctranslate2==4.8.2','speechbrain==1.1.1','stable-ts-whisperless==2.19.1'],env=env,check=True)
rows=[]
for item in json.loads(report.read_text(encoding='utf-8'))['install']:
    info=item['download_info'];url=info['url'];assert url.startswith('https://files.pythonhosted.org/')
    name=item['metadata']['name'].lower().replace('_','-');assert name not in before,(name,'would replace common package')
    sha=info['archive_info']['hashes']['sha256'];file=folder/url.split('/')[-1]
    if not file.is_file():
        with urllib.request.urlopen(url,timeout=60) as source,file.open('wb') as target:
            import shutil;shutil.copyfileobj(source,target)
    with file.open('rb') as stream:assert hashlib.file_digest(stream,'sha256').hexdigest()==sha
    rows.append({'name':name,'version':item['metadata']['version'],'url':url,'sha256':sha,'bytes':file.stat().st_size,'license':item['metadata'].get('license_expression') or item['metadata'].get('license'),'filename':file.name})
lock=folder/'requirements.txt';lock.write_text('\n'.join(f"{r['name']}=={r['version']} --hash=sha256:{r['sha256']}" for r in rows)+'\n')
if rows:subprocess.run([sys.executable,'-I','-B','-m','pip','install','--isolated','--no-index','--no-deps','--no-build-isolation','--no-compile','--disable-pip-version-check','--require-hashes','--find-links',str(folder),'-r',str(lock)],env=env,check=True)
after={d.metadata['Name'].lower().replace('_','-'):d.version for d in md.distributions()}
assert all(after.get(k)==v for k,v in before.items())
evidence={'python':sys.version,'torch':after['torch'],'preserved_packages':before,'added':rows}
(root/'docs/mcp/feature-links/cut-dependencies.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
print('CUT_DEPENDENCIES_PREPARED',len(rows),flush=True)

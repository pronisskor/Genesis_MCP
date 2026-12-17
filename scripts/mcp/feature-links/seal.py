"""Seal the new feature environment after all selected libraries are prepared."""
import hashlib,json,sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
root=Path(__file__).resolve().parents[3];work=json.loads((root/'docs/mcp/feature-links/working.json').read_text());runtime=Path(work['runtime'])
assert Path(sys.executable).resolve()==(runtime/'python.exe').resolve()
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
identity=runtime/'generation-runtime.json';value=json.loads(identity.read_text())
for relative,digest in value['identity_files'].items():assert sha(runtime/relative)==digest,relative
for engine in ['h3','tts']:
    file=runtime/f'engine-dependencies/{engine}/FILES.sha256';assert sha(file)==value['engine_dependencies'][engine]['inventory_sha256']
files=sorted(p for p in runtime.rglob('*') if p.is_file() and p not in (runtime/'FILES.sha256',identity) and '__pycache__' not in p.parts and p.suffix!='.pyc')
def inventory_row(p):return f'{sha(p)}  {p.relative_to(runtime).as_posix()}\n'
with ThreadPoolExecutor(max_workers=4) as pool:
    rows=list(pool.map(inventory_row,files))
(runtime/'FILES.sha256').write_text(''.join(rows),encoding='utf-8',newline='\n')
value['inventory']['sha256']=sha(runtime/'FILES.sha256')
value['provenance']['feature_links']={'product':'com.genesis.mcp','python':'3.13.18','torch':'2.10.0+cu130','av':'18.1.1','additional_dependencies':'docs/mcp/feature-links/cut-dependencies.json','read_only_models':True}
identity.write_text(json.dumps(value,indent=2),encoding='utf-8')
file=Path(work['data'])/'setup/runtime.json';file.parent.mkdir(parents=True,exist_ok=True);file.write_text(json.dumps({'schema_version':1,'generation_runtime_root':str(runtime),'generation_runtime_sha256':sha(identity)},indent=2),encoding='utf-8')
print('OWNED_RUNTIME_SEALED',len(files),sha(identity),flush=True)

"""Measure control-plane imports before assigning optional GPU wheels."""
import sys,json,tempfile,importlib.metadata
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'backend'))
from genesis.api.app import create_app
from genesis.runtime.generation import context_from_environment
from fastapi.testclient import TestClient
import uvicorn
with tempfile.TemporaryDirectory(dir=ROOT/'build') as folder:
    app=create_app(Path(folder),'api-wheel-probe')
    with TestClient(app,headers={'X-Genesis-Token':'api-wheel-probe'}) as client:assert client.get('/health').status_code==200
runtime=Path(sys.executable).resolve().parent/'Lib/site-packages'
top=set()
for module in tuple(sys.modules.values()):
    file=getattr(module,'__file__',None)
    if not file:continue
    p=Path(file).resolve()
    if p.is_relative_to(runtime):top.add(p.relative_to(runtime).parts[0].split('.')[0])
mapping=importlib.metadata.packages_distributions();names=set()
for name in top:names.update(mapping.get(name,[]))
names.update(['h11','httpx','httptools','websockets','wsproto','watchfiles','click','colorama','PyYAML','numpy','Pillow','av','psutil','python-multipart'])
installed={d.metadata['Name'].lower().replace('_','-'):d.metadata['Name'] for d in importlib.metadata.distributions()}
selected=sorted({installed[n.lower().replace('_','-')] for n in names if n.lower().replace('_','-') in installed},key=str.lower)
report={'torch_imported':'torch' in sys.modules,'packages':selected,'unregistered_modules':sorted(n for n in top if n not in mapping)}
(ROOT/'docs/mcp/api-runtime-packages.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report))

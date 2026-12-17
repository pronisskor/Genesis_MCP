import json,os,socket,sys
from pathlib import Path
import uvicorn
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'backend'))
from genesis.api.app import create_app
from genesis.storage.projects import atomic_json
from genesis.upscale.media import MediaStore
root=Path(sys.argv[1]);token=__import__('secrets').token_hex(32)
app=create_app(root/'data',token)
a=app.state.projects.create('편집 화면 시험 A');b=app.state.projects.create('전환 확인 B')
source=ROOT.parent/'Genesis_newPY'/'build'/'ace-step-probes'/'acceptance'/'1797057513895'
files=[next((source/kind/'data'/'projects').glob('*/results/*.mp4')) for kind in ('h3-before','h3-after')]
refs=[MediaStore(app.state.projects).import_file(a.id,p).id for p in files]
edit=app.state.mcp_editing.store.create(a.id,refs,'화면 확인 편집본')
atomic_json(root/'data'/'mcp'/'hyperframes-toolchain.json',json.loads(os.environ['GENESIS_HF_TEST_TOOLS']))
with socket.socket() as sock:
    sock.bind(('127.0.0.1',0));sock.listen(128)
    atomic_json(root/'ui-connection.json',{'baseUrl':'http://127.0.0.1:'+str(sock.getsockname()[1]),'token':token,'a':a.id,'b':b.id,'edit':edit['edit_id']})
    uvicorn.Server(uvicorn.Config(app,access_log=False,log_level='warning')).run(sockets=[sock])

"""Real create_app + service lifecycle; calculation alone is a held CPU fixture."""
from pathlib import Path
import tempfile,threading,time,unittest
from fastapi.testclient import TestClient
from PIL import Image
from genesis.api.app import create_app
from genesis.runtime.server import attach_mcp_lifecycle
from ltx_py_engine.contracts.engine_adapter_types import EngineCancelled

class EditingLifecycleTests(unittest.TestCase):
    def test_same_coordinator_reports_busy_until_explicit_cancel_and_cleanup(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);app=create_app(root/'data','lifecycle-fixture');stopped=threading.Event()
            attach_mcp_lifecycle(app,'a'*24,stopped.set)
            with TestClient(app,headers={'X-Genesis-Token':'lifecycle-fixture'}) as client:
                p=app.state.mcp_editing;self.assertIs(p.lock,app.state.jobs.lock)
                project=app.state.projects.create('편집 상태 통합 확인');photo=root/'input.png';Image.new('RGB',(128,128)).save(photo);app.state.projects.import_input(project.id,photo)
                edit=p.store.create(project.id,['input:0'],'상태 확인')
                p.engine.tools=lambda:{'cpu_fixture':True}
                entered=threading.Event()
                def calculate(request,emit,cancelled,workspace):
                    entered.set();emit({'phase':'held-cpu-fixture','progress':.1})
                    while not cancelled():time.sleep(.01)
                    raise EngineCancelled()
                p.engine.generate=calculate
                accepted=client.post(f'/mcp-editing/{project.id}/edits/{edit["edit_id"]}/render/1',json={});self.assertEqual(accepted.status_code,200,accepted.text);identity=accepted.json()['job_id']
                self.assertTrue(entered.wait(5));self.assertEqual(p.active,identity)
                status=client.get('/_mcp-service/state');self.assertEqual(status.status_code,200);self.assertTrue(status.json()['busy']);self.assertIn('mcp_editing',status.json()['reasons'])
                self.assertEqual(client.post('/_mcp-service/shutdown').status_code,409);self.assertFalse(stopped.is_set())
                client.post(f'/mcp-editing/{project.id}/jobs/{identity}/cancel',json={})
                deadline=time.monotonic()+10
                while app.state.jobs.get(identity).state not in {'cancelled','failed','completed'} and time.monotonic()<deadline:time.sleep(.02)
                self.assertEqual(app.state.jobs.get(identity).state,'cancelled');self.assertIsNone(p.active)
                self.assertFalse(client.get('/_mcp-service/state').json()['busy']);self.assertEqual(client.post('/_mcp-service/shutdown').status_code,200);self.assertTrue(stopped.is_set())
if __name__=='__main__':unittest.main(verbosity=2)

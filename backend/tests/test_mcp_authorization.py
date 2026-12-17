import hashlib
import json
from pathlib import Path
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from genesis.api.app import create_app
from genesis.automation.mcp_dispatch import McpDispatch, McpError
from genesis.contracts.requests import ImageRequest, GeneratedArtifact
from PIL import Image


class McpAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.app = create_app(self.root, 'mcp-test-session')
        self.client = TestClient(self.app, headers={'X-Genesis-Token': 'mcp-test-session'})
        self.client.__enter__()
        self.project = self.app.state.projects.create('허용 프로젝트')
        self.other = self.app.state.projects.create('다른 프로젝트')
        self.grant = dict(installation_id='a'*24, grant_id='b'*32, projects=[self.project.id], rights=['read','write','generate','cancel'], features=['image'])
        self.computations = 0
        def image(request, emit, cancelled, workspace):
            self.computations += 1
            workspace.mkdir(parents=True, exist_ok=True)
            file = workspace/'fixture.png'
            Image.new('RGB', (256,256)).save(file)
            return [GeneratedArtifact(path=file, media_type='image/png')]
        self.app.state.jobs.services['image'] = image
        self.install_handlers()

    def install_handlers(self):
        def submit(args, grant, effect):
            request = ImageRequest(project_id=args['project_id'], **args['request'])
            with self.app.state.jobs.submission_context(submission_key=effect):
                job = self.app.state.jobs.submit('image', args['project_id'], request)
            if args.get('simulate_response_loss'):
                raise RuntimeError('fixture lost response after durable job admission')
            return dict(accepted=True, project_id=job.project_id, job_id=job.id, state=job.state)
        def recover(args, grant, effect):
            row = self.app.state.jobs.ledger.find(effect)
            if row:
                job = row['job']
                return dict(accepted=True, project_id=job['project_id'], job_id=job['id'], state=job['state'])
        self.app.state.mcp.register('genesis_submit', submit, recover=recover)

    def tearDown(self):
        self.client.__exit__(None,None,None)
        self.temp.cleanup()

    def call(self, args=None, grant=None, tool='genesis_submit'):
        args = args or dict(project_id=self.project.id, request_key='same-request', kind='image', request={'prompt':'CPU fixture','width':256,'height':256})
        grant = grant or self.grant
        identity=json.dumps([grant['installation_id'],grant['grant_id'],args.get('project_id','installation'),args.get('request_key')],separators=(',',':'))
        return dict(tool=tool,arguments=args,grant=grant,effect_key=hashlib.sha256(identity.encode()).hexdigest())

    def test_actual_app_manager_and_authenticated_route(self):
        self.assertEqual(type(self.app.state.jobs).__name__, 'CacheAwareJobs')
        self.assertIs(self.app.state.queue.jobs,self.app.state.jobs)
        self.assertEqual(TestClient(self.app).post('/_mcp/dispatch',json=self.call()).status_code,401)
        answer=self.client.post('/_mcp/dispatch',json=self.call())
        self.assertEqual(answer.status_code,200)
        self.assertTrue(answer.json()['data']['accepted'])

    def test_project_feature_and_client_authorization_are_rejected_before_effect(self):
        for changed in [{'project_id':self.other.id},{'authorization':{'effects':['generate']}},{'source':'gui'},{'clientInfo':{'name':'owner'}}]:
            call=self.call();call['arguments'].update(changed)
            with self.assertRaises(McpError):self.app.state.mcp.execute(call)
        call=self.call(grant={**self.grant,'features':['video']})
        with self.assertRaises(McpError):self.app.state.mcp.execute(call)
        self.assertEqual(self.computations,0)
        self.assertEqual(self.app.state.jobs.ledger.all(),[])

    def test_concurrent_same_key_has_one_admission_and_conflict_is_rejected(self):
        call=self.call()
        with ThreadPoolExecutor(max_workers=6) as pool:
            answers=list(pool.map(lambda _:self.app.state.mcp.execute(call),range(12)))
        self.assertEqual(len({row['job_id'] for row in answers}),1)
        job=self.app.state.jobs.wait_terminal(answers[0]['job_id'])
        self.assertEqual(job.state,'completed')
        self.assertEqual(self.computations,1)
        changed=self.call();changed['arguments']['request']['prompt']='different'
        with self.assertRaisesRegex(McpError,'REQUEST_CONFLICT'):self.app.state.mcp.execute(changed)

    def test_response_loss_reconnect_and_journal_restart_recover_same_actual_job(self):
        call=self.call();call['arguments']['simulate_response_loss']=True
        with self.assertRaises(RuntimeError):self.app.state.mcp.execute(call)
        ledger=self.app.state.jobs.ledger.all()
        self.assertEqual(len(ledger),1)
        first=ledger[0]['job']['id']
        self.app.state.jobs.wait_terminal(first)
        self.app.state.mcp=McpDispatch(self.app,self.root)
        self.install_handlers()
        answer=self.app.state.mcp.execute(call)
        self.assertEqual(answer['job_id'],first)
        self.assertEqual(self.app.state.mcp.execute(call)['job_id'],first)
        self.assertEqual(self.computations,1)

    def test_changed_connection_scope_does_not_reuse_another_connections_receipt(self):
        first=self.app.state.mcp.execute(self.call())
        self.app.state.jobs.wait_terminal(first['job_id'])
        second=self.app.state.mcp.execute(self.call(grant={**self.grant,'grant_id':'c'*32}))
        self.app.state.jobs.wait_terminal(second['job_id'])
        self.assertNotEqual(first['job_id'],second['job_id'])
        self.assertEqual(self.computations,2)

    def test_private_call_root_rejects_extra_fields(self):
        self.assertEqual(self.client.post('/_mcp/dispatch',json={**self.call(),'authorization':{'owner':True}}).status_code,422)


if __name__=='__main__':unittest.main()

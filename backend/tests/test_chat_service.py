import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import threading
import unittest
from fastapi.testclient import TestClient
from PIL import Image
from scope_fixtures import create_app, allow_scope
from genesis.chat.contracts import ChatAction, ChatSend
from genesis.chat.service import ChatService
from genesis.prompts.providers import ProviderError


class ChatServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.app=create_app(self.root,'fixture');self.client=TestClient(self.app);self.client.__enter__()
        self.headers={'X-Genesis-Token':'fixture'}
        self.pid=self.app.state.projects.create('대화').id;self.chat=self.app.state.chat

    def tearDown(self):self.client.__exit__(None,None,None);self.tmp.cleanup()

    def send(self,message,request_id):return self.chat.send(self.pid,ChatSend(message=message,request_id=request_id))

    def test_followup_history_actions_and_duplicate_request_survive_restart(self):
        seen=[]
        def runner(cfg,key,system,transcript,folder,execute):
            seen.append(transcript)
            if len(seen)==2:execute(ChatAction(name='add_item',arguments=json.dumps({'kind':'image','request':{'prompt':'red cup'}})))
            return '빨간 컵으로 진행합니다'
        self.chat.runner=runner
        self.send('컵은 빨간색','one');view=self.send('그걸 목록에 넣어','two')
        self.assertIn('컵은 빨간색',json.dumps(seen[-1],ensure_ascii=False));self.assertEqual(len(view.queue.items),1)
        self.assertEqual([m.role for m in view.conversation.messages],['user','assistant','user','action','assistant'])
        restored=ChatService(self.app.state.projects,self.app.state.queue,self.app.state.jobs,self.app.state.prompts,runner=runner,scope_checker=allow_scope)
        again=restored.send(self.pid,ChatSend(message='그걸 목록에 넣어',request_id='two'))
        self.assertEqual(len(seen),2);self.assertEqual(len(again.queue.items),1)
        self.assertEqual(list((self.root/'prompt-temp').iterdir()),[])

    def test_real_result_publish_context_and_input_link(self):
        def image(request,emit,cancelled,workspace):
            path=workspace/'cup.png';Image.new('RGB',(256,256),'red').save(path)
            return [SimpleNamespace(path=path,media_type='image/png',metadata={'width':256,'height':256})]
        self.app.state.jobs.services['image']=image
        def runner(cfg,key,system,transcript,folder,execute):
            execute(ChatAction(name='generate',arguments=json.dumps({'kind':'image','request':{'prompt':'cup','width':256,'height':256}})))
            return '생성을 시작했습니다'
        self.chat.runner=runner;view=self.send('컵 만들어','generate')
        jobid=json.loads(next(m.content for m in view.conversation.messages if m.role=='action'))['result']['submitted_job']
        job=self.app.state.jobs.wait_terminal(jobid);self.assertEqual(job.state,'completed')
        results=self.chat.actions.context(self.pid)['results'];self.assertEqual(results[0]['metadata']['width'],256)
        self.assertNotIn(str(self.root),json.dumps(self.chat.actions.context(self.pid)))
        linked=self.chat.actions.execute(self.pid,ChatAction(name='import_result',arguments=json.dumps({'result_id':results[0]['id']})))
        self.assertEqual(linked['reference'],'input:0');self.assertTrue(Path(self.app.state.projects.get(self.pid).results[0].path).exists())

    def test_bad_action_error_is_recorded_and_partial_success_remains(self):
        def runner(cfg,key,system,transcript,folder,execute):
            good=execute(ChatAction(name='add_item',arguments='{"kind":"image","request":{"prompt":"cup"}}'));self.assertTrue(good['ok'])
            bad=execute(ChatAction(name='generate',arguments='{"kind":"image","request":{"prompt":"cup","width":-1}}'));self.assertFalse(bad['ok'])
            raise ProviderError('연결 실패')
        self.chat.runner=runner;view=self.send('추가해','one')
        self.assertEqual(len(view.queue.items),1);self.assertEqual(view.conversation.messages[-1].role,'error');self.assertEqual(view.conversation.state,'idle')
        self.assertNotIn('-1',next(m.content for m in view.conversation.messages if m.role=='action' and not m.ok))

    def test_api_routes_auth_and_project_isolation(self):
        self.chat.runner=lambda *args:'대화 응답'
        path=f'/projects/{self.pid}/chat'
        self.assertEqual(self.client.get(path).status_code,401)
        response=self.client.post(path,headers=self.headers,json={'request_id':'req','message':'컵 프롬프트 작성해'})
        self.assertEqual(response.status_code,200);self.assertEqual(response.json()['conversation']['messages'][-1]['content'],'대화 응답')
        self.assertEqual(self.client.get(path,headers=self.headers).json()['conversation']['messages'][0]['content'],'컵 프롬프트 작성해')
        other=self.app.state.projects.create('별도').id;self.assertEqual(self.client.get(f'/projects/{other}/chat',headers=self.headers).json()['conversation']['messages'],[])
        self.assertEqual(self.client.post(path,headers=self.headers,json={'request_id':'req2','message':'x','provider':'other'}).status_code,422)

    def test_shared_connection_lock_rejects_simultaneous_requests(self):
        self.chat.prompts.lock.acquire()
        try:
            with self.assertRaises(ProviderError):self.send('x','one')
            self.assertEqual(self.chat.view(self.pid).conversation.messages,[])
        finally:self.chat.prompts.lock.release()

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from PIL import Image
from fastapi.testclient import TestClient
from scope_fixtures import create_app
from test_continuation import fixture, digest
from genesis.contracts.requests import GeneratedArtifact
from genesis.chat.contracts import AgentReply, ChatSend
from genesis.video.continuation import ContinuationService


class ContinuationAgentTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.root=Path(self.tmp.name)
        self.app=create_app(self.root/'data','owned-continuation')
        self.client=TestClient(self.app);self.headers={'X-Genesis-Token':'owned-continuation'}
        self.pid=self.app.state.projects.create('continuation').id
        self.source=self.app.state.results.publish(self.pid,'a'*32,[GeneratedArtifact(
            path=fixture(self.root,'source'),media_type='video/mp4')])[0]
        self.calls=[];self.requests=[];self.frame_channel=0
        def generate(request,emit,cancelled,folder):
            self.requests.append(request)
            return [GeneratedArtifact(path=fixture(folder,'segment','blue'),media_type='video/mp4')]
        self.app.state.jobs.services['video']=ContinuationService(self.app.state.projects,generate).generate
        self.app.state.prompts.invoke=self.invoke

    def tearDown(self):
        self.app.state.queue.shutdown();self.app.state.jobs.shutdown();self.tmp.cleanup()

    def invoke(self,cfg,key,system,text,folder,**kwargs):
        context=json.loads(text);images=kwargs.get('images',[])
        self.calls.append((system,context,images))
        self.assertEqual(len(images),1)
        with Image.open(images[0]['path']) as image:
            self.assertEqual(image.size,(256,256))
            self.assertGreater(image.convert('RGB').getpixel((5,5))[self.frame_channel],200)
        return json.dumps({'prompt':'[SHOT] Continue this exact scene.\n[CAMERA] '+context['instruction'],
                           'negative_prompt':'cuts, new people, changed architecture'})

    def send(self,message='1',request_id='request',source=None,mode='shortcut'):
        return self.client.post(f'/projects/{self.pid}/chat',headers=self.headers,json={
            'request_id':request_id,'message':message,'generation_kind':'video',
            'continuation':{'source_result_id':source or self.source.id,'mode':mode,'duration_seconds':1}})

    def job(self,response):
        self.assertEqual(response.status_code,200,response.text)
        request_id=json.loads(response.request.content)['request_id']
        messages=[m for m in response.json()['conversation']['messages'] if m['turn_id']==request_id]
        actions=[json.loads(m['content']) for m in messages if m.get('action')=='continue_video' and m.get('ok')]
        self.assertTrue(actions,messages)
        return self.app.state.jobs.wait_terminal(actions[-1]['result']['submitted_job'])

    def test_agent_request_writes_prompts_and_submits_exact_selected_source(self):
        response=self.send('천천히 멈추면서 건물은 계속 보여줘.',mode='agent')
        job=self.job(response);self.assertEqual(job.state,'completed',job.error)
        self.assertIn('천천히 멈추면서',self.calls[0][1]['instruction'])
        self.assertEqual(self.requests[0].negative_prompt,'cuts, new people, changed architecture')
        blocks=[m['prompt_blocks'] for m in response.json()['conversation']['messages'] if m.get('prompt_blocks')]
        self.assertTrue(blocks)
        saved=self.app.state.projects.get(self.pid)
        self.assertEqual(len(saved.results),2)
        self.assertEqual(saved.results[-1].metadata['continuation']['source_result_id'],self.source.id)
        self.assertEqual(digest(self.source.path),self.source.sha256)

    def test_shortcuts_keep_original_for_three_branches_and_can_extend_a_branch(self):
        for number,word in [('1','forward'),('2','stop'),('3','look')]:
            self.assertEqual(self.job(self.send(number,request_id=number)).state,'completed')
            self.assertIn(word,self.calls[-1][1]['instruction'].lower())
        project=self.app.state.projects.get(self.pid)
        self.assertEqual(len(project.results),4)
        self.assertEqual([r.metadata['continuation']['source_result_id'] for r in project.results[1:]],
                         [self.source.id]*3)
        self.assertEqual(len({r.seed for r in self.requests}),3)
        branch=project.results[-1]
        self.frame_channel=2
        self.assertEqual(self.job(self.send('1',request_id='branch',source=branch.id)).state,'completed')
        self.assertEqual(self.app.state.projects.get(self.pid).results[-1].metadata['continuation']['source_result_id'],branch.id)
        self.assertEqual(digest(self.source.path),self.source.sha256)

    def test_same_request_id_replay_does_not_generate_twice(self):
        self.job(self.send());count=len(self.app.state.jobs.jobs)
        self.send();self.assertEqual(len(self.app.state.jobs.jobs),count)
        self.assertEqual(len(self.calls),1)

    def test_stop_after_admission_still_completes_receipt_and_replay_is_idempotent(self):
        submit=self.app.state.jobs.submit
        def stop_after(*args,**kwargs):
            job=submit(*args,**kwargs)
            self.app.state.chat.stop(self.pid,'request')
            return job
        self.app.state.jobs.submit=stop_after
        response=self.send();self.job(response)
        self.assertEqual(response.json()['conversation']['state'],'idle')
        self.assertIn('request',response.json()['conversation']['completed_turns'])
        self.send();self.assertEqual(len(self.app.state.jobs.jobs),1)

    def test_stop_during_final_source_check_never_admits_generation(self):
        from unittest.mock import patch
        from genesis.chat import continuation
        resolve=continuation.resolve_source;count=[]
        def stop_before(*args):
            result=resolve(*args);count.append(1)
            if len(count)==2:self.app.state.chat.stop(self.pid,'request')
            return result
        with patch.object(continuation,'resolve_source',stop_before):response=self.send()
        self.assertEqual(response.json()['conversation']['state'],'interrupted')
        self.assertEqual(self.app.state.jobs.jobs,{})

    def test_source_must_belong_to_project_and_shortcut_must_be_exact(self):
        for index,(source,message) in enumerate([('missing','1'),(self.source.id,'12'),(self.source.id,'1번')]):
            response=self.send(message,request_id=f'bad-{index}',source=source)
            self.assertEqual(response.status_code,200,response.text)
            self.assertFalse(response.json().get('active_job'))
        self.assertEqual(self.calls,[]);self.assertEqual(self.app.state.jobs.jobs,{})

    def test_invalid_prompt_and_replaced_original_never_submit(self):
        self.app.state.prompts.invoke=lambda *a,**kw:'{"prompt":"","negative_prompt":""}'
        response=self.send();self.assertEqual(response.status_code,200)
        self.assertEqual(self.app.state.jobs.jobs,{})
        def replace(*a,**kw):
            Path(self.source.path).write_bytes(b'replaced')
            return '{"prompt":"Continue.","negative_prompt":"cuts"}'
        self.app.state.prompts.invoke=replace
        response=self.send(request_id='replace');self.assertEqual(response.status_code,200)
        self.assertEqual(self.app.state.jobs.jobs,{})

    def test_stop_during_agent_writing_never_admits_generation(self):
        entered=threading.Event();release=threading.Event();responses=[]
        def waiting(*a,**kw):
            entered.set();release.wait(8)
            return '{"prompt":"Continue.","negative_prompt":"cuts"}'
        self.app.state.prompts.invoke=waiting
        thread=threading.Thread(target=lambda:responses.append(self.send()),daemon=True);thread.start()
        self.assertTrue(entered.wait(5));self.app.state.chat.stop(self.pid,'request')
        thread.join(5);release.set();thread.join(5)
        self.assertTrue(responses)
        self.assertEqual(responses[0].json()['conversation']['state'],'interrupted')
        self.assertEqual(self.app.state.jobs.jobs,{})

    def test_number_without_selected_context_remains_normal_chat(self):
        self.app.state.chat.runner=lambda *a,**kw:AgentReply(reply='숫자를 확인했습니다.',actions=[])
        value=self.app.state.chat.send(self.pid,ChatSend(request_id='ordinary',message='1',generation_kind='video'))
        self.assertEqual(value.conversation.messages[-1].role,'assistant')
        self.assertEqual(self.calls,[]);self.assertEqual(self.app.state.jobs.jobs,{})

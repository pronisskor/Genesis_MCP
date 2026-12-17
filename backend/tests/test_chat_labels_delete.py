import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from fastapi.testclient import TestClient
from scope_fixtures import create_app, allow_scope
from genesis.chat.contracts import AgentReply, ChatSend, Conversation, MemoryCheckpoint
from genesis.chat.memory import fingerprint
from genesis.chat.service import ChatService
from genesis.prompts.contracts import ConnectionInput
from genesis.chat.provider import run


class LabelsDeleteTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.root=Path(self.tmp.name)
        self.app=create_app(self.root/'app','fixture');self.client=TestClient(self.app);self.client.__enter__()
        self.headers={'X-Genesis-Token':'fixture'};self.pid=self.app.state.projects.create('삭제 시험').id

    def tearDown(self):
        self.client.__exit__(None,None,None);self.tmp.cleanup()

    def test_reply_targets_follow_answer_not_tab_and_survive_model_change_restart(self):
        from genesis.chat.targets import CURRENT_MODELS
        chat=self.app.state.chat;seen=[]
        def runner(cfg,key,system,transcript,folder,execute):
            seen.append(transcript)
            return AgentReply(reply='Detailed image prompt',actions=[],prompt_kinds=['image'])
        chat.runner=runner
        value=chat.send(self.pid,ChatSend(request_id='one',message='사진 작성',generation_kind='video'))
        target=value.conversation.messages[-1].generation_targets[0]
        self.assertEqual(target.kind,'image');self.assertEqual(target.model_id,'z-image-turbo');self.assertEqual(target.model_label,'Z-Image')
        self.assertEqual(seen[-1][-1]['content']['active_generation_kind'],'video')
        restored=ChatService(self.app.state.projects,self.app.state.queue,self.app.state.jobs,self.app.state.prompts,runner=runner,scope_checker=allow_scope)
        self.assertEqual(restored.view(self.pid).conversation.messages[-1].generation_targets[0],target)
        original=CURRENT_MODELS['image']
        try:
            CURRENT_MODELS['image']={'model_id':'future-image','model_label':'Future'}
            next_view=restored.send(self.pid,ChatSend(request_id='two',message='새 사진'))
            self.assertEqual(next_view.conversation.messages[1].generation_targets[0],target)
            self.assertEqual(next_view.conversation.messages[-1].generation_targets[0].model_id,'future-image')
        finally:CURRENT_MODELS['image']=original

    def test_mixed_reply_and_general_reply_are_distinct(self):
        chat=self.app.state.chat
        chat.runner=lambda *a:AgentReply(reply='Image and video prompts',actions=[],prompt_kinds=['image','video'])
        value=chat.send(self.pid,ChatSend(request_id='one',message='둘 다 작성'))
        self.assertEqual([t.kind for t in value.conversation.messages[-1].generation_targets],['image','video'])
        chat.runner=lambda *a:AgentReply(reply='안녕하세요',actions=[],prompt_kinds=[])
        self.assertEqual(chat.send(self.pid,ChatSend(request_id='two',message='인사')).conversation.messages[-1].generation_targets,[])

    def test_api_and_cli_metadata_share_final_contract(self):
        answer={'reply':'A red cup photo','actions':[],'prompt_kinds':['image']}
        cfg=ConnectionInput(provider='codex')
        reply=run(cfg,None,'rules',[],'.',lambda a:None,cli=lambda *a,**kw:json.dumps(answer))
        self.assertEqual(reply.prompt_kinds,['image'])
        fixtures={
            'openai':{'output':[{'content':[{'type':'output_text','text':json.dumps(answer)}]}]},
            'claude':{'content':[{'type':'text','text':json.dumps(answer)}]},
            'gemini':{'candidates':[{'content':{'parts':[{'text':json.dumps(answer)}]},'finishReason':'STOP'}]},
        }
        for provider,data in fixtures.items():
            value=run(ConnectionInput(mode='api',provider=provider,model='fixture'), 'fixture','rules',[],'.',lambda a:None,http=lambda *a:data)
            self.assertEqual(value.prompt_kinds,['image']);self.assertEqual(value.reply,answer['reply'])

    def test_old_memory_fingerprint_and_messages_remain_compatible(self):
        legacy={'id':'old','turn_id':'old','role':'assistant','content':'old answer','created_at':'fixture','provider':'codex','action':None,'ok':None,'arguments':None}
        original_hash=hashlib.sha256(json.dumps([legacy],ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
        value=Conversation.model_validate({'project_id':self.pid,'messages':[legacy]})
        self.assertEqual(value.messages[0].generation_targets,[]);self.assertEqual(fingerprint(value.messages),original_hash)

    def test_delete_removes_owned_session_memory_queue_files_and_caches_only(self):
        state=self.app.state;other=state.projects.create('보존')
        external=self.root/'original.png';external.write_bytes(b'user original');saved=state.projects.import_input(self.pid,external)
        folder=state.projects.directory(self.pid);(folder/'results').mkdir();(folder/'results'/'fixture.png').write_bytes(b'owned result')
        c=state.chat.store.get(self.pid);c.memory=MemoryCheckpoint(summary='saved memory',through_id='x',source_hash='x');state.chat.store.append(c,'user','owned chat')
        q=state.queue.store.get(self.pid);state.queue.store.save(q)
        before=(state.projects.directory(other.id)/'project.json').read_bytes()
        route='/projects/'+self.pid
        self.assertEqual(self.client.delete(route).status_code,401)
        response=self.client.delete(route,headers=self.headers);self.assertEqual(response.status_code,200)
        self.assertFalse(folder.exists());self.assertFalse(Path(saved).exists());self.assertTrue(external.exists())
        self.assertNotIn(self.pid,state.chat.store.cache);self.assertNotIn(self.pid,state.queue.store.cache)
        self.assertEqual((state.projects.directory(other.id)/'project.json').read_bytes(),before)
        for suffix in ['', '/chat','/queue']:
            self.assertEqual(self.client.get(route+suffix,headers=self.headers).status_code,404)
        self.assertEqual(self.client.delete(route,headers=self.headers).status_code,404)

    def test_delete_blocks_chat_and_generation_reservations(self):
        state=self.app.state;route='/projects/'+self.pid
        state.prompts.lock.acquire()
        try:self.assertEqual(self.client.delete(route,headers=self.headers).status_code,409)
        finally:state.prompts.lock.release()
        state.jobs.reserve_sequence(self.pid)
        try:self.assertEqual(self.client.delete(route,headers=self.headers).status_code,409)
        finally:state.jobs.release_sequence(self.pid)
        self.assertTrue(state.projects.directory(self.pid).is_dir())

    def test_delete_rejects_invalid_and_redirected_paths(self):
        state=self.app.state
        for value in ['..','../outside','bad/id']:
            with self.assertRaises(ValueError):state.projects.delete(value)
        original=state.projects.directory(self.pid)
        moved=self.root/'outside';original.rename(moved)
        try:original.symlink_to(moved,target_is_directory=True)
        except OSError:
            import os,subprocess
            result=subprocess.run([os.environ['COMSPEC'],'/d','/c','mklink','/J',str(original),str(moved)],capture_output=True)
            self.assertEqual(result.returncode,0)
        with self.assertRaises(ValueError):state.projects.delete(self.pid)
        self.assertTrue((moved/'project.json').exists())
        if original.is_symlink():original.unlink()
        else:
            import os
            os.rmdir(original)

    def test_running_job_is_preserved_then_terminal_job_is_forgotten_on_delete(self):
        import threading
        started=threading.Event();release=threading.Event();state=self.app.state
        def service(*args):started.set();release.wait(5);return []
        state.jobs.services['image']=service
        job=state.jobs.submit('image',self.pid,None)
        try:
            self.assertTrue(started.wait(2))
            self.assertEqual(self.client.delete('/projects/'+self.pid,headers=self.headers).status_code,409)
            self.assertFalse(state.jobs.cancels[job.id].is_set());self.assertTrue(state.projects.directory(self.pid).exists())
        finally:release.set()
        state.jobs.wait_terminal(job.id)
        self.assertEqual(self.client.delete('/projects/'+self.pid,headers=self.headers).status_code,200)
        self.assertEqual(self.client.get('/jobs/'+job.id,headers=self.headers).status_code,404)
        self.assertFalse(any(record['job']['project_id']==self.pid for record in state.jobs.ledger.all()))

    def test_bad_api_metadata_cannot_claim_an_unhandled_operation(self):
        from genesis.chat.provider import final_reply
        from genesis.prompts.providers import ProviderError
        for text in ['{"reply":"x","actions":[],"prompt_kinds":["audio"]}',
                     '{"reply":"x","actions":[{"name":"start_queue","arguments":"{}"}],"prompt_kinds":[]}']:
            with self.assertRaises(ProviderError):final_reply(text)
        self.assertEqual(final_reply('ordinary legacy answer').prompt_kinds,[])

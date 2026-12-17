import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from PIL import Image

from scope_fixtures import create_app, allow_scope
from genesis.chat.contracts import AgentReply, ChatAction, ChatSend
from genesis.chat.provider import run
from genesis.prompts.contracts import ConnectionInput

IMAGE={'kind':'image','title':'새 장면','text':'  A Korean outdoor wedding.\n\nSoft sunlight.  '}
VIDEO={'kind':'video','title':'인사','text':'Locked camera. She says "안녕하세요." No music.'}


class ExecutionIntentTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.app=create_app(Path(self.tmp.name),'fixture')
        self.pid=self.app.state.projects.create('작성과 실행').id;self.chat=self.app.state.chat
        def image(request,emit,cancelled,workspace):
            path=workspace/'cup.png';Image.new('RGB',(256,256),'red').save(path)
            return [SimpleNamespace(path=path,media_type='image/png',metadata={'width':256,'height':256})]
        self.app.state.jobs.services['image']=image

    def tearDown(self):
        self.app.state.queue.shutdown();self.app.state.jobs.shutdown();self.tmp.cleanup()

    def send(self,text,rid='one'):
        return self.chat.send(self.pid,ChatSend(message=text,request_id=rid,generation_kind='image'))

    def test_scene_only_cannot_submit_even_if_model_calls_generate_or_queue(self):
        outcomes=[]
        def runner(cfg,key,system,transcript,folder,execute):
            for name,args in [('generate',{'kind':'image','request':{'prompt':'wrong','width':256,'height':256}}),('start_queue',{})]:
                outcomes.append(execute(ChatAction(name=name,arguments=json.dumps(args))))
            return AgentReply(reply='작성했습니다.',actions=[],prompt_blocks=[IMAGE])
        self.chat.runner=runner
        view=self.send('이번에는 한국의 야외 결혼식 장면')
        self.assertTrue(all(not x['ok'] for x in outcomes))
        self.assertEqual(len(self.app.state.jobs.jobs),0)
        self.assertEqual(view.project.requests.get('image'),None)
        self.assertEqual(view.queue.state,'idle')
        self.assertTrue(all(m.ok is False for m in view.conversation.messages if m.action in {'generate','start_queue'}))

    def test_writing_turn_does_not_advertise_job_operations_and_keeps_latest_request_explicit(self):
        seen=[]
        def runner(cfg,key,system,transcript,folder,execute):
            context=next(e['content'] for e in reversed(transcript) if e['role']=='context')
            seen.append((system,context))
            return AgentReply(reply='작성',actions=[],prompt_blocks=[IMAGE])
        self.chat.runner=runner;view=self.send('이번에는 야외 결혼식 장면')
        self.assertEqual(view.conversation.messages[-1].role,'assistant')
        self.assertEqual(seen[0][1].get('latest_user_message'),'이번에는 야외 결혼식 장면')
        self.assertNotIn('set_draft/add_item/generate',seen[0][0])
        self.assertNotIn('start_queue {} starts',seen[0][0])

    def test_complete_blocks_stay_in_chat_preserving_settings_and_photos(self):
        photo=Path(self.tmp.name)/'original.png';Image.new('RGB',(32,32),'blue').save(photo)
        imported=self.app.state.projects.import_input(self.pid,photo)
        self.chat.actions.execute(self.pid,ChatAction(name='set_draft',arguments=json.dumps({'kind':'image','request':{'prompt':'old','width':640,'height':480,'seed':777,'num_images':2}})))
        self.chat.actions.execute(self.pid,ChatAction(name='set_draft',arguments=json.dumps({'kind':'video','request':{'prompt':'old video','duration_seconds':8,'start_image_path':'input:0','end_image_path':'input:0'}})))
        before=self.app.state.projects.get(self.pid).model_dump()['requests']
        blocks=[IMAGE,{**IMAGE,'title':'두 번째','text':'Second image.'},VIDEO]
        self.chat.runner=lambda *a:AgentReply(reply='세 장면을 작성했습니다.',actions=[],prompt_blocks=blocks)
        view=self.send('이미지 두 개와 영상 하나의 프롬프트를 작성해')
        self.assertEqual(view.project.requests,before)
        self.assertEqual(view.project.requests['video']['start_image_path'],imported)
        self.assertEqual([b.model_dump() for b in view.conversation.messages[-1].prompt_blocks],blocks)
        from genesis.chat.service import ChatService
        restored=ChatService(self.app.state.projects,self.app.state.queue,self.app.state.jobs,self.app.state.prompts,scope_checker=allow_scope)
        self.assertEqual(restored.view(self.pid).project.requests,view.project.requests)
        self.assertEqual(len(self.app.state.jobs.jobs),0)

    def test_past_generate_does_not_authorize_next_scene_and_duplicate_stays_single(self):
        outcomes=[]
        def runner(cfg,key,system,transcript,folder,execute):
            outcomes.append(execute(ChatAction(name='generate',arguments='{"kind":"image","request":{"prompt":"cup","width":256,"height":256}}')))
            return AgentReply(reply='결과',actions=[],prompt_blocks=[IMAGE])
        self.chat.runner=runner
        self.send('컵 이미지 생성해','past')
        job_id=outcomes[-1]['result']['submitted_job'];self.app.state.jobs.wait_terminal(job_id)
        first=self.send('이번에는 한국의 야외 결혼식 장면','next')
        again=self.send('이번에는 한국의 야외 결혼식 장면','next')
        self.assertFalse(outcomes[-1]['ok']);self.assertEqual(len(outcomes),2)
        self.assertEqual(len(self.app.state.jobs.jobs),1)
        self.assertEqual(first.conversation.messages,again.conversation.messages)

    def test_active_generation_keeps_job_and_draft_but_preserves_written_block(self):
        entered=Event();release=Event()
        def image(*args):entered.set();release.wait(5);return []
        self.app.state.jobs.services['image']=image
        self.chat.runner=lambda *a:AgentReply(reply='새 프롬프트',actions=[],prompt_blocks=[IMAGE])
        body=self.chat.actions.entry(self.pid,{'kind':'image','request':{'prompt':'running','width':256,'height':256}})
        job=self.app.state.jobs.submit('image',self.pid,body.request,on_reserved=lambda:self.app.state.projects.save_request(self.pid,'image',body.request.model_dump(mode='json')))
        try:
            self.assertTrue(entered.wait(2));view=self.send('야외 결혼식 프롬프트 작성')
            self.assertEqual(view.active_job.id,job.id)
            self.assertEqual(view.project.requests['image']['prompt'],'running')
            self.assertEqual(view.conversation.messages[-1].prompt_blocks[0].text,IMAGE['text'])
        finally:release.set();self.app.state.jobs.wait_terminal(job.id)

    def test_explicit_keep_input_and_ordinary_chat_do_not_overwrite_draft(self):
        self.chat.actions.execute(self.pid,ChatAction(name='set_draft',arguments='{"kind":"image","request":{"prompt":"keep"}}'))
        self.chat.runner=lambda *a:AgentReply(reply='별도로 작성',actions=[],prompt_blocks=[IMAGE])
        view=self.send('입력칸은 바꾸지 말고 프롬프트만 보여줘')
        self.assertEqual(view.project.requests['image']['prompt'],'keep')
        self.chat.runner=lambda *a:AgentReply(reply='안녕하세요',actions=[])
        self.assertEqual(self.send('안녕','two').project.requests['image']['prompt'],'keep')

    def test_latest_explicit_queue_execution_still_runs_mixed_cpu_items(self):
        import time
        # CPU dispatcher fixture, not a video quality/encoding test.
        self.app.state.jobs.services['video']=self.app.state.jobs.services['image']
        for kind in ['image','video','image']:
            self.chat.actions.execute(self.pid,ChatAction(name='add_item',arguments=json.dumps({'kind':kind,'request':{'prompt':'cup'}})))
        outcomes=[]
        def runner(cfg,key,system,transcript,folder,execute):
            outcomes.append(execute(ChatAction(name='start_queue',arguments='{}')))
            return AgentReply(reply='목록 실행',actions=[])
        self.chat.runner=runner;self.send('이미지와 영상 대기열 실행해')
        self.assertTrue(outcomes[0]['ok'])
        for _ in range(100):
            if not self.app.state.queue.active_project:break
            time.sleep(.02)
        self.assertEqual(len(self.app.state.jobs.jobs),3)
        self.assertEqual([j.kind for j in self.app.state.jobs.jobs.values()],['image','video','image'])
        self.assertTrue(all(j.state=='completed' for j in self.app.state.jobs.jobs.values()))

    def test_current_intent_is_conservative_about_writing_quotes_questions_future_and_negation(self):
        from genesis.chat.intent import allowed_actions
        denied=['이번에는 한국의 야외 결혼식 장면','이미지 프롬프트 생성해','영상 프롬프트 만들어줘','프롬프트만 작성해','이미지 생성해도 돼?','이미지를 생성하지 마','이미지 생성해. 아니 생성하지 마','Generate an image. Do not generate it','나중에 이미지 생성해','검토가 끝나면 이미지 생성해','그가 "이미지 생성해"라고 말했다','예시: 이미지 생성해','Do not generate an image','Can you generate an image?','Generate an image later','Write a prompt to generate an image']
        for text in denied:
            with self.subTest(text=text):self.assertNotIn('generate',allowed_actions(text))
        accepted=['컵 만들어','컵 이미지 생성','이 프롬프트로 이미지 생성해','이제 생성해','영상 만들어줘','프롬프트 작성하고 이미지 생성해','Generate an image of a cup','Make a video of the city']
        for text in accepted:
            with self.subTest(text=text):self.assertIn('generate',allowed_actions(text))
        self.assertIn('start_queue',allowed_actions('대기열 실행해'))
        self.assertNotIn('start_queue',allowed_actions('목록 실행 방법 알려줘'))
        self.assertNotIn('start_queue',allowed_actions('대기열 실행하지 마'))

    def test_generation_prompt_is_still_writing_not_media_execution(self):
        from genesis.chat.intent import allowed_actions
        for text in ['영상 생성 프롬프트 만들어줘','이미지 생성용 프롬프트 생성해','Generate an image prompt of a cup','Generate a video prompt']:
            with self.subTest(text=text):self.assertNotIn('generate',allowed_actions(text))
        for text in ['Generate an image using this prompt','프롬프트 작성하고 이미지 생성해']:
            with self.subTest(text=text):self.assertIn('generate',allowed_actions(text))

    def test_explicit_generation_start_and_progress_preserve_current_authority(self):
        from genesis.chat.intent import allowed_actions
        for text in [
            '그럼 이제 파리 이미지 2번과 2번 프롬프트로 영상 생성 시작해.',
            '영상 생성을 시작해 주세요', '이 이미지로 영상 생성 진행해',
            '영상 생성을 진행해줘', '프롬프트 작성하고 영상 생성 시작해',
            '이미지 생성하고 목록에 추가해',
        ]:
            with self.subTest(text=text):self.assertIn('generate',allowed_actions(text))

    def test_generation_and_queue_prohibitions_bind_to_the_named_operation(self):
        from genesis.chat.intent import allowed_actions
        cases=[
            ('영상 생성해. 프롬프트는 변경하지 마', {'generate'}),
            ('영상 생성해, 프롬프트는 바꾸지 마', {'generate'}),
            ('대기열 실행해. 목록은 삭제하지 마', {'start_queue'}),
            ('대기열 실행해. 목록 생성하지 마', {'start_queue'}),
            ('대기열 실행해. 입력은 바꾸지 마', {'start_queue'}),
            ('이미지 생성해. 대기열 실행하지 마', {'generate'}),
            ('이미지는 생성하지 말고 영상 생성해', {'generate'}),
            ('영상 생성해. 이미지 생성하지 마', {'generate'}),
            ('영상 생성해. 이 프롬프트로 영상 생성하지 마', set()),
            ('이미지 생성해. 대기열 실행해. Do not generate it', {'start_queue'}),
            ('영상 생성해. 생성하지 마', set()),
            ('대기열 실행해. 대기열 실행하지 마', set()),
        ]
        for text,wanted in cases:
            with self.subTest(text=text):
                self.assertEqual(set(allowed_actions(text))&{'generate','start_queue'},wanted)

    def test_later_withdrawal_removes_the_current_execution_request(self):
        from genesis.chat.intent import allowed_actions
        for text in ['이미지 생성해. 아니, 취소할게',
                     '영상 생성 시작해. 생성 요청은 철회할게',
                     '대기열 실행해. 목록 실행 요청은 취소할게',
                     'Generate an image. Cancel that request',
                     'Start the queue. Withdraw that request']:
            with self.subTest(text=text):
                self.assertFalse(set(allowed_actions(text))&{'generate','start_queue'})

    def test_current_save_command_cannot_revive_ineligible_execution_clauses(self):
        from genesis.chat.intent import allowed_actions
        current='이 결과는 "D:\\Actual"에 저장해'
        for prefix in [
            '나중에 영상 생성해서 "D:\\Later"에 저장해',
            '예시: 영상 생성해서 "D:\\Example"에 저장해',
            '준비되면 영상 생성해서 "D:\\Later"에 저장해',
            '나중에 대기열 실행하고 "D:\\Later"에 저장해',
            '예시: 목록 실행하고 "D:\\Example"에 저장해',
        ]:
            with self.subTest(prefix=prefix):
                actions=set(allowed_actions(prefix+'. '+current))
                self.assertIn('save_results',actions)
                self.assertFalse(actions&{'generate','start_queue'})
        self.assertIn('generate',allowed_actions('영상 생성해서 "D:\\Actual"에 저장해'))
        self.assertIn('start_queue',allowed_actions('목록 실행하고 "D:\\Actual"에 저장해'))

    def test_semantic_actions_do_not_authorize_writing_quotes_or_delayed_jobs(self):
        from genesis.chat.intent import allowed_actions
        for text in ['영상 생성 시작 프롬프트를 작성해',
                     '영상 생성 시작해도 돼?', '나중에 영상 생성 시작해',
                     '준비되면 영상 생성 시작해', '예시: 영상 생성 시작해',
                     '"영상 생성 시작해"라는 대사를 넣어 프롬프트 써줘',
                     '프롬프트를 작성해. 사진을 첨부했어',
                     '파리 이미지 폴더 만들어줘']:
            with self.subTest(text=text):
                self.assertFalse(set(allowed_actions(text,['generate','start_queue']))&{'generate','start_queue'})

    def test_user_generation_start_is_available_in_schema_and_submits_once(self):
        # Exercise the real chat/schema/dispatcher path with the CPU media fixture.
        self.app.state.jobs.services['video']=self.app.state.jobs.services['image']
        schemas=[]
        submitted=[]
        def cli(cfg,key,instruction,text,folder,**kwargs):
            schemas.append(kwargs['schema'])
            if len(schemas)==1:
                return AgentReply(reply='',actions=[ChatAction(name='generate',arguments=json.dumps({
                    'kind':'video','request':{'prompt':'Paris scene two.'}}))]).model_dump_json()
            return AgentReply(reply='접수했습니다.',actions=[]).model_dump_json()
        def runner(cfg,key,guide,transcript,folder,execute):
            def record(action):
                result=execute(action)
                if result.get('ok') and action.name=='generate':submitted.append(result['result']['submitted_job'])
                return result
            return run(ConnectionInput(provider='antigravity'),None,guide,transcript,folder,record,cli=cli)
        self.chat.runner=runner
        text='그럼 이제 파리 이미지 2번과 2번 프롬프트로 영상 생성 시작해.'
        self.send(text,'actual-start')
        self.send(text,'actual-start')
        self.assertIn('generate',schemas[0]['$defs']['ChatAction']['properties']['name']['enum'])
        self.assertEqual(len(submitted),1)
        self.assertEqual(len(self.app.state.jobs.jobs),1)
        self.assertEqual(self.app.state.jobs.wait_terminal(submitted[0]).state,'completed')

    def test_model_cannot_change_the_current_authorized_generation_kind(self):
        self.app.state.jobs.services['video']=self.app.state.jobs.services['image']
        self.app.state.jobs.services['upscale']=self.app.state.jobs.services['image']
        photo=Path(self.tmp.name)/'owned.png';Image.new('RGB',(256,256),'blue').save(photo)
        self.app.state.projects.import_input(self.pid,photo)
        cases=[
            ('이미지는 생성하지 말고 영상 생성해','image'),
            ('영상은 생성하지 말고 이미지 생성해','video'),
            ('영상 생성해. 업스케일하지 마','upscale'),
            ('이 사진을 업스케일해줘','image'),
            ('이 사진을 업스케일해줘','video'),
            ('이제 생성해. 이미지 생성하지 마','image'),
        ]
        for n,(text,kind) in enumerate(cases):
            with self.subTest(text=text,malicious_kind=kind):
                outcomes=[]
                before=self.app.state.projects.get(self.pid).model_dump()
                jobs_before=len(self.app.state.jobs.jobs)
                raw={'operation':'image','source_id':'input:0','scale':2} if kind=='upscale' else {'prompt':'Unrequested media.'}
                def runner(cfg,key,guide,transcript,folder,execute):
                    outcomes.append(execute(ChatAction(name='generate',arguments=json.dumps({'kind':kind,'request':raw}))))
                    return AgentReply(reply='요청한 종류만 처리합니다.',actions=[])
                self.chat.runner=runner
                self.send(text,'wrong-kind-'+str(n))
                if outcomes[0].get('ok'):
                    self.app.state.jobs.wait_terminal(outcomes[0]['result']['submitted_job'])
                self.assertFalse(outcomes[0]['ok'])
                self.assertEqual(len(self.app.state.jobs.jobs),jobs_before)
                self.assertEqual(self.app.state.projects.get(self.pid).model_dump(),before)

    def test_queue_start_refuses_forbidden_pending_kinds_without_changing_items(self):
        self.app.state.jobs.services['video']=self.app.state.jobs.services['image']
        self.app.state.jobs.services['upscale']=self.app.state.jobs.services['image']
        photo=Path(self.tmp.name)/'queue-owned.png';Image.new('RGB',(256,256),'blue').save(photo)
        cases=[('영상 생성하지 마. 대기열 실행해','video',False),
               ('이미지 생성하지 마. 대기열 실행해','image',False),
               ('업스케일하지 마. 대기열 실행해','upscale',False),
               ('영상 생성하지 마. 대기열 실행해','image',True)]
        for n,(text,kind,accepted) in enumerate(cases):
            with self.subTest(text=text,queued_kind=kind):
                self.pid=self.app.state.projects.create('queue target '+str(n)).id
                self.app.state.projects.import_input(self.pid,photo)
                raw={'operation':'image','source_id':'input:0','scale':2} if kind=='upscale' else {'prompt':'Existing queued media.'}
                self.chat.actions.execute(self.pid,ChatAction(name='add_item',arguments=json.dumps({'kind':kind,'request':raw})))
                before=self.app.state.queue.get(self.pid).model_dump();jobs_before=len(self.app.state.jobs.jobs)
                outcomes=[]
                def runner(cfg,key,guide,transcript,folder,execute):
                    outcomes.append(execute(ChatAction(name='start_queue',arguments='{}')))
                    return AgentReply(reply='목록 실행 범위를 확인했습니다.',actions=[])
                self.chat.runner=runner;self.send(text,'queue-target-'+str(n))
                if outcomes[0].get('ok'):self.app.state.queue.thread.join(3)
                self.assertEqual(outcomes[0]['ok'],accepted)
                if not accepted:
                    self.assertEqual(self.app.state.queue.get(self.pid).model_dump(),before)
                    self.assertEqual(len(self.app.state.jobs.jobs),jobs_before)

    def test_empty_antigravity_reply_has_one_format_retry_not_an_unbounded_loop(self):
        from unittest.mock import Mock
        from genesis.prompts.providers import ProviderError
        cfg=ConnectionInput(provider='antigravity')
        error=ProviderError('프롬프트 응답이 비어 있거나 올바르지 않습니다.')
        raw=AgentReply(reply='작성',actions=[],prompt_blocks=[IMAGE]).model_dump_json()
        cli=Mock(side_effect=[error,raw])
        result=run(cfg,None,'rules',[],'.',lambda a:None,cli=cli)
        self.assertEqual(result.prompt_blocks[0].text,IMAGE['text']);self.assertEqual(cli.call_count,2)
        cli=Mock(side_effect=error)
        with self.assertRaises(ProviderError):run(cfg,None,'rules',[],'.',lambda a:None,cli=cli)
        self.assertEqual(cli.call_count,2)

    def test_cli_and_native_api_schemas_exclude_unauthorized_execution(self):
        from genesis.chat.intent import allowed_actions
        transcript=[{'role':'context','content':{'allowed_actions':allowed_actions('프롬프트 작성해')}}]
        answer=AgentReply(reply='작성',actions=[],prompt_blocks=[IMAGE]).model_dump_json();captured=[]
        def cli(*a,**kw):captured.append(kw['schema']);return answer
        run(ConnectionInput(provider='antigravity'),None,'rules',transcript,'.',lambda a:None,cli=cli)
        names=captured[0]['$defs']['ChatAction']['properties']['name']['enum']
        self.assertNotIn('generate',names);self.assertNotIn('start_queue',names);self.assertIn('remember_work',names)
        for provider,data in [('openai',{'output':[{'content':[{'type':'output_text','text':answer}]}]}),('claude',{'content':[{'type':'text','text':answer}]}),('gemini',{'candidates':[{'content':{'parts':[{'text':answer}]}}]})]:
            def http(url,headers,body):
                t=body['tools'][0]
                schema=t['parameters'] if provider=='openai' else t['input_schema'] if provider=='claude' else t['functionDeclarations'][0]['parametersJsonSchema']
                self.assertNotIn('generate',schema['properties']['name']['enum']);return data
            run(ConnectionInput(mode='api',provider=provider,model='fixture'),'fixture','rules',transcript,'.',lambda a:None,http=http)
        # One turn's enum filtering must never change the shared full schema.
        from genesis.chat.provider import ACTION_SCHEMA
        self.assertIn('generate',ACTION_SCHEMA['properties']['name']['enum'])

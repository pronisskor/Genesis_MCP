import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from PIL import Image
from scope_fixtures import create_app, allow_scope
from genesis.chat.contracts import AgentReply, ChatAction, ChatSend


class ChatPhotoTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.app = create_app(Path(self.temp.name), 'photo-test')
        self.project = self.app.state.projects.create('사진 요청 구분')
        self.chat = self.app.state.chat
        for n, color in enumerate(('red', 'blue', 'green', 'yellow')):
            path = Path(self.temp.name) / f'{n}.png'
            Image.new('RGB', (48, 32), color).save(path)
            self.app.state.projects.import_input(self.project.id, path)

    def tearDown(self):
        self.app.state.queue.shutdown()
        self.app.state.jobs.shutdown()
        self.temp.cleanup()

    def send(self, rid, references):
        return self.chat.send(self.project.id, ChatSend(request_id=rid, message='사진1에서 사진2로 5초 영상 프롬프트를 작성해. 소리 없음.', generation_kind='video', attachments=[{'reference':f'input:{n}', 'role':role} for n,role in references]))

    def test_photos_belong_to_each_request_and_writing_preserves_inputs(self):
        seen = []
        def runner(cfg, key, guide, transcript, folder, execute, *, images):
            seen.append(([Image.open(i['path']).getpixel((0,0)) for i in images], transcript[-1]['content']['attachments']))
            return AgentReply(reply='새 프롬프트', actions=[], prompt_blocks=[{'kind':'video','title':'전환','text':str(seen[-1][0])}])
        self.chat.runner = runner
        before = self.app.state.projects.get(self.project.id).requests
        first = self.send('first', [(0,'start'),(1,'end')])
        second = self.send('second', [(2,'start'),(3,'end')])
        self.assertNotEqual(seen[0][0], seen[1][0])
        self.assertEqual(second.project.requests, before)
        users = [m for m in second.conversation.messages if m.role=='user']
        self.assertEqual([p.reference for p in users[1].attachments], ['input:2','input:3'])
        self.assertNotEqual(first.conversation.messages[-1].prompt_blocks, second.conversation.messages[-1].prompt_blocks)
        self.assertEqual(len(self.app.state.jobs.jobs), 0)
        restored = type(self.chat)(self.app.state.projects,self.app.state.queue,self.app.state.jobs,self.app.state.prompts)
        self.assertEqual(restored.view(self.project.id).conversation.messages, second.conversation.messages)

    def test_writing_cannot_apply_or_queue_even_if_model_requests_it(self):
        results = []
        def runner(cfg,key,guide,transcript,folder,execute):
            for action in ('set_draft','add_item'):
                results.append(execute(ChatAction(name=action, arguments=json.dumps({'kind':'image','request':{'prompt':'unrequested'}}))))
            return AgentReply(reply='작성',actions=[],prompt_blocks=[{'kind':'image','text':'A red cup.'}])
        self.chat.runner = runner
        before = self.app.state.projects.get(self.project.id).requests
        view = self.chat.send(self.project.id,ChatSend(request_id='write',message='빨간 컵 이미지 프롬프트만 작성해'))
        self.assertTrue(all(not r['ok'] for r in results))
        self.assertEqual(view.project.requests,before)
        self.assertEqual(view.queue.items,[])

    def test_invalid_photo_is_rejected_before_provider(self):
        called = []
        self.chat.runner = lambda *a,**k: called.append(True)
        with self.assertRaises(ValueError):
            self.send('invalid',[(99,'reference')])
        self.assertFalse(called)

    def test_explicit_apply_and_queue_are_separate_permissions(self):
        from genesis.chat.intent import allowed_actions
        self.assertIn('set_draft',allowed_actions('작성한 프롬프트를 왼쪽 입력칸에 반영해'))
        self.assertNotIn('add_item',allowed_actions('왼쪽 입력칸에 넣어'))
        self.assertIn('add_item',allowed_actions('이 영상을 목록에 추가해'))
        self.assertNotIn('set_draft',allowed_actions('이 영상을 목록에 추가해'))
        for text in ['왼쪽에 넣지 말고 작성만 해','프롬프트 작성해','목록에 추가하지 마','나중에 왼쪽에 넣어']:
            self.assertNotIn('set_draft',allowed_actions(text))
            self.assertNotIn('add_item',allowed_actions(text))
        self.chat.runner=lambda cfg,key,guide,t,f,execute: (execute(ChatAction(name='set_draft',arguments='{"kind":"image","request":{"prompt":"explicit"}}')),AgentReply(reply='반영',actions=[]))[1]
        view=self.chat.send(self.project.id,ChatSend(request_id='apply',message='왼쪽 입력칸에 반영해'))
        self.assertEqual(view.project.requests['image']['prompt'],'explicit')
        self.assertEqual(view.queue.items,[])
        self.assertEqual(len(self.app.state.jobs.jobs),0)

    def test_other_project_photo_and_nonimage_are_rejected(self):
        project=self.app.state.projects.get(self.project.id)
        external=Path(self.temp.name)/'outside.png';Image.new('RGB',(10,10),'red').save(external)
        project.inputs[0]=str(external);self.app.state.projects.save(project)
        with self.assertRaises(ValueError):self.send('outside',[(0,'reference')])
        self.assertEqual(self.chat.view(self.project.id).conversation.messages,[])

    def test_all_provider_shapes_include_pixels_and_keep_them_in_tool_loop(self):
        from genesis.chat.provider import run
        from genesis.prompts.providers import cli_request
        from genesis.prompts.contracts import ConnectionPublic
        path=self.app.state.projects.get(self.project.id).inputs[0]
        images=[{'reference':'input:0','role':'start','label':'사진 1','path':path,'mime_type':'image/png'}]
        answer=AgentReply(reply='작성',actions=[]).model_dump_json()
        for provider in ['openai','claude','gemini']:
            cfg=ConnectionPublic(provider=provider,mode='api',model='fixture')
            calls=[]
            def http(url,headers,body):
                calls.append(json.loads(json.dumps(body)))
                if provider=='openai':
                    self.assertTrue(any(p.get('type')=='input_image' for p in body['input'][0]['content']))
                    return {'output':[{'type':'function_call','name':'genesis_action','call_id':'one','arguments':'{"name":"get_state","arguments":"{}"}'}]} if len(calls)==1 else {'output':[{'content':[{'type':'output_text','text':answer}]}]}
                if provider=='claude':
                    self.assertTrue(any(p.get('type')=='image' for p in body['messages'][0]['content']))
                    return {'content':[{'type':'tool_use','id':'one','name':'genesis_action','input':{'name':'get_state','arguments':'{}'}}]} if len(calls)==1 else {'content':[{'type':'text','text':answer}]}
                self.assertTrue(any('inlineData' in p for p in body['contents'][0]['parts']))
                return {'candidates':[{'content':{'role':'model','parts':[{'functionCall':{'name':'genesis_action','args':{'name':'get_state','arguments':'{}'}}}] if len(calls)==1 else [{'text':answer}]}}]}
            run(cfg,'fixture','rules',[],self.temp.name,lambda a:{'ok':True,'result':{}},images=images,http=http)
            self.assertEqual(len(calls),2)
        for provider,flag in [('codex','--image'),('copilot','--attachment')]:
            cfg=ConnectionPublic(provider=provider,model='fixture')
            args,stdin=cli_request(cfg,'text',images=images)
            self.assertEqual(args[args.index(flag)+1],path)
        args,stdin=cli_request(ConnectionPublic(provider='claude_agent',model='fixture'),'text',images=images)
        self.assertIn('--input-format',args)
        self.assertEqual(json.loads(stdin)['message']['content'][-1]['source']['media_type'],'image/png')
        args,stdin=cli_request(ConnectionPublic(provider='antigravity',model='gemini-3.1-pro-low',reasoning_effort='low'),'text',images=images)
        self.assertIsInstance(json.loads(stdin)['message']['content'],str)

    def test_pinned_effort_is_normalized_without_changing_model(self):
        from genesis.prompts.settings import ConnectionStore
        from genesis.prompts.contracts import ConnectionInput
        store=ConnectionStore(self.temp.name)
        cfg=store.put(ConnectionInput(provider='antigravity',model='gemini-3.1-pro-low',reasoning_effort='high'))
        self.assertEqual((cfg.model,cfg.reasoning_effort),('gemini-3.1-pro-low','low'))
        data=json.loads(store.path.read_text());data['connections']['antigravity'].update(reasoning_effort='high',status='verified')
        store.path.write_text(json.dumps(data))
        cfg=store.get();self.assertEqual(cfg.reasoning_effort,'low');self.assertEqual(cfg.status,'unchecked')

    def test_photo_association_and_exact_prompt_survive_without_ai_summary(self):
        from genesis.chat.contracts import Conversation,ChatMessage
        from genesis.chat.memory import prepare,checkpoint_end
        value=Conversation(project_id=self.project.id)
        photos=[{'reference':'input:2','role':'start'},{'reference':'input:3','role':'end'}]
        value.messages.extend([
            ChatMessage(id='pair',turn_id='pair',role='user',content='이 사진 두 장으로 A 스타일, 5초, 소리 없음',created_at='fixture',attachments=photos),
            ChatMessage(id='prompt',turn_id='pair',role='assistant',content='작성',created_at='fixture',attachments=photos,prompt_blocks=[{'kind':'video','text':'A style exact prompt\nNo sound.'}]),
        ])
        for n in range(15):value.messages.append(ChatMessage(id=f'm{n}',turn_id=f't{n}',role='assistant',content='일반 대화 '*1800,created_at='fixture'))
        calls=[];transcript=prepare(value,{},lambda text:calls.append(text) or '일반 대화 요약')
        self.assertEqual(calls,[])
        self.assertEqual(next(m for m in transcript if m.get('id')=='pair')['attachments'],photos)
        self.assertEqual(next(m for m in transcript if m.get('id')=='prompt')['prompt_blocks'][0]['text'],'A style exact prompt\nNo sound.')
        self.assertEqual(checkpoint_end(Conversation.model_validate_json(value.model_dump_json())),0)
        self.assertNotIn('A style exact prompt',''.join(calls))

    def test_codex_schema_keeps_all_reply_fields_required(self):
        from genesis.prompts.providers import strict_schema
        schema=strict_schema(AgentReply.model_json_schema())
        self.assertEqual(set(schema['required']),set(schema['properties']))
        self.assertEqual(set(schema['$defs']['PromptBlock']['required']),{'kind','title','text','negative_prompt'})

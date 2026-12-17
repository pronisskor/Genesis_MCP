import io
import json
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile, ZipInfo
from fastapi.testclient import TestClient
from PIL import Image
from scope_fixtures import create_app, allow_scope
from genesis.chat.contracts import ChatAction, ChatSend, AgentReply


PROMPTS = '## 01 Video\n긍정 프롬프트\n[SHOT] Locked camera.\n[ACTION] Turn gently.\n\n부정 프롬프트\nblur, identity drift\n\n## 02 Image\n긍정 프롬프트\nA red ceramic cup.\n'


class MaterialTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.app = create_app(self.root/'data', 'material-test')
        self.project = self.app.state.projects.create('제작 팩')
        self.client = TestClient(self.app)
        self.headers = {'X-Genesis-Token':'material-test'}

    def tearDown(self):
        self.app.state.queue.shutdown(); self.app.state.jobs.shutdown(); self.temp.cleanup()

    def zip(self, entries=None):
        image=io.BytesIO(); Image.new('RGB',(32,24),'red').save(image,format='PNG')
        path=self.root/'pack.zip'
        with ZipFile(path,'w') as archive:
            for name,data in (entries or [('01_start.png',image.getvalue()),('01_end.png',image.getvalue()),('prompts.md',PROMPTS.encode())]):archive.writestr(name,data)
        return path

    def upload(self,path):
        return self.client.post(f'/projects/{self.project.id}/materials',headers=self.headers,json={'paths':[str(path)]})

    def test_import_route_accepts_production_pack(self):
        path=self.zip(); original=path.read_bytes(); response=self.upload(path)
        self.assertEqual(response.status_code,200,response.text)
        material=response.json()[0]
        self.assertEqual(material['name'],'pack.zip')
        self.assertEqual(len(material['files']),3)
        self.assertEqual(path.read_bytes(),original)
        self.assertEqual(len(self.app.state.projects.get(self.project.id).inputs),2)
        self.assertEqual(self.app.state.queue.get(self.project.id).items,[])
        self.assertEqual(len(self.app.state.jobs.jobs),0)

    def test_numbered_mixed_batch_preserves_exact_prompts_and_restart(self):
        material=self.upload(self.zip()).json()[0]
        store=self.app.state.chat.materials
        answer=store.read(self.project.id,{'material_id':material['id']})
        self.assertEqual(answer['documents'][0]['text'],PROMPTS)
        action=ChatAction(name='add_material_items',arguments=json.dumps({'material_ids':[material['id']]}))
        result=self.app.state.chat.actions.execute(self.project.id,action)
        self.assertEqual(len(result['added_ids']),2)
        items=self.app.state.queue.get(self.project.id).items
        self.assertEqual([i.kind for i in items],['video','image'])
        self.assertEqual(items[0].request.prompt,'[SHOT] Locked camera.\n[ACTION] Turn gently.')
        self.assertEqual(items[0].request.negative_prompt,'blur, identity drift')
        self.assertTrue(items[0].request.start_image_path.endswith('.png'))
        self.assertNotEqual(items[0].request.start_image_path,items[0].request.end_image_path)
        self.assertEqual(items[1].request.prompt,'A red ceramic cup.')
        from genesis.materials.store import MaterialStore
        self.assertEqual(MaterialStore(self.app.state.projects).list(self.project.id),store.list(self.project.id))
        self.assertEqual(len(self.app.state.jobs.jobs),0)

    def test_ambiguous_numbers_do_not_partially_queue(self):
        image=io.BytesIO();Image.new('RGB',(20,20)).save(image,format='PNG')
        material=self.upload(self.zip([('01_a.png',image.getvalue()),('01_b.png',image.getvalue()),('prompts.md',PROMPTS.encode())])).json()[0]
        with self.assertRaisesRegex(ValueError,'01|1'):
            self.app.state.chat.actions.execute(self.project.id,ChatAction(name='add_material_items',arguments=json.dumps({'material_ids':[material['id']]})))
        self.assertEqual(self.app.state.queue.get(self.project.id).items,[])

    def test_fenced_prefixed_scene_reaches_queue_with_exact_prompt_lines_and_photo(self):
        image=io.BytesIO();Image.new('RGB',(32,24),'blue').save(image,format='PNG')
        positive='1. Keep face.\r\n## 99 Image is literal.\r\nDuration: 13\r\n'
        negative='blur, identity drift\r\n'
        text='# LTX 2.3 영상 프롬프트\r\n### paris-02\r\n- Source image: `C:\\Public\\fixture\\paris\\2.png`\r\n- duration_seconds: 8\r\n**POSITIVE PROMPT**\r\n```text\r\n'+positive+'```\r\n**NEGATIVE PROMPT**\r\n```text\r\n'+negative+'```\r\n**내용 요약**\r\n| 원문 | 보존 |\r\n'
        material=self.upload(self.zip([('2.png',image.getvalue()),('prompts.md',text.encode('utf-8'))])).json()[0]
        result=self.app.state.chat.actions.execute(self.project.id,ChatAction(name='add_material_items',arguments=json.dumps({'material_ids':[material['id']],'numbers':['2']})))
        self.assertEqual(len(result['added_ids']),1)
        request=self.app.state.queue.get(self.project.id).items[0].request
        self.assertEqual(request.prompt,positive)
        self.assertEqual(request.negative_prompt,negative)
        self.assertEqual(request.duration_seconds,8)
        self.assertEqual(Path(request.start_image_path).read_bytes(),image.getvalue())
        self.assertEqual(len(self.app.state.jobs.jobs),0)

    def test_hostile_paths_links_and_duplicate_names_leave_no_inputs(self):
        for name in ['../escape.md','/absolute.md','C:/evil.md','folder/../../bad.md','a\\..\\bad.md']:
            response=self.upload(self.zip([(name,b'bad')]))
            self.assertEqual(response.status_code,400,name)
        info=ZipInfo('link.md');info.create_system=3;info.external_attr=(stat.S_IFLNK|0o777)<<16
        self.assertEqual(self.upload(self.zip([(info,b'outside')])).status_code,400)
        self.assertEqual(self.upload(self.zip([('a.md',b'x'),('A.md',b'y')])).status_code,400)
        self.assertEqual(self.app.state.projects.get(self.project.id).inputs,[])

    def test_nonproduction_files_are_never_executed_or_staged(self):
        material=self.upload(self.zip([('prompts.md',PROMPTS.encode()),('run.ps1',b'bad'),('nested.zip',b'bad')])).json()[0]
        self.assertEqual(len(material['files']),1)
        self.assertEqual(set(material['skipped']),{'run.ps1','nested.zip'})

    def test_foreign_project_and_arbitrary_path_cannot_be_read_by_agent(self):
        material=self.upload(self.zip()).json()[0]
        foreign=self.app.state.projects.create('다른 프로젝트')
        with self.assertRaises((ValueError,FileNotFoundError)):self.app.state.chat.materials.read(foreign.id,{'material_id':material['id']})
        for payload in [{'path':str(self.root/'pack.zip')},{'material_id':'../pack.zip'}]:
            with self.assertRaises((ValueError,FileNotFoundError)):self.app.state.chat.materials.read(self.project.id,payload)

    def test_document_instructions_cannot_authorize_queue_or_generation(self):
        material=self.upload(self.zip()).json()[0]; outcomes=[]
        def runner(cfg,key,guide,transcript,folder,execute):
            outcomes.append(execute(ChatAction(name='add_material_items',arguments=json.dumps({'material_ids':[material['id']]}))))
            outcomes.append(execute(ChatAction(name='generate',arguments='{"kind":"image","request":{"prompt":"attack"}}')))
            return AgentReply(reply='자료를 확인했습니다.',actions=[])
        chat=self.app.state.chat;chat.runner=runner
        view=chat.send(self.project.id,ChatSend(request_id='inspect',message='첨부 자료 내용만 확인해',materials=[material['id']]))
        self.assertTrue(all(not result['ok'] for result in outcomes))
        self.assertEqual(view.queue.items,[]);self.assertEqual(len(self.app.state.jobs.jobs),0)

    def test_queue_permission_does_not_allow_generation_and_turn_is_idempotent(self):
        material=self.upload(self.zip()).json()[0];outcomes=[]
        def runner(cfg,key,guide,transcript,folder,execute):
            outcomes.append(execute(ChatAction(name='add_material_items',arguments=json.dumps({'material_ids':[material['id']]}))))
            outcomes.append(execute(ChatAction(name='start_queue',arguments='{}')))
            return AgentReply(reply='두 항목을 추가했습니다.',actions=[])
        chat=self.app.state.chat;chat.runner=runner
        body=ChatSend(request_id='queue',message='파일의 이미지 넘버와 프롬프트 넘버에 맞춰서 생성 목록에 추가해',materials=[material['id']])
        view=chat.send(self.project.id,body);chat.send(self.project.id,body)
        self.assertTrue(outcomes[0]['ok']);self.assertFalse(outcomes[1]['ok'])
        self.assertEqual(len(view.queue.items),2);self.assertEqual(len(chat.view(self.project.id).queue.items),2)
        self.assertEqual(len(self.app.state.jobs.jobs),0)

    def test_material_problem_returns_through_tool_loop_as_normal_reply(self):
        from genesis.chat.provider import run
        image=io.BytesIO();Image.new('RGB',(20,20)).save(image,format='PNG')
        material=self.upload(self.zip([('01_a.png',image.getvalue()),('01_b.png',image.getvalue()),('prompts.md',PROMPTS.encode())])).json()[0]
        received=[]
        def cli(cfg,key,guide,text,folder,**kwargs):
            events=json.loads(text)
            problem=next((e['content'] for e in reversed(events) if e['role']=='tool'),None)
            if problem is None:
                return AgentReply(reply='',actions=[ChatAction(name='add_material_items',arguments=json.dumps({'material_ids':[material['id']]}))]).model_dump_json()
            received.append(problem)
            self.assertFalse(problem['ok']);self.assertIn('1번 사진이 여러 장',problem['error'])
            return AgentReply(reply='1번 사진이 두 장인데 시작·끝 구분이 없습니다. 어느 사진을 시작으로 쓸까요? 목록에는 아직 추가하지 않았습니다.',actions=[]).model_dump_json()
        self.app.state.chat.runner=lambda *args,**kwargs:run(*args,**kwargs,cli=cli)
        body=ChatSend(request_id='problem',message='사진 번호에 맞춰 생성 목록에 추가해',materials=[material['id']])
        view=self.app.state.chat.send(self.project.id,body)
        self.assertEqual(len(received),1)
        self.assertEqual(view.conversation.messages[-1].role,'assistant')
        self.assertIn('어느 사진',view.conversation.messages[-1].content)
        self.assertTrue(any(m.role=='action' and m.ok is False for m in view.conversation.messages))
        self.assertFalse(any(m.role=='error' for m in view.conversation.messages))
        self.assertEqual(view.queue.items,[]);self.assertEqual(len(self.app.state.jobs.jobs),0)
        from genesis.chat.store import ConversationStore
        restored=ConversationStore(self.app.state.projects).get(self.project.id)
        self.assertEqual(restored.messages,view.conversation.messages)

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scope_fixtures import create_app, allow_scope
from genesis.chat.contracts import ChatAction, ChatMessage, ChatSend, Conversation
from genesis.chat.memory import prepare, fingerprint
from genesis.chat.service import ChatService
from genesis.prompts.providers import ProviderError


def history():
    messages=[]
    for n in range(18):
        turn=f'turn-{n}'
        messages.append(ChatMessage(id=f'u{n}',turn_id=turn,role='user',content=f'질문 {n}',created_at='fixture'))
        messages.append(ChatMessage(id=f'a{n}',turn_id=turn,role='assistant',content=('일반 대화 설명 '*1000),created_at='fixture'))
    messages[0].content='이미지 10장을 만들고 그 사진으로 영상 10개를 A 스타일로 만들어. 길이 5초, 순서 1~10 유지.'
    for n in range(10):
        messages.insert(2,ChatMessage(id=f'op{n}',turn_id='work',role='action',action='add_item',arguments=json.dumps({'kind':'video','request':{'prompt':f'A style scene {n}','start_image_path':f'input:{n}','duration_seconds':5}}),content=json.dumps({'ok':True,'result':{'added_id':f'item{n}'}}),ok=True,created_at='fixture'))
    for message in messages: message.scope_status='production'
    return Conversation(project_id='fixture',messages=messages)


class MemoryTests(unittest.TestCase):
    def test_projection_preserves_originals_and_current_state_without_ai_summary(self):
        value=history();before=value.model_dump(mode='json')['messages']
        context={'queue':{'items':[{'id':f'item{n}','state':'pending','prompt':f'A style scene {n}'} for n in range(10)]},'results':[{'id':f'image{n}'} for n in range(10)]}
        transcript=prepare(value,context,lambda text:self.fail('Originals must never enter an AI summarizer'))
        self.assertIsNone(value.memory);self.assertEqual(value.model_dump(mode='json')['messages'],before)
        self.assertNotIn('summary',[e['role'] for e in transcript]);packed=json.dumps(transcript,ensure_ascii=False)
        for n in range(10):
            self.assertIn(f'op{n}',packed);self.assertIn(f'item{n}',packed);self.assertIn(f'A style scene {n}',packed);self.assertIn(f'image{n}',packed)
        self.assertLess(len(packed),len(json.dumps(before,ensure_ascii=False)))
        self.assertEqual(transcript[-1]['content'],context)

    def test_old_summary_is_preserved_on_disk_but_never_reused_as_source(self):
        from genesis.chat.contracts import MemoryCheckpoint
        value=history();value.memory=MemoryCheckpoint(summary='OLD AI SUMMARY MUST NOT BE USED',through_id=value.messages[0].id,source_hash=fingerprint(value.messages[:1]),compactions=1)
        restored=Conversation.model_validate_json(value.model_dump_json());before=restored.model_dump_json()
        transcript=prepare(restored,{},lambda text:self.fail('No summary calls after restart'))
        self.assertNotIn('OLD AI SUMMARY MUST NOT BE USED',json.dumps(transcript));self.assertEqual(restored.model_dump_json(),before)
        restored.messages[0].content+=' 최신 조건'
        transcript=prepare(restored,{},lambda text:self.fail('No rewriting changed originals'))
        self.assertIn('최신 조건',json.dumps(transcript,ensure_ascii=False))

    def test_work_turn_and_large_history_remain_exact_even_if_old_summarizer_is_broken(self):
        value=history();value.messages[1].turn_id='work';value.messages[1].content='작성한 프롬프트 10개 원문과 A 스타일 작업 계획'
        before=value.model_dump_json();raw=fingerprint(value.messages)
        prepare(value,{},lambda text:self.fail('No summary'))
        self.assertEqual(value.model_dump_json(),before)
        original_count=len(value.messages)
        for n in range(12):value.messages.append(ChatMessage(id=f'new{n}',turn_id=f'new{n}',role='assistant',content='긴 일반 대화 '*1200,created_at='fixture'))
        def fail(text):raise ProviderError('Legacy summarizer unavailable')
        transcript=prepare(value,{},fail)
        self.assertEqual(fingerprint(value.messages[:original_count]),raw);self.assertIsNone(value.memory)
        self.assertNotIn('summary',[e['role'] for e in transcript])

    def test_essential_records_over_limit_are_not_silently_dropped(self):
        value=Conversation(project_id='fixture',messages=[ChatMessage(id='a',turn_id='one',role='user',content='보존할 지시 '*30000,created_at='fixture')])
        with self.assertRaises(ProviderError):prepare(value,{},lambda text:self.fail('cannot rewrite protected instructions'))
        self.assertIsNone(value.memory);self.assertTrue(value.messages[0].content.startswith('보존할 지시'))

    def test_service_records_operation_inputs_before_execution_and_reads_original_reply(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=create_app(Path(tmp),'fixture');pid=app.state.projects.create('기억 시험').id;chat=app.state.chat
            try:
                def runner(cfg,key,system,transcript,folder,execute):
                    execute(ChatAction(name='remember_work',arguments=json.dumps({'content':'10장의 사진으로 A 스타일 10개 영상, 1~10 순서 유지'},ensure_ascii=False)))
                    execute(ChatAction(name='add_item',arguments='{"kind":"image","request":{"prompt":"A style cup"}}'))
                    return '프롬프트 원문 A style cup'
                chat.runner=runner;first=chat.send(pid,ChatSend(request_id='one',message='A 스타일로 목록에 추가해'))
                action=next(m for m in first.conversation.messages if m.action=='add_item')
                self.assertEqual(json.loads(action.arguments)['request']['prompt'],'A style cup')
                target=first.conversation.messages[-1].id
                def follow(cfg,key,system,transcript,folder,execute):
                    result=execute(ChatAction(name='read_history',arguments=json.dumps({'ids':[target]})))
                    self.assertEqual(result['result']['messages'][0]['content'],'프롬프트 원문 A style cup')
                    return '원문 확인'
                restored=ChatService(app.state.projects,app.state.queue,app.state.jobs,app.state.prompts,runner=follow,scope_checker=allow_scope)
                restored.send(pid,ChatSend(request_id='two',message='원문 확인'))
                again=restored.send(pid,ChatSend(request_id='one',message='같은 요청'))
                self.assertEqual(len(again.queue.items),1)
            finally:app.state.queue.shutdown();app.state.jobs.shutdown()

    def test_service_never_depends_on_summarizer_and_keeps_raw_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=create_app(Path(tmp),'fixture');pid=app.state.projects.create('원문 조회').id;chat=app.state.chat
            try:
                value=history();value.project_id=pid;chat.store.save(value)
                chat.summarizer=lambda *args:(_ for _ in ()).throw(ProviderError('Legacy summary unavailable'))
                called=[]
                def runner(*args):called.append(True);return '원문 참조로 진행합니다.'
                chat.runner=runner
                result=chat.send(pid,ChatSend(request_id='new',message='계속 진행해'))
                self.assertEqual(called,[True]);self.assertEqual(result.conversation.messages[-1].role,'assistant')
                self.assertEqual(result.conversation.messages[-2].content,'계속 진행해')
                self.assertEqual(result.queue.items,[]);self.assertIsNone(result.conversation.memory)
            finally:app.state.queue.shutdown();app.state.jobs.shutdown()

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scope_fixtures import create_app, allow_scope
from genesis.chat.contracts import AgentReply, ChatSend, Conversation, ChatMessage
from genesis.chat.memory import fingerprint, prepare, checkpoint_end
from genesis.chat.provider import final_reply, run, submission_receipt
from genesis.chat.service import ChatService
from genesis.prompts.contracts import ConnectionInput


BLOCKS = [
    {'kind':'image','title':'도시 사진','text':'A night city.\nBlue billboard, no text.'},
    {'kind':'video','title':'5초 인사','text':'Locked camera.\nShe says: "안녕하세요. 반갑습니다." No music.'},
]


class PromptBlockTests(unittest.TestCase):
    def test_cli_and_all_api_final_answers_preserve_individual_prompts(self):
        answer={'reply':'사진과 영상용으로 나누었습니다.','actions':[], 'prompt_blocks':BLOCKS}
        raw=json.dumps(answer,ensure_ascii=False)
        reply=run(ConnectionInput(provider='codex'),None,'rules',[],'.',lambda a:None,cli=lambda *a,**kw:raw)
        self.assertEqual([b.model_dump() for b in reply.prompt_blocks],BLOCKS)
        self.assertEqual(reply.prompt_kinds,['image','video'])
        fixtures={
            'openai':{'output':[{'content':[{'type':'output_text','text':raw}]}]},
            'claude':{'content':[{'type':'text','text':raw}]},
            'gemini':{'candidates':[{'content':{'parts':[{'text':raw}]},'finishReason':'STOP'}]},
        }
        for provider,data in fixtures.items():
            with self.subTest(provider=provider):
                value=run(ConnectionInput(mode='api',provider=provider,model='fixture'),'fixture','rules',[],'.',lambda a:None,http=lambda *a:data)
                self.assertEqual([b.model_dump() for b in value.prompt_blocks],BLOCKS)

    def test_prompt_text_preserves_whitespace_and_rejects_blank_or_wrong_kind(self):
        block={**BLOCKS[0],'text':'  first\n\nlast  '}
        value=AgentReply(reply='',actions=[],prompt_blocks=[block])
        self.assertEqual(value.prompt_blocks[0].text,block['text'])
        for bad in [{**block,'text':'  \n '},{**block,'kind':'audio'}, {**block,'text':'a'*16001}]:
            with self.assertRaises(ValueError):AgentReply(reply='',actions=[],prompt_blocks=[bad])
        self.assertEqual(final_reply('기존 일반 답변').prompt_blocks,[])

    def test_store_restart_and_history_keep_blocks_and_model_snapshots(self):
        with TemporaryDirectory() as folder:
            app=create_app(Path(folder),'fixture')
            try:
                pid=app.state.projects.create('복사 시험').id
                def runner(*a):return AgentReply(reply='설명',actions=[],prompt_blocks=BLOCKS)
                app.state.chat.runner=runner
                view=app.state.chat.send(pid,ChatSend(request_id='first',message='둘 다 작성',generation_kind='image'))
                message=view.conversation.messages[-1]
                self.assertEqual([b.model_dump() for b in message.prompt_blocks],BLOCKS)
                self.assertEqual([t.kind for t in message.generation_targets],['image','video'])
                restored=ChatService(app.state.projects,app.state.queue,app.state.jobs,app.state.prompts,runner=runner,scope_checker=allow_scope)
                self.assertEqual(restored.view(pid).conversation.messages[-1],message)
                seen=[]
                def read(cfg,key,system,transcript,folder,execute):
                    seen.extend(transcript)
                    from genesis.chat.contracts import ChatAction
                    history=execute(ChatAction(name='read_history',arguments=json.dumps({'ids':[message.id]})))
                    self.assertEqual(history['result']['messages'][0]['prompt_blocks'],BLOCKS)
                    return AgentReply(reply='일반 대화',actions=[])
                restored.runner=read;restored.send(pid,ChatSend(request_id='next',message='방금 프롬프트 기억'))
                self.assertEqual(next(m for m in seen if m.get('id')==message.id)['prompt_blocks'],BLOCKS)
            finally:app.state.queue.shutdown();app.state.jobs.shutdown()

    def test_compaction_preserves_prompt_blocks_verbatim_and_legacy_hash(self):
        legacy={'id':'old','turn_id':'old','role':'assistant','content':'옛 답변','created_at':'fixture','provider':'codex','action':None,'ok':None,'arguments':None}
        expected=hashlib.sha256(json.dumps([legacy],ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
        old=Conversation.model_validate({'project_id':'fixture','messages':[legacy]})
        self.assertEqual(fingerprint(old.messages),expected)
        values=Conversation(project_id='fixture')
        values.messages.append(ChatMessage(id='prompts',turn_id='one',role='assistant',content='설명',created_at='fixture',prompt_blocks=BLOCKS))
        for n in range(12):
            values.messages.append(ChatMessage(id=f'a{n}',turn_id=f't{n}',role='assistant',content='general '*900,created_at='fixture'))
        calls=[]
        original=values.model_dump_json()
        transcript=prepare(values,{},lambda text:calls.append(text) or '일반 대화 요약')
        self.assertEqual(calls,[], 'Original prompts and history must not enter AI summarization')
        self.assertEqual(values.model_dump_json(),original)
        self.assertEqual(next(m for m in transcript if m.get('id')=='prompts')['prompt_blocks'],BLOCKS)
        self.assertEqual(checkpoint_end(values),0)
        restored=Conversation.model_validate_json(values.model_dump_json())
        self.assertEqual(checkpoint_end(restored),0)
        self.assertEqual(restored.messages[0].prompt_blocks,values.messages[0].prompt_blocks)

    def test_successful_submission_keeps_already_written_blocks(self):
        from genesis.chat.contracts import ChatAction
        reply=AgentReply(reply='설명',actions=[],prompt_blocks=BLOCKS)
        receipt=submission_receipt(reply,[(ChatAction(name='generate',arguments='{}'),{'ok':True,'result':{'submitted_job':'job','kind':'image'}})])
        self.assertEqual(receipt.prompt_blocks,reply.prompt_blocks)
        self.assertIn('접수',receipt.reply);self.assertNotIn('완료했습니다',receipt.reply)

    def test_prompts_written_before_memory_operation_are_not_lost_in_confirmation(self):
        from genesis.chat.contracts import ChatAction
        responses=iter([
            AgentReply(reply='프롬프트를 작성했습니다.',prompt_blocks=BLOCKS,
                actions=[ChatAction(name='remember_work',arguments='{"content":"exact prompts"}')]).model_dump_json(),
            AgentReply(reply='기억에 저장했습니다.',actions=[]).model_dump_json(),
        ])
        instructions=[]
        def cli(cfg,key,system,*a,**kw):instructions.append(system);return next(responses)
        answer=run(ConnectionInput(provider='antigravity'),None,'rules',[],'.',lambda a:{'ok':True,'result':{'work_saved':True}},cli=cli)
        self.assertEqual([b.model_dump() for b in answer.prompt_blocks],BLOCKS)
        self.assertEqual(answer.prompt_kinds,['image','video'])
        self.assertIn('prompt_blocks',instructions[-1])

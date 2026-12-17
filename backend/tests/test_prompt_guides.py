import unittest
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from scope_fixtures import create_app, allow_scope
from genesis.chat.contracts import PromptBlock, AgentReply, ChatSend, Conversation, ChatMessage
from genesis.chat.memory import prepare
from genesis.chat.service import ChatService
from genesis.prompts import guides
from genesis.prompts.providers import ProviderError
from genesis.prompts.service import PromptService
from genesis.prompts.contracts import PromptRequest, ConnectionInput
from genesis.prompts.settings import ConnectionStore


class GuideTests(unittest.TestCase):
    def test_positive_and_negative_are_preserved_independently(self):
        positive = '[SHOT] Portrait.\n[ACTION] She says "안녕하세요".\n[AUDIO] Clear Korean voice.'
        negative = '  identity drift, distorted hands\nbackground warping  '
        block = PromptBlock(kind='video', title='인사', text=positive, negative_prompt=negative)
        self.assertEqual(block.model_dump()['negative_prompt'], negative)
        self.assertEqual(block.text, positive)

    def test_full_documents_and_hashes_reload_without_external_source(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            name = guides.FILES['video'][0]
            for file in guides.FILES['video']:
                dest = root / file
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text('own full reference\n' + file, encoding='utf-8')
            with patch.object(guides, 'REFERENCE_ROOT', root):
                first, metadata = guides.load(('video',))
                self.assertIn((root/name).read_bytes().decode('utf-8'), first)
                (root/name).write_text('revised full reference\nnew condition', encoding='utf-8')
                second, updated = guides.load(('video',))
                self.assertIn('new condition', second)
                self.assertNotEqual(metadata[0]['sha256'], updated[0]['sha256'])
                (root/name).unlink()
                with self.assertRaisesRegex(ProviderError, '가이드 문서를 읽지 못했습니다'):
                    guides.load(('video',))

    def test_single_writer_receives_only_target_documents_and_parses_pair(self):
        for mode, provider in [('agent','codex'),('api','openai')]:
            with self.subTest(mode=mode), TemporaryDirectory() as tmp:
                store = ConnectionStore(Path(tmp))
                store.put(ConnectionInput(mode=mode, provider=provider, model='fixture'))
                seen=[]
                def invoke(cfg, key, system, text, folder, **kwargs):
                    seen.append((system, kwargs['schema']))
                    return json.dumps({'prompt':'[SHOT] Studio.\n[ACTION] A smile.', 'negative_prompt':'identity drift'})
                service = PromptService(store, Path(tmp)/'temp', invoke=invoke)
                result = service.write(PromptRequest(kind='video', description='바로 작성'))
                self.assertEqual(result.negative_prompt, 'identity drift')
                for name in guides.FILES['video']:
                    self.assertIn((guides.REFERENCE_ROOT/name).read_bytes().decode('utf-8-sig'), seen[0][0])
                self.assertNotIn('BEGIN MODEL GUIDE z_image/', seen[0][0])
                self.assertIn('negative_prompt', seen[0][1]['properties'])
                system, _ = guides.build(PromptRequest(kind='image', description='제품'))
                self.assertIn('BEGIN MODEL GUIDE z_image/', system)
                self.assertNotIn('BEGIN MODEL GUIDE ltx23/', system)

    def test_chat_receives_both_full_guides_and_stores_pair_without_side_effect(self):
        with TemporaryDirectory() as tmp:
            app=create_app(Path(tmp),'fixture')
            try:
                pid=app.state.projects.create('guides').id
                before=app.state.projects.get(pid).model_dump()
                blocks=[{'kind':'video','title':'전환','text':'[SHOT] Studio.\n[ACTION] Smooth transition.', 'negative_prompt':'identity drift, background warping'}]
                def runner(cfg,key,system,transcript,folder,execute):
                    for names in guides.FILES.values():
                        for name in names:
                            self.assertIn((guides.REFERENCE_ROOT/name).read_bytes().decode('utf-8-sig'), system)
                    self.assertIn('prompt_guides', str(transcript))
                    return AgentReply(reply='작성',actions=[],prompt_blocks=blocks)
                app.state.chat.runner=runner
                view=app.state.chat.send(pid,ChatSend(request_id='one',message='영상 프롬프트만 작성해'))
                self.assertEqual(view.conversation.messages[-1].prompt_blocks[0].model_dump(), blocks[0])
                self.assertEqual(app.state.projects.get(pid).model_dump(),before)
                self.assertFalse(view.queue.items); self.assertIsNone(view.active_job)
                restored=ChatService(app.state.projects,app.state.queue,app.state.jobs,app.state.prompts,runner=runner,scope_checker=allow_scope)
                self.assertEqual(restored.view(pid).conversation.messages[-1].prompt_blocks[0].model_dump(),blocks[0])
            finally:app.state.queue.shutdown();app.state.jobs.shutdown()

    def test_missing_guide_fails_before_agent_and_app_actions(self):
        with TemporaryDirectory() as tmp:
            app=create_app(Path(tmp)/'data','fixture')
            try:
                pid=app.state.projects.create('missing').id
                app.state.chat.runner=lambda *a: self.fail('Agent must not run with missing guidance')
                with patch.object(guides,'REFERENCE_ROOT',Path(tmp)/'absent'):
                    view=app.state.chat.send(pid,ChatSend(request_id='one',message='목록에 추가해'))
                self.assertEqual(view.conversation.messages[-1].role,'error')
                self.assertIn('가이드 문서',view.conversation.messages[-1].content)
                self.assertFalse(view.queue.items);self.assertIsNone(view.active_job)
            finally:app.state.queue.shutdown();app.state.jobs.shutdown()

    def test_compaction_keeps_negative_verbatim_and_legacy_record_shape(self):
        legacy={'kind':'video','title':'old','text':'old prompt'}
        self.assertEqual(PromptBlock(**legacy).model_dump(),legacy)
        block={**legacy,'negative_prompt':'  exact negative\nwith line breaks  '}
        conversation=Conversation(project_id='fixture',messages=[ChatMessage(id='pair',turn_id='one',role='assistant',content='설명',created_at='fixture',prompt_blocks=[block])])
        for n in range(14):
            conversation.messages.append(ChatMessage(id=str(n),turn_id=f't{n}',role='assistant',content='general '*900,created_at='fixture'))
        summaries=[]
        original=conversation.model_dump_json()
        transcript=prepare(conversation,{},lambda text:summaries.append(text) or '일반 요약')
        self.assertEqual(summaries,[], 'Original prompts must never enter AI summarization')
        self.assertEqual(conversation.model_dump_json(),original)
        self.assertEqual(next(m for m in transcript if m.get('id')=='pair')['prompt_blocks'][0],block)
        restored=Conversation.model_validate_json(conversation.model_dump_json())
        self.assertEqual(restored.messages[0].prompt_blocks[0].negative_prompt,block['negative_prompt'])

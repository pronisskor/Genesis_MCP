"""Selected-video prompt/chat contracts with CPU fixtures and no external AI calls."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image
from scope_fixtures import create_app, allow_scope
from genesis.chat.contracts import AgentReply, ChatAction, ChatSend
from genesis.chat.service import ChatService
from genesis.prompts import guides
from genesis.prompts.contracts import PromptRequest, ConnectionInput
from genesis.prompts.providers import ProviderError
from genesis.prompts.service import PromptService
from genesis.prompts.settings import ConnectionStore
from genesis.video.providers import VideoProviders


CAPS = {'input_mode': 'references', 'min_reference_images': 1, 'max_reference_images': 9,
        'negative_prompt': False, 'samplers': ['euler'],
        'duration': {'min': 5, 'max': 15, 'default': 12}, 'fps': 24,
        'continuation': False, 'upscale': 2}
GUIDE_TEXT = 'Fixture video guide: use contextual reference subjects and preserve dialogue.'


def fixture_addon(root):
    folder = root / 'fixture'
    folder.mkdir(parents=True)
    path = folder / 'manifest.json'
    path.write_text(json.dumps({'id': 'fixture-video', 'label': 'Fixture video', 'entrypoint': 'provider.py',
        'capabilities': CAPS, 'prompt_guide': 'guide.md', 'prompt_sources': ['https://example.invalid/fixture']}), encoding='utf-8')
    (folder / 'guide.md').write_text(GUIDE_TEXT, encoding='utf-8')
    (folder / 'provider.py').write_text("raise RuntimeError('Prompt writing must never import runtime code')\n", encoding='utf-8')
    return path


class VideoPromptModelTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addon_root = self.root / 'addons'
        self.manifest = fixture_addon(self.addon_root)
        self.app = create_app(self.root / 'data', 'test-token', video_addon_root=self.addon_root)
        self.project = self.app.state.projects.create('models')
        self.chat = self.app.state.chat

    def tearDown(self):
        self.app.state.queue.shutdown()
        self.app.state.jobs.shutdown()
        self.temp.cleanup()

    def photos(self, count):
        for index in range(count):
            path = self.root / f'photo-{index}.png'
            Image.new('RGB', (16, 16), 'red').save(path)
            self.app.state.projects.import_input(self.project.id, path)

    def test_guide_reader_is_safe_hashed_and_does_not_import_provider(self):
        providers = self.app.state.video_providers
        guide = providers.prompt_guide('fixture-video')
        self.assertEqual(guide['text'], GUIDE_TEXT)
        self.assertEqual(guide['sha256'], hashlib.sha256(GUIDE_TEXT.encode()).hexdigest())
        self.assertEqual(providers._modules, {})
        manifest = json.loads(self.manifest.read_text())
        manifest['prompt_guide'] = '../outside.md'
        self.manifest.write_text(json.dumps(manifest), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '경로'):
            providers.prompt_guide('fixture-video')

    def test_optional_writer_uses_only_selected_guide_and_allows_zero_selected_photos(self):
        store = ConnectionStore(self.root / 'connection')
        store.put(ConnectionInput(provider='codex'))
        seen = []
        def invoke(cfg, key, system, text, folder, **kwargs):
            seen.append((system, text))
            return json.dumps({'prompt': 'An actor says "안녕하세요".\nTraffic sounds.', 'negative_prompt': ''})
        service = PromptService(store, self.root / 'prompt', invoke=invoke, video_providers=self.app.state.video_providers)
        result = service.write(PromptRequest(kind='video', description='작성', video_model_id='fixture-video', duration_seconds=12))
        self.assertIn(GUIDE_TEXT, seen[0][0])
        self.assertNotIn('BEGIN MODEL GUIDE ltx23/', seen[0][0])
        self.assertNotIn('1..8', seen[0][0])
        self.assertNotIn('complete LTX negative', seen[0][0])
        self.assertIn('Reference images: 0', seen[0][1])
        self.assertEqual(result.negative_prompt, '')
        self.assertEqual(result.sources, ['https://example.invalid/fixture'])
        self.assertFalse(self.app.state.video_providers._modules)
        for changes in ({'duration_seconds': 4}, {'duration_seconds': 16}, {'has_start_image': True}, {'reference_image_count': 10}):
            with self.subTest(changes=changes), self.assertRaises(ProviderError):
                service.write(PromptRequest(**({'kind': 'video', 'description': '작성', 'video_model_id': 'fixture-video', 'duration_seconds': 12} | changes)))
        self.assertEqual(len(seen), 1)

    def test_builtin_writer_contract_remains_and_unknown_explicit_model_refuses(self):
        request = PromptRequest(kind='video', description='기존')
        self.assertEqual(guides.build(request), guides.build(request, self.app.state.video_providers))
        with self.assertRaises(ValueError):
            PromptRequest(kind='video', description='기존', duration_seconds=0)
        self.manifest.unlink()
        with self.assertRaisesRegex(ProviderError, '설치'):
            guides.build(PromptRequest(kind='video', description='작성', video_model_id='fixture-video'), self.app.state.video_providers)

    def test_unsupported_negative_output_is_rejected_without_mutating_inputs(self):
        before=self.app.state.projects.get(self.project.id).model_dump_json()
        store = ConnectionStore(self.root / 'connection')
        store.put(ConnectionInput(provider='codex'))
        service = PromptService(store, self.root / 'prompt', video_providers=self.app.state.video_providers,
            invoke=lambda *a, **kw: json.dumps({'prompt': 'scene', 'negative_prompt': 'noise'}))
        with self.assertRaisesRegex(ProviderError, '부정'):
            service.write(PromptRequest(kind='video', description='작성', video_model_id='fixture-video'))
        self.assertEqual(self.app.state.projects.get(self.project.id).model_dump_json(),before)

    def test_chat_selected_model_context_badges_and_missing_addon_keep_image_conversation(self):
        before=self.app.state.projects.get(self.project.id).requests.copy()
        seen = []
        def writer(cfg, key, system, transcript, folder, execute):
            seen.append((system, transcript[-1]['content']))
            return AgentReply(reply='작성', actions=[], prompt_blocks=[{'kind': 'video', 'text': 'A reference actor speaks.'}])
        self.chat.runner = writer
        first = self.chat.send(self.project.id, ChatSend(request_id='write', message='영상 프롬프트 작성해',
            generation_kind='video', generation_model_id='fixture-video'))
        saved = first.conversation.messages[-1]
        self.assertEqual(saved.generation_targets[0].model_id, 'fixture-video')
        self.assertEqual(seen[0][1]['current_generation_model_id'], 'fixture-video')
        self.assertEqual(seen[0][1]['video_profile']['capabilities']['max_reference_images'], 9)
        self.assertIn(GUIDE_TEXT, seen[0][0])
        self.assertNotIn('BEGIN MODEL GUIDE ltx23/', seen[0][0])
        self.assertNotIn('duration_seconds (1..8)', seen[0][0])
        self.assertEqual(first.project.requests, before)
        self.app.state.projects.save_request(self.project.id, 'video', {'model_id': 'fixture-video', 'prompt': 'saved'})
        self.manifest.unlink()
        def image_writer(cfg, key, system, transcript, folder, execute):
            seen.append((system, transcript[-1]['content']))
            return AgentReply(reply='사진 작성', actions=[], prompt_blocks=[{'kind': 'image', 'text': 'A red cup.'}])
        restored = ChatService(self.app.state.projects, self.app.state.queue, self.app.state.jobs,
            self.app.state.prompts, runner=image_writer, scope_checker=allow_scope)
        value = restored.send(self.project.id, ChatSend(request_id='image', message='컵 이미지 프롬프트 작성해', generation_kind='image'))
        self.assertFalse(seen[-1][1]['video_profile']['available'])
        self.assertEqual(seen[-1][1]['generation_models']['video']['model_id'], 'fixture-video')
        self.assertNotIn('BEGIN MODEL GUIDE ltx23/', seen[-1][0])
        self.assertIn('BEGIN MODEL GUIDE z_image/', seen[-1][0])
        self.assertEqual(value.conversation.messages[-1].generation_targets[0].model_id, 'z-image-turbo')
        self.assertEqual(value.conversation.messages[1].generation_targets[0], saved.generation_targets[0])
        calls = []
        def app_help(*args, **kwargs):
            calls.append(True)
            return AgentReply(reply='앱의 영상 모델 선택 기능을 안내합니다.', actions=[])
        restored.runner = app_help
        value = restored.send(self.project.id, ChatSend(request_id='general', message='제네시스에서 영상 모델을 선택하는 방법을 알려줘'))
        self.assertEqual(value.conversation.messages[-1].content, '앱의 영상 모델 선택 기능을 안내합니다.')
        self.assertEqual(calls, [True])
        # The existing local greeting policy still short-circuits the agent.
        from genesis.chat.scope import REFUSAL
        value = restored.send(self.project.id, ChatSend(request_id='greeting', message='안녕하세요'))
        self.assertEqual(value.conversation.messages[-1].content, REFUSAL)
        self.assertEqual(value.conversation.messages[-1].scope_status, 'blocked')
        self.assertEqual(calls, [True])
        self.assertEqual(value.project.requests['video']['model_id'], 'fixture-video')

    def test_nine_generation_references_are_owned_but_chat_attachment_limit_stays_eight(self):
        self.photos(9)
        raw = {'kind': 'video', 'request': {'model_id': 'fixture-video', 'prompt': 'scene',
            'duration_seconds': 12, 'reference_image_paths': [f'input:{n}' for n in range(9)]}}
        self.chat.actions.execute(self.project.id, ChatAction(name='add_item', arguments=json.dumps(raw)))
        entry = self.app.state.queue.get(self.project.id).items[0]
        self.assertEqual(len(entry.request.reference_image_paths), 9)
        safe = self.chat.actions.context(self.project.id)['queue']['items'][0]['request']
        self.assertEqual(safe['reference_image_paths'], [f'input:{n}' for n in range(9)])
        for paths in ([str(self.root / 'photo-0.png')], ['input:99'], [None]):
            with self.subTest(paths=paths), self.assertRaises(ValueError):
                self.chat.actions.entry(self.project.id, {'kind': 'video', 'request': {**raw['request'], 'reference_image_paths': paths}})
        with self.assertRaises(ValueError):
            ChatSend(request_id='too-many', message='작성', attachments=[{'reference': f'input:{n}'} for n in range(9)])

    def test_explicit_chat_selection_applies_provider_draft_before_reference_selection(self):
        receipts = []
        def runner(cfg, key, system, transcript, folder, execute):
            receipts.append(execute(ChatAction(name='set_draft', arguments=json.dumps({'kind': 'video', 'request': {'prompt': 'scene'}}))))
            return AgentReply(reply='반영', actions=[])
        self.chat.runner = runner
        view = self.chat.send(self.project.id, ChatSend(request_id='apply', message='왼쪽 입력칸에 반영해', generation_model_id='fixture-video'))
        self.assertTrue(receipts[0]['ok'], receipts)
        self.assertEqual(view.project.requests['video']['model_id'], 'fixture-video')
        self.assertEqual(view.project.requests['video']['reference_image_paths'], [])

    def test_explicit_model_change_normalizes_only_inherited_settings_and_preserves_explicit_errors(self):
        self.photos(2)
        project = self.app.state.projects.get(self.project.id)
        old = {'model_id': 'ltx-2.3', 'prompt': 'old', 'duration_seconds': 2, 'sampler': 'heun',
            'fps': 30, 'negative_prompt': 'old negative', 'start_image_path': project.inputs[0],
            'end_image_path': project.inputs[1], 'seed': 33, 'resolution': {'target_mp': .4, 'ratio': '9:16'}}
        self.app.state.projects.save_request(self.project.id, 'video', old)
        receipts = []
        def runner(cfg, key, system, transcript, folder, execute):
            receipts.append(execute(ChatAction(name='set_draft', arguments=json.dumps({'kind': 'video', 'request': {'prompt': 'new'}}))))
            return AgentReply(reply='반영', actions=[])
        self.chat.runner = runner
        view = self.chat.send(self.project.id, ChatSend(request_id='change', message='왼쪽 입력칸에 반영해', generation_model_id='fixture-video'))
        self.assertTrue(receipts[0]['ok'], receipts)
        draft = view.project.requests['video']
        self.assertEqual((draft['duration_seconds'], draft['sampler'], draft['fps'], draft['negative_prompt']), (12, 'euler', 24, ''))
        self.assertEqual(draft['reference_image_paths'], project.inputs)
        self.assertIsNone(draft['start_image_path'])
        self.assertIsNone(draft['end_image_path'])
        self.assertEqual(draft['seed'], 33)
        self.assertEqual(draft['resolution']['target_mp'], .4)
        for explicit in ({'duration_seconds': 2}, {'sampler': 'heun'}, {'fps': 30},
                         {'negative_prompt': 'requested negative'}, {'start_image_path': 'input:0'}):
            self.app.state.projects.save_request(self.project.id, 'video', old)
            with self.subTest(explicit=explicit), self.assertRaises(ValueError):
                self.chat.actions.execute(self.project.id, ChatAction(name='set_draft', arguments=json.dumps(
                    {'kind': 'video', 'request': {'model_id': 'fixture-video', 'prompt': 'new', **explicit}})))
            self.assertEqual(self.app.state.projects.get(self.project.id).requests['video'], old)
        self.app.state.projects.save_request(self.project.id, 'video', draft)
        self.chat.actions.execute(self.project.id, ChatAction(name='set_draft', arguments=json.dumps(
            {'kind': 'video', 'request': {'model_id': 'ltx-2.3', 'prompt': 'back'}})))
        back = self.app.state.projects.get(self.project.id).requests['video']
        self.assertEqual((back['duration_seconds'], back['start_image_path'], back['end_image_path']), (12, project.inputs[0], None))
        self.assertEqual(back['reference_image_paths'], [])

    def test_prompt_source_keeps_original_provider_and_reference_roles(self):
        self.photos(3)
        self.chat.runner = lambda *a, **kw: AgentReply(reply='작성', actions=[], prompt_blocks=[{'kind': 'video', 'text': 'Exact\nreference scene.'}])
        first = self.chat.send(self.project.id, ChatSend(request_id='source', message='영상 프롬프트 작성해',
            generation_model_id='fixture-video', attachments=[{'reference': f'input:{n}', 'role': 'reference'} for n in range(3)]))
        source = first.conversation.messages[-1]
        self.app.state.projects.save_request(self.project.id, 'video', {'model_id': 'ltx-2.3', 'prompt': 'other draft'})
        receipts = []
        def queue(cfg, key, system, transcript, folder, execute, **kwargs):
            for model in (None, 'ltx-2.3'):
                settings = {} if model is None else {'model_id': model}
                receipts.append(execute(ChatAction(name='add_item', arguments=json.dumps({'kind': 'video',
                    'prompt_source': {'message_id': source.id, 'block_index': 0}, 'request': settings}))))
            return AgentReply(reply='목록 처리', actions=[])
        self.chat.runner = queue
        value = self.chat.send(self.project.id, ChatSend(request_id='queue', message='그대로 목록에 추가해'))
        self.assertTrue(receipts[0]['ok'], receipts)
        self.assertFalse(receipts[1]['ok'])
        self.assertIn('모델', receipts[1]['error'])
        self.assertEqual(len(value.queue.items), 1)
        queued = value.queue.items[0].request
        self.assertEqual(queued.model_id, 'fixture-video')
        self.assertEqual(queued.prompt, 'Exact\nreference scene.')
        self.assertEqual(len(queued.reference_image_paths), 3)
        self.assertIsNone(queued.start_image_path)
        self.assertIsNone(queued.end_image_path)

    def test_prompt_source_rejects_fixed_frame_roles_for_reference_provider(self):
        self.photos(1)
        self.chat.runner = lambda *a, **kw: AgentReply(reply='작성', actions=[],
            prompt_blocks=[{'kind': 'video', 'text': 'Exact scene.'}])
        first = self.chat.send(self.project.id, ChatSend(request_id='source', message='영상 프롬프트 작성해',
            generation_model_id='fixture-video', attachments=[{'reference': 'input:0', 'role': 'start'}]))
        source = first.conversation.messages[-1]
        receipts = []
        def queue(cfg, key, system, transcript, folder, execute, **kwargs):
            receipts.append(execute(ChatAction(name='add_item', arguments=json.dumps({'kind': 'video',
                'prompt_source': {'message_id': source.id, 'block_index': 0}, 'request': {}}))))
            return AgentReply(reply='역할 확인 필요', actions=[])
        self.chat.runner = queue
        value = self.chat.send(self.project.id, ChatSend(request_id='queue', message='그대로 목록에 추가해'))
        self.assertFalse(receipts[0]['ok'])
        self.assertIn('역할', receipts[0]['error'])
        self.assertEqual(value.queue.items, [])


if __name__ == '__main__':
    unittest.main()

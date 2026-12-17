"""Current composer and trusted read pixels must reach the actual provider boundary."""
import base64
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image
from scope_fixtures import create_app
from genesis.chat.contracts import AgentReply, ChatSend
from genesis.chat.photos import PhotoInputPool, capture_photo_inputs, capture_operation_image
from genesis.chat.provider import run
from genesis.prompts.contracts import ConnectionPublic

ROOT = Path(__file__).resolve().parents[2]


class ComposerChatFlowTests(unittest.TestCase):
    def setUp(self):
        owned = ROOT / 'build/shared-runtime/agent-generation-reference-repair/unit-data'
        owned.mkdir(parents=True, exist_ok=True)
        self.temp = TemporaryDirectory(dir=owned)
        self.app = create_app(Path(self.temp.name), 'composer-flow-test')
        self.project = self.app.state.projects.create('current selected source')
        self.chat = self.app.state.chat
        self.paths = []
        for n, color in enumerate(('red', 'blue', 'green', 'yellow', 'cyan', 'magenta', 'orange', 'white', 'black')):
            path = Path(self.temp.name) / f'source-{n}.png'
            Image.new('RGB', (16, 12), color).save(path)
            self.paths.append(self.app.state.projects.import_input(self.project.id, path))
        self.seen = []
        def runner(cfg, key, guide, transcript, folder, execute, *, images=()):
            self.seen.append([(image['reference'], Image.open(image['path']).getpixel((0, 0))) for image in images])
            return AgentReply(reply='사진을 확인한 프롬프트입니다.', actions=[], prompt_blocks=[{'kind': 'video', 'text': 'Original scene. A natural happy smile.\nEnvironmental sound only.'}])
        self.chat.runner = runner

    def tearDown(self):
        self.app.state.queue.shutdown()
        self.app.state.jobs.shutdown()
        self.temp.cleanup()

    def save(self, **draft):
        self.app.state.projects.save_request(self.project.id, 'video', draft)

    def send(self, rid, attachments=()):
        return self.chat.send(self.project.id, ChatSend(request_id=rid, generation_kind='video',
            message='지금 입력한 레퍼런스 사진으로 즐겁게 웃으며 다가오는 여성과 뒤로 이동하는 카메라, 환경소음을 담은 8초 프롬프트 작성해.',
            attachments=list(attachments)))

    def test_current_composer_is_seen_without_asking_for_a_chat_reattachment(self):
        self.save(start_image_path=self.paths[1], duration_seconds=8)
        manifest = self.app.state.projects.directory(self.project.id) / 'project.json'
        before = manifest.read_bytes()
        view = self.send('current')
        self.assertEqual(self.seen[-1], [('input:1', (0, 0, 255))])
        self.assertEqual(manifest.read_bytes(), before)
        user = next(m for m in view.conversation.messages if m.role == 'user')
        self.assertEqual(user.attachments, [], 'Implicit app context must not pretend to be a new chat attachment')
        self.assertEqual([p.reference for p in view.conversation.messages[-1].attachments], ['input:1'])
        self.assertEqual(len(self.app.state.jobs.jobs), 0)

    def test_current_selection_wins_over_an_old_explicit_photo(self):
        self.send('old', [{'reference': 'input:0', 'role': 'start'}])
        self.save(start_image_path=self.paths[1])
        view = self.send('new')
        self.assertEqual(self.seen[-1], [('input:1', (0, 0, 255))])
        self.assertEqual([m for m in view.conversation.messages if m.role == 'user'][-1].attachments, [])

    def test_explicit_chat_photo_wins_over_current_composer(self):
        self.save(start_image_path=self.paths[1])
        self.send('explicit', [{'reference': 'input:0', 'role': 'start'}])
        self.assertEqual(self.seen[-1], [('input:0', (255, 0, 0))])

    def test_nine_selected_reference_sources_are_not_truncated_or_rejected_as_chat_uploads(self):
        self.save(reference_image_paths=self.paths, duration_seconds=8)
        view = self.send('nine')
        self.assertEqual(len(self.seen[-1]), 9)
        self.assertEqual([photo.reference for photo in view.conversation.messages[-1].attachments], [f'input:{i}' for i in range(9)])
        self.assertEqual([m for m in view.conversation.messages if m.role == 'user'][-1].attachments, [])
        with self.assertRaises(ValueError):
            ChatSend(request_id='too-many-user-uploads', message='hello', attachments=[{'reference': f'input:{i}', 'role': 'reference'} for i in range(9)])


class DynamicProviderPixelsTests(unittest.TestCase):
    def setUp(self):
        owned = ROOT / 'build/shared-runtime/agent-generation-reference-repair/unit-data'
        owned.mkdir(parents=True, exist_ok=True)
        self.temp = TemporaryDirectory(dir=owned)
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.source = self.folder / 'actual-source.png'
        Image.new('RGB', (15, 11), 'blue').save(self.source)
        self.answer = AgentReply(reply='Actual source pixels received.', actions=[]).model_dump_json()

    def execute(self, action):
        receipt = capture_operation_image(self.source, 'image/png', {'type': 'app_asset', 'operation_id': 'owned.fixture.image', 'id': 'source'})
        return {'ok': True, 'result': {'visual_input': receipt}}

    def test_empty_initial_cli_list_receives_trusted_pixels_in_the_next_round(self):
        pool = PhotoInputPool(self.folder)
        seen = []
        def cli(cfg, key, system, text, folder, *, schema, images=()):
            seen.append([Image.open(image['path']).getpixel((0, 0)) for image in images])
            return AgentReply(reply='', actions=[{'name': 'get_state', 'arguments': '{}'}]).model_dump_json() if len(seen) == 1 else self.answer
        with capture_photo_inputs(pool):
            result = run(ConnectionPublic(provider='codex', mode='agent', model='fixture'), None, 'app rules', [],
                         self.folder, self.execute, images=pool.images, cli=cli)
        self.assertEqual(seen, [[], [(0, 0, 255)]])
        self.assertEqual(result.reply, 'Actual source pixels received.')

    def test_dynamic_images_refresh_all_api_multimodal_bodies_and_preserve_existing_pixels(self):
        for provider in ('openai', 'claude', 'gemini'):
            for initially_attached in (False, True):
                with self.subTest(provider=provider, initial=initially_attached):
                    initial = []
                    if initially_attached:
                        file = self.folder / f'initial-{provider}.png'
                        Image.new('RGB', (10, 8), 'red').save(file)
                        initial = [{'path': str(file), 'mime_type': 'image/png', 'reference': 'input:0', 'role': 'start', 'label': 'first'}]
                    pool = PhotoInputPool(self.folder, initial)
                    seen = []
                    def http(url, headers, body):
                        first = body['input' if provider == 'openai' else 'messages' if provider == 'claude' else 'contents'][0]
                        parts = first.get('content', first.get('parts'))
                        pixels = []
                        if isinstance(parts, list):
                            for part in parts:
                                raw = (part.get('image_url', '').split(',', 1)[-1] if part.get('type') == 'input_image' else
                                       part.get('source', {}).get('data') if part.get('type') == 'image' else part.get('inlineData', {}).get('data'))
                                if raw:
                                    with Image.open(BytesIO(base64.b64decode(raw))) as image:
                                        pixels.append(image.getpixel((0, 0)))
                        seen.append(pixels)
                        self.assertEqual(pixels, ([(255, 0, 0)] if initially_attached else []) + ([(0, 0, 255)] if len(seen) == 2 else []))
                        if provider == 'openai':
                            return {'output': [{'type': 'function_call', 'name': 'genesis_action', 'call_id': 'one', 'arguments': '{"name":"get_state","arguments":"{}"}'}]} if len(seen) == 1 else {'output': [{'content': [{'type': 'output_text', 'text': self.answer}]}]}
                        if provider == 'claude':
                            return {'content': [{'type': 'tool_use', 'id': 'one', 'name': 'genesis_action', 'input': {'name': 'get_state', 'arguments': '{}'}}]} if len(seen) == 1 else {'content': [{'type': 'text', 'text': self.answer}]}
                        return {'candidates': [{'content': {'role': 'model', 'parts': [{'functionCall': {'name': 'genesis_action', 'args': {'name': 'get_state', 'arguments': '{}'}}}] if len(seen) == 1 else [{'text': self.answer}]}}]}
                    with capture_photo_inputs(pool):
                        run(ConnectionPublic(provider=provider, mode='api', model='fixture'), 'fixture', 'app rules', [],
                            self.folder, self.execute, images=pool.images, http=http)
                    self.assertEqual(len(seen), 2)

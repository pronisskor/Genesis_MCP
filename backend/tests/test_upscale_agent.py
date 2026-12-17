import json
from pathlib import Path
import tempfile
from threading import Event
from types import SimpleNamespace
import unittest
from PIL import Image
from scope_fixtures import create_app
from genesis.chat.contracts import ChatAction, ChatSend
from genesis.chat.intent import allowed_actions
from genesis.contracts.upscale import UpscaleRequest
from genesis.upscale.media import MediaStore


class UpscaleAgentTests(unittest.TestCase):
    def test_post_processing_cancel_commands(self):
        for message in ['업스케일 취소해줘', '영상 보간 중단해줘', '확대 멈춰줘',
                        'cancel upscaling', 'stop interpolation', 'stop enlarging']:
            self.assertIn('cancel_generation', allowed_actions(message), message)
        for message in ['업스케일 취소할 수 있어?', '나중에 보간 중단해줘', '확대 멈추지 마',
                        '"업스케일 취소해줘"', 'do not cancel upscaling']:
            self.assertNotIn('cancel_generation', allowed_actions(message), message)

    def test_agent_cancels_active_post_processing_job(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            app = create_app(root, 'fixture')
            pid = app.state.projects.create('cancel upscale').id
            started, release = Event(), Event()
            def process(request, emit, cancelled, workspace):
                started.set()
                while not cancelled() and not release.wait(.01):
                    pass
                return []
            app.state.jobs.services['upscale'] = process
            def runner(cfg, key, system, transcript, folder, execute):
                result = execute(ChatAction(name='cancel_generation', arguments='{}'))
                self.assertTrue(result['ok'], result)
                return '업스케일 작업을 취소했습니다.'
            app.state.chat.runner = runner
            try:
                job = app.state.jobs.submit('upscale', pid, UpscaleRequest(project_id=pid))
                self.assertTrue(started.wait(3))
                app.state.chat.send(pid, ChatSend(request_id='cancel-upscale', message='업스케일 취소해줘', generation_kind='upscale'))
                self.assertEqual(app.state.jobs.wait_terminal(job.id).state, 'cancelled')
                self.assertEqual(app.state.projects.get(pid).results, [])
                self.assertFalse(list((root / 'temp').glob('*')))
            finally:
                release.set()
                app.state.queue.shutdown()
                app.state.jobs.shutdown()

    def test_explicit_commands_only(self):
        for message in ['이 이미지 2배로 업스케일해줘', '영상 60fps로 보간해줘', '이 영상 확대해줘', 'upscale this image']:
            self.assertIn('generate', allowed_actions(message), message)
        for message in ['업스케일할 수 있어?', '나중에 영상 보간해줘', '영상 보간하지 마', '"이 영상 업스케일해줘"',
                        '영상 업스케일 설정만 적용해줘', '이 영상 보간해줘. 아니 보간하지 마']:
            self.assertNotIn('generate', allowed_actions(message), message)
        self.assertIn('set_draft', allowed_actions('업스케일 설정을 2배로 적용해줘'))
        self.assertIn('add_item', allowed_actions('영상 보간을 목록에 추가해줘'))
        self.assertIn('cancel_generation', allowed_actions('보간 작업 취소해줘'))

    def test_agent_uses_same_job_and_retains_input_and_queue(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            app = create_app(root, 'fixture')
            pid = app.state.projects.create('agent upscale').id
            original = root / 'input.png'
            Image.new('RGB', (320, 180), 'red').save(original)
            source = MediaStore(app.state.projects).import_file(pid, original)
            seen = []
            def process(request, emit, cancelled, workspace):
                seen.append(request.model_dump())
                output = workspace / 'output.png'
                Image.new('RGB', (640, 360), 'red').save(output)
                return [SimpleNamespace(path=output, media_type='image/png', metadata={'width': 640, 'height': 360, 'operation': 'image'})]
            app.state.jobs.services['upscale'] = process
            payload = {'kind': 'upscale', 'request': {'operation': 'image', 'source_id': source.id, 'scale': 2}}
            def runner(cfg, key, system, transcript, folder, execute):
                result = execute(ChatAction(name='generate', arguments=json.dumps(payload)))
                self.assertTrue(result['ok'], result)
                return '이미지 업스케일 작업을 시작했습니다.'
            app.state.chat.runner = runner
            try:
                context = app.state.chat.actions.context(pid)
                self.assertEqual(context['upscale_media'][0]['id'], source.id)
                self.assertNotIn(str(root), json.dumps(context))
                view = app.state.chat.send(pid, ChatSend(request_id='upscale', message='이미지를 2배로 업스케일해줘', generation_kind='upscale'))
                record = next(m for m in view.conversation.messages if m.role == 'action')
                job = app.state.jobs.wait_terminal(json.loads(record.content)['result']['submitted_job'])
                self.assertEqual(job.state, 'completed', job.error)
                self.assertEqual(seen[0]['source_id'], source.id)
                app.state.chat.actions.execute(pid, ChatAction(name='add_item', arguments=json.dumps(payload)))
                self.assertEqual(app.state.queue.get(pid).items[0].kind, 'upscale')
                self.assertTrue(original.is_file())
            finally:
                app.state.queue.shutdown()
                app.state.jobs.shutdown()

"""00 must enqueue complete, folder-local video requests without an AI or GPU call."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import threading
import time
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from genesis.api.routes_chat import router as chat_router
from genesis.api.routes_queue import router as queue_router
from genesis.chat.service import ChatService
from genesis.contracts.queue import QueueEntryInput
from genesis.jobs.manager import JobManager
from genesis.jobs.queue import QueueManager
from genesis.storage.projects import ProjectStore
from genesis.storage.queue import QueueStore
from genesis.video.providers import VideoProviders


class FolderVideoBatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.assets = self.root/'arbitrary assets'
        self.app = FastAPI()
        self.app.include_router(chat_router)
        self.app.include_router(queue_router)
        self.projects = ProjectStore(self.root/'data')
        jobs = JobManager(self.root/'temp', {}, lambda *a: [])
        queue = QueueManager(QueueStore(self.projects), jobs)
        prompts = SimpleNamespace(lock=threading.Lock(), video_providers=VideoProviders())
        self.app.state.projects, self.app.state.queue, self.app.state.jobs = self.projects, queue, jobs
        self.app.state.video_providers = prompts.video_providers
        self.app.state.chat = ChatService(self.projects, queue, jobs, prompts)
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.projects = self.app.state.projects
        self.pid = self.projects.create('folder batch').id
        self.projects.save_request(self.pid, 'video', {
            'prompt': 'keep composer', 'negative_prompt': 'keep negative',
            'duration_seconds': 8, 'seed': 902,
            'resolution': {'preset': '720p', 'ratio': '9:16', 'target_mp': .30}})
        self.app.state.chat.runner = lambda *a, **k: self.fail('00 called an external agent')
        self.app.state.chat.scope_checker = lambda **k: self.fail('00 called external scope checking')
        self.headers = {'X-Genesis-Token': 'folder-test'}

    def tearDown(self):
        self.app.state.queue.shutdown()
        self.app.state.jobs.shutdown()
        self.client.__exit__(None, None, None)
        self.tmp.cleanup()

    def folder(self, name, numbers=(1, 2), filename='anything.md', color='blue'):
        folder = self.assets/name
        folder.mkdir(parents=True)
        document = ''
        for n in reversed(numbers):
            Image.new('RGB', (64, 48), color).save(folder/f'S{n:02d}.png')
            document += (f'## S{n:02d} · {name}\r\n\r\n**POSITIVE PROMPT**\r\n'
                f'```text\r\n  {name} exact {n}.\r\n[AUDIO] location sound.\r\n```\r\n'
                '**NEGATIVE PROMPT**\r\n```text\r\n  cuts, blur\r\n```\r\n')
        (folder/filename).write_bytes(document.encode('utf-8-sig'))
        (folder/'readme.txt').write_text('Unrelated notes without numbered prompts.', encoding='utf-8')
        return folder

    def send(self, request_id='batch', **extra):
        response = self.client.post(f'/projects/{self.pid}/chat', headers=self.headers,
            json={'message': '00', 'request_id': request_id,
                  'material_directory': str(self.assets), **extra})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_all_folders_exact_prompts_photos_settings_and_generate_all(self):
        a = self.folder('alpha', filename='renamed prompt file.MD')
        b = self.folder('nested/beta', filename='different.txt', color='red')
        before = self.projects.get(self.pid).requests
        view = self.send()
        items = view['queue']['items']
        self.assertEqual(len(items), 4)
        self.assertEqual([i['request']['prompt'] for i in items], [
            '  alpha exact 1.\r\n[AUDIO] location sound.\r\n',
            '  alpha exact 2.\r\n[AUDIO] location sound.\r\n',
            '  nested/beta exact 1.\r\n[AUDIO] location sound.\r\n',
            '  nested/beta exact 2.\r\n[AUDIO] location sound.\r\n'])
        for item, folder, n in zip(items, [a, a, b, b], [1, 2, 1, 2]):
            req = item['request']
            self.assertEqual(req['negative_prompt'], '  cuts, blur\r\n')
            self.assertEqual(req['duration_seconds'], 8)
            self.assertEqual(req['seed'], 902)
            self.assertEqual(req['resolution']['ratio'], '9:16')
            self.assertEqual(Path(req['start_image_path']).read_bytes(), (folder/f'S{n:02d}.png').read_bytes())
            self.assertEqual(item['state'], 'pending')
        self.assertEqual(self.projects.get(self.pid).requests, before)
        self.assertEqual(self.app.state.jobs.jobs, {})
        self.assertEqual(self.send()['queue']['items'], items)
        self.assertEqual(self.send('again')['queue']['items'], items)
        calls = []
        def generate(req, emit, cancelled, workspace):
            calls.append(req.model_dump(mode='json'))
            return ['cpu-fixture']
        self.app.state.jobs.services['video'] = generate
        self.app.state.jobs.publisher = lambda *a: ['saved-fixture']
        self.app.state.jobs.timing_publisher = None
        response = self.client.post(f'/projects/{self.pid}/queue/start', headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        deadline = time.monotonic()+8
        while self.app.state.queue.active_project and time.monotonic()<deadline:
            time.sleep(.01)
        result = self.app.state.queue.get(self.pid)
        self.assertEqual([i.state for i in result.items], ['completed']*4)
        self.assertEqual([r['prompt'] for r in calls], [i['request']['prompt'] for i in items])

    def test_missing_photo_rolls_back_every_folder_and_keeps_existing_queue(self):
        self.folder('alpha')
        broken = self.folder('broken')
        (broken/'S02.png').unlink()
        self.app.state.queue.add(self.pid, QueueEntryInput(kind='video', title='existing',
            request={'project_id': self.pid, 'prompt': 'previous queue item'}))
        queue_before = self.app.state.queue.get(self.pid).model_dump(mode='json')['items']
        before = self.projects.get(self.pid)
        view = self.send()
        self.assertEqual(view['queue']['items'], queue_before)
        self.assertEqual(view['conversation']['messages'][-1]['role'], 'error')
        self.assertIn('2', view['conversation']['messages'][-1]['content'])
        self.assertEqual(self.projects.get(self.pid).inputs, before.inputs)
        self.assertEqual(self.projects.get(self.pid).requests, before.requests)
        self.assertEqual(self.app.state.chat.materials.list(self.pid), [])

    def test_duplicate_scene_in_one_folder_is_rejected_without_changes(self):
        folder = self.folder('alpha')
        (folder/'second.md').write_bytes((folder/'anything.md').read_bytes())
        view = self.send()
        self.assertEqual(view['queue']['items'], [])
        self.assertEqual(view['conversation']['messages'][-1]['role'], 'error')
        self.assertEqual(self.projects.get(self.pid).inputs, [])

    def test_photo_activity_title_still_enqueues_videos(self):
        self.folder('사진 한 장 남기기')
        view = self.send()
        self.assertEqual(len(view['queue']['items']), 2)
        self.assertEqual([i['kind'] for i in view['queue']['items']], ['video', 'video'])

    def test_ambiguous_prompt_document_is_not_silently_skipped(self):
        folder = self.folder('alpha')
        (folder/'ambiguous.md').write_text('Source image: S01.png\nInput mode: image-to-video\n'
            '[SHOT] First scene.\n[SHOT] Second scene.\n', encoding='utf-8')
        view = self.send()
        self.assertEqual(view['queue']['items'], [])
        self.assertEqual(view['conversation']['messages'][-1]['role'], 'error')

    def test_directory_cannot_be_smuggled_into_an_ordinary_agent_message(self):
        self.folder('alpha')
        response = self.client.post(f'/projects/{self.pid}/chat', headers=self.headers,
            json={'message': 'write a prompt', 'request_id': 'ordinary',
                  'material_directory': str(self.assets)})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.projects.get(self.pid).inputs, [])


if __name__ == '__main__':
    unittest.main()

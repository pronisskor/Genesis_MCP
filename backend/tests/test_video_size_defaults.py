"""Resolution preferences change on admission, never from photo preparation."""
import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from genesis.api.app import create_app
from genesis.contracts.requests import ResolutionRequest, VideoRequest, GeneratedArtifact
from genesis.contracts.queue import QueueEntryInput
from genesis.chat.contracts import ChatAction
from genesis.storage.projects import ProjectStore, atomic_json
from PIL import Image


MANUAL = {'preset': '720p', 'ratio': '9:16', 'ratio_basis': 'video',
          'target_mp': 0.37, 'source_size_auto': False, 'source_size_explicit': False}


class VideoSizeDefaultsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.projects = ProjectStore(self.root)
        self.project = self.projects.create('size test')

    def tearDown(self):
        self.tmp.cleanup()

    def request(self, **extra):
        return VideoRequest(project_id=self.project.id, prompt='exact positive\r\n',
                            negative_prompt='exact negative\r\n', resolution=MANUAL, **extra)

    def test_exact_manual_size_roundtrip_is_separate_from_content_and_other_models(self):
        self.projects.video_sizes.remember(self.request())
        other = self.request(model_id='other-model', upscale_factor=1.5)
        self.projects.video_sizes.remember(other)
        reopened = ProjectStore(self.root)
        defaults = reopened.video_sizes.for_model()
        self.assertEqual(defaults, {'resolution': MANUAL, 'upscale_factor': 2})
        self.assertEqual(reopened.video_sizes.for_model('other-model')['upscale_factor'], 1.5)
        data = json.loads((self.root/'video-size-defaults.json').read_text())
        self.assertEqual(set(data['models']['ltx-2.3']), {'resolution', 'upscale_factor'})
        self.assertNotIn('prompt', json.dumps(data))
        self.assertEqual(reopened.create('new').requests['video'], defaults)
        defaults['resolution']['ratio'] = '2:1'
        self.assertEqual(reopened.video_sizes.for_model()['resolution']['ratio'], '9:16')

    def test_photo_modes_never_overwrite_last_fixed_size(self):
        self.projects.video_sizes.remember(self.request())
        for resolution in ({**MANUAL, 'source_size_auto': True, 'source_size_explicit': True,
                            'target_mp': None, 'ratio_basis': 'image'},
                           {**MANUAL, 'ratio_basis': 'image'}):
            self.projects.video_sizes.remember(self.request().model_copy(update={
                'resolution': ResolutionRequest(**resolution)}))
            self.assertEqual(self.projects.video_sizes.for_model()['resolution'], MANUAL)

    def test_get_preserves_manual_and_explicit_drafts_but_normalizes_old_automatic_in_memory(self):
        self.projects.video_sizes.remember(self.request())
        path = self.projects.directory(self.project.id)/'project.json'
        for resolution, expected in (({'source_size_auto': True, 'ratio_basis': 'image'}, MANUAL),
                ({**MANUAL, 'source_size_auto': True, 'source_size_explicit': True}, None),
                ({**MANUAL, 'ratio': '3:2'}, None)):
            draft = {'prompt': 'unchanged positive', 'negative_prompt': 'unchanged negative',
                     'seed': 77, 'duration_seconds': 19, 'start_image_path': 'unchanged.png',
                     'resolution': resolution}
            self.projects.save_request(self.project.id, 'video', draft)
            before = path.read_bytes()
            actual = self.projects.get(self.project.id).requests['video']
            self.assertEqual(actual['resolution'], expected or resolution)
            for key in ('prompt', 'negative_prompt', 'seed', 'duration_seconds', 'start_image_path'):
                self.assertEqual(actual[key], draft[key])
            self.assertEqual(path.read_bytes(), before)

    def test_bootstrap_requires_matching_completed_result_and_excludes_auto_and_newer_draft(self):
        path = self.projects.directory(self.project.id)/'project.json'
        raw = json.loads(path.read_text())
        raw['requests']['video'] = {'resolution': {**MANUAL, 'ratio': '2:1'}}
        raw['results'] = []
        for index, resolution, state in ((1, MANUAL, 'completed'),
                (2, {**MANUAL, 'source_size_auto': True}, 'completed'),
                (3, {**MANUAL, 'ratio': '3:2'}, 'failed')):
            job_id = f'{index:032x}'
            raw['results'].append({'id': job_id, 'job_id': job_id, 'path': 'output.mp4',
                'media_type': 'video/mp4', 'size_bytes': 1, 'sha256': '0'*64,
                'created_at': f'2026-10-18T00:00:0{index}+00:00', 'metadata': {'model_id': 'ltx-2.3'}})
            atomic_json(self.root/'logs'/'video-jobs'/(job_id+'.json'), {'job': {
                'id': job_id, 'project_id': self.project.id, 'kind': 'video', 'state': state,
                'finished_at': f'2026-10-18T00:00:0{index}+00:00'}, 'request': {'resolution': resolution}})
        atomic_json(path, raw)
        before = path.read_bytes()
        self.assertEqual(ProjectStore(self.root).video_sizes.for_model()['resolution'], MANUAL)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse((self.root/'video-size-defaults.json').exists())


class SizeAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app = create_app(self.root, 'owned-size-test')
        self.client = TestClient(self.app)
        self.client.headers['X-Genesis-Token'] = 'owned-size-test'
        self.projects = self.app.state.projects
        self.pid = self.projects.create('admission').id
        self.app.state.jobs.services['video'] = self.cpu_service
        self.release = threading.Event()

    def tearDown(self):
        self.release.set()
        self.app.state.queue.shutdown()
        self.app.state.jobs.shutdown()
        self.client.close()
        self.tmp.cleanup()

    def cpu_service(self, request, emit, cancelled, workspace):
        self.release.wait(3)
        media = workspace/'owned-cpu-fixture.mp4'
        media.write_bytes(b'CPU contract fixture, not real generated media')
        return [GeneratedArtifact(path=media, media_type='video/mp4')]

    def body(self, **extra):
        return {'project_id': self.pid, 'prompt': 'exact prompt', 'resolution': MANUAL, **extra}

    def test_draft_and_queue_preparation_do_not_store_defaults_and_busy_rejection_does_not_replace(self):
        body = self.body()
        self.assertEqual(self.client.put(f'/projects/{self.pid}/draft/video', json=body).status_code, 200)
        self.app.state.queue.add(self.pid, QueueEntryInput(kind='video', request=body))
        self.assertFalse((self.root/'video-size-defaults.json').exists())
        result = self.client.post('/jobs/video', json=body)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(self.projects.video_sizes.for_model()['resolution'], MANUAL)
        self.assertEqual(self.client.post('/jobs/video', json=self.body(resolution={**MANUAL, 'ratio': '3:2'})).status_code, 409)
        self.assertEqual(self.projects.video_sizes.for_model()['resolution'], MANUAL)
        self.release.set()
        self.assertEqual(self.app.state.jobs.wait_terminal(result.json()['id']).state, 'completed')

    def test_queue_and_internal_agent_use_same_admission_defaults(self):
        self.release.set()
        self.app.state.queue.add(self.pid, QueueEntryInput(kind='video', request=self.body()))
        self.app.state.queue.start(self.pid)
        self.app.state.queue.thread.join(5)
        self.assertFalse(self.app.state.queue.thread.is_alive())
        self.assertEqual(self.projects.video_sizes.for_model()['resolution'], MANUAL)
        changed = {**MANUAL, 'ratio': '3:2', 'target_mp': 0.53}
        raw = self.body(resolution=changed)
        raw.pop('project_id')
        self.app.state.chat.actions.execute(self.pid, ChatAction(name='generate', arguments=json.dumps({
            'kind': 'video', 'request': raw})))
        self.assertEqual(self.projects.video_sizes.for_model()['resolution'], changed)

    def test_executor_rejection_and_invalid_request_do_not_store_but_preference_write_failure_keeps_admission(self):
        self.assertEqual(self.client.post('/jobs/video', json=self.body(resolution={'ratio': 'bad'})).status_code, 422)
        with patch.object(self.app.state.jobs.executor, 'submit', side_effect=RuntimeError('owned unavailable')):
            with self.assertRaises(RuntimeError):
                self.app.state.jobs.submit('video', self.pid, VideoRequest(**self.body()))
        self.assertFalse((self.root/'video-size-defaults.json').exists())
        with patch.object(self.projects.video_sizes, 'remember', side_effect=OSError('owned preference unavailable')):
            result = self.client.post('/jobs/video', json=self.body())
        self.assertEqual(result.status_code, 200, result.text)
        self.release.set()
        self.assertEqual(self.app.state.jobs.wait_terminal(result.json()['id']).state, 'completed')


class MaterialSizeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app = create_app(self.root/'data', 'owned-material-size')
        self.projects = self.app.state.projects
        self.pid = self.projects.create('source and size').id
        self.projects.save_request(self.pid, 'video', {'resolution': MANUAL, 'seed': 987,
            'prompt': 'old', 'negative_prompt': 'old', 'duration_seconds': 17})
        self.positive = '[SHOT] Exact original\r\n[CAMERA] No rewrite.\r\n'
        self.negative = 'blur, motion artifacts\r\n'
        doc = self.root/'pack.md'
        doc.write_bytes(('# Video prompts\r\n## 02 Video\r\n- Source image: `2.png`\r\n**POSITIVE PROMPT**\r\n```text\r\n'+
            self.positive+'```\r\n**NEGATIVE PROMPT**\r\n```text\r\n'+self.negative+'```\r\n').encode())
        photo = self.root/'2.png'
        Image.new('RGB', (768, 1024), 'blue').save(photo)
        owner = self.projects.create('shared source').id
        self.projects.import_input(owner, photo)
        self.materials = self.app.state.chat.materials
        self.pack = self.materials.import_files(self.pid, [str(doc)])[0]
        self.source = {'material_id': self.pack['id'], 'document_id': next(
            f['id'] for f in self.pack['files'] if f['kind'] == 'document'), 'number': '2'}

    def tearDown(self):
        self.app.state.queue.shutdown()
        self.app.state.jobs.shutdown()
        self.tmp.cleanup()

    def test_input_only_and_batch_match_originals_without_changing_manual_size_or_submitting(self):
        actions = self.app.state.chat.actions
        body = {'kind': 'video', 'material_source': self.source, 'request': {}}
        actions.execute(self.pid, ChatAction(name='set_draft', arguments=json.dumps(body)))
        draft = self.projects.get(self.pid).requests['video']
        self.assertEqual(draft['resolution'], MANUAL)
        self.assertEqual((draft['prompt'], draft['negative_prompt']), (self.positive, self.negative))
        self.assertEqual((draft['seed'], draft['duration_seconds']), (987, 17))
        with Image.open(draft['start_image_path']) as image:
            self.assertEqual(image.size, (768, 1024))
        outcome = actions.execute(self.pid, ChatAction(name='add_material_items', arguments=json.dumps({
            'material_ids': [self.pack['id']], 'numbers': ['2'], 'kind': 'video', 'request': {}})))
        queue = self.app.state.queue.get(self.pid)
        self.assertEqual(len(queue.items), 1, str(outcome))
        request = queue.items[0].request
        self.assertEqual(request.resolution.model_dump(), MANUAL)
        self.assertEqual((request.prompt, request.negative_prompt), (self.positive, self.negative))
        self.assertEqual(self.app.state.jobs.jobs, {})
        self.assertFalse((self.root/'data'/'video-size-defaults.json').exists())

    def test_explicit_photo_size_patch_remains_explicit(self):
        request = self.app.state.chat.actions.entry(self.pid, {'kind': 'video',
            'material_source': self.source, 'request': {'resolution': {
                'source_size_auto': True, 'ratio_basis': 'image', 'target_mp': None}}}).request
        self.assertTrue(request.resolution.source_size_explicit)
        self.assertTrue(request.resolution.source_size_auto)
        self.assertEqual(request.prompt, self.positive)


if __name__ == '__main__':
    unittest.main()

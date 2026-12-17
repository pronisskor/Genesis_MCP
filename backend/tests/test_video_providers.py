"""Provider routing stays optional; saved requests never silently change engines."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import ValidationError
from genesis.api.app import create_app, VideoDraft
from genesis.contracts.requests import VideoRequest
from genesis.storage.projects import ProjectStore
from genesis.storage.queue import QueueStore
from genesis.video.providers import VideoProviders
from genesis.video.continuation import resolve_source
from genesis.contracts.projects import ResultRecord
from genesis.contracts.queue import QueueEntryInput


CAPABILITIES = {
    'input_mode': 'references', 'min_reference_images': 1, 'max_reference_images': 9,
    'negative_prompt': False, 'samplers': ['euler'],
    'duration': {'min': 5, 'max': 15, 'default': 12}, 'fps': 24,
    'frame_grid': {'modulus': 17, 'remainder': 5}, 'continuation': False, 'upscale': 2,
}


def addon(root):
    folder = root / 'fixture'
    folder.mkdir()
    manifest = folder / 'manifest.json'
    manifest.write_text(json.dumps({'id': 'fixture-video', 'label': 'Fixture video',
        'entrypoint': 'provider.py', 'capabilities': CAPABILITIES}), encoding='utf-8')
    (folder / 'provider.py').write_text(
        "def readiness(model_root):\n    return {'ready': True, 'reason': ''}\n"
        "class Service:\n"
        "    def __init__(self, model_root, workspace):\n        self.model_root=model_root; self.workspace=workspace\n"
        "    def generate(self, request, emit, cancelled):\n        return []\n"
        "    def release(self):\n        pass\n"
        "def build_service(model_root, workspace):\n    return Service(model_root, workspace)\n",
        encoding='utf-8')
    return manifest


def request(**values):
    return VideoRequest(project_id='p', prompt='scene', model_id='fixture-video',
                        **({'duration_seconds': 12, 'reference_image_paths': ['photo.png']} | values))


class VideoProviderTests(unittest.TestCase):
    def test_v2_gets_identical_keyword_runtime_and_v1_common_is_refused_before_import(self):
        from types import SimpleNamespace
        runtime = SimpleNamespace(mode='common', python_executable='selected-python', runtime_root='selected-root',
                                  identity_path='identity', identity_sha256='a' * 64)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = addon(root)
            providers = VideoProviders(root, runtime=runtime)
            # A legacy provider is rejected before its module can import private code.
            (manifest.parent / 'provider.py').write_text("raise RuntimeError('private import happened')", encoding='utf-8')
            self.assertFalse(providers.catalog(root)[1]['ready'])
            with self.assertRaisesRegex(ValueError, 'v2'):
                providers.build_service(request(), root, root / 'job')
            self.assertEqual(providers._modules, {})
            value = json.loads(manifest.read_text())
            manifest.write_text(json.dumps(value | {'provider_api_version': 2}))
            (manifest.parent / 'provider.py').write_text(
                "seen=[]\ndef readiness(model_root, *, runtime):\n    seen.append(runtime); return {'ready': True}\n"
                "def build_service(model_root, workspace, *, runtime):\n    seen.append(runtime); return runtime\n", encoding='utf-8')
            self.assertTrue(providers.catalog(root)[1]['ready'])
            self.assertIs(providers.build_service(request(), root, root / 'job'), runtime)
            module = providers._module(providers._addons()['fixture-video'])
            self.assertEqual(len(module.seen), 3)
            self.assertTrue(all(item is runtime for item in module.seen))

    def test_v2_legacy_context_is_explicit_and_v1_legacy_keeps_original_arguments(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = addon(root)
            providers = VideoProviders(root)
            self.assertEqual(providers.build_service(request(), root, root / 'legacy').workspace, root / 'legacy')
            value = json.loads(manifest.read_text())
            manifest.write_text(json.dumps(value | {'provider_api_version': 2}))
            (manifest.parent / 'provider.py').write_text(
                "def readiness(model_root, *, runtime):\n    return {'ready': runtime.mode == 'legacy'}\n"
                "def build_service(model_root, workspace, *, runtime):\n    return runtime\n", encoding='utf-8')
            self.assertEqual(providers.build_service(request(), root, root / 'v2').mode, 'legacy')

    def test_legacy_request_defaults_and_builtin_limits_are_preserved(self):
        value = VideoRequest(project_id='p', prompt='scene')
        self.assertEqual(value.model_id, 'ltx-2.3')
        self.assertEqual(value.reference_image_paths, [])
        for changes in ({'duration_seconds': 0}, {'end_image_path': 'end.png'},
                        {'sampler': 'bad'}, {'reference_image_paths': ['photo.png']}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                VideoRequest(project_id='p', prompt='scene', **changes)
        # Draft editing can still temporarily retain an end image alone.
        self.assertEqual(VideoDraft(project_id='p', end_image_path='end.png').end_image_path, 'end.png')
        with self.assertRaises(ValidationError):
            VideoDraft(project_id='p', duration_seconds=0)

    def test_removed_provider_request_and_queue_reopen_but_execution_refuses(self):
        with TemporaryDirectory() as tmp, patch.dict('os.environ', {}, clear=True):
            projects = ProjectStore(Path(tmp) / 'data')
            project = projects.create('saved')
            value = request().model_copy(update={'project_id': project.id})
            projects.save_request(project.id, 'video', value.model_dump(mode='json'))
            from genesis.contracts.queue import QueueRecord, QueueItem
            store = QueueStore(projects)
            store.save(QueueRecord(project_id=project.id, items=[QueueItem(id='item', kind='video', request=value)]))
            reopened = QueueStore(ProjectStore(Path(tmp) / 'data')).get(project.id)
            self.assertEqual(reopened.items[0].request.model_id, 'fixture-video')
            self.assertEqual(projects.get(project.id).requests['video']['duration_seconds'], 12)
            with self.assertRaisesRegex(ValueError, '설치'):
                VideoProviders().build_service(value, Path(tmp), Path(tmp) / 'job')

    def test_generic_capabilities_validate_roles_duration_negative_and_reference_count(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            addon(root)
            providers = VideoProviders(root)
            self.assertEqual(providers.validate(request())['id'], 'fixture-video')
            for changes in ({'duration_seconds': 4}, {'duration_seconds': 16}, {'fps': 30},
                            {'sampler': 'heun'}, {'negative_prompt': 'noise'},
                            {'start_image_path': 'start.png'}, {'end_image_path': 'end.png'},
                            {'reference_image_paths': []}, {'reference_image_paths': ['a'] * 10}):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    providers.validate(request(**changes))

    def test_discovery_is_lazy_catalog_is_light_and_removal_is_immediate(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = addon(root)
            providers = VideoProviders(root)
            self.assertEqual(providers.get('fixture-video')['label'], 'Fixture video')
            self.assertEqual(providers._modules, {})
            before = set(__import__('sys').modules)
            catalog = providers.catalog(root / 'models')
            self.assertEqual([v['id'] for v in catalog], ['ltx-2.3', 'fixture-video'])
            self.assertTrue(catalog[1]['ready'])
            self.assertNotIn('torch', set(__import__('sys').modules) - before)
            service = providers.build_service(request(), root / 'models', root / 'job')
            self.assertEqual(service.workspace, root / 'job')
            manifest.unlink()
            self.assertEqual(len(providers.catalog(root / 'models')), 1)
            with self.assertRaises(ValueError):
                providers.build_service(request(), root / 'models', root / 'job')

    def test_catalog_api_and_unknown_provider_rejection_before_reservation(self):
        with TemporaryDirectory() as tmp, patch.dict('os.environ', {}, clear=True):
            root = Path(tmp)
            app = create_app(root / 'data', 'test-token', video_addon_root=root / 'addons')
            # No lifespan is needed: this verifies the light HTTP contract only.
            client = TestClient(app)
            headers = {'X-Genesis-Token': 'test-token'}
            self.assertEqual([v['id'] for v in client.get('/video/models', headers=headers).json()], ['ltx-2.3'])
            self.assertEqual(len(client.get('/health', headers=headers).json()['video_models']), 1)
            project = app.state.projects.create('test')
            original_requests = app.state.projects.get(project.id).requests
            body = request().model_dump(mode='json')
            body['project_id'] = project.id
            response = client.post('/jobs/video', json=body, headers=headers)
            self.assertEqual(response.status_code, 422)
            self.assertIsNone(app.state.jobs.active_id)
            self.assertEqual(app.state.projects.get(project.id).requests, original_requests)
            app.state.jobs.shutdown()

    def test_provider_result_cannot_enter_builtin_continuation_even_when_removed(self):
        with TemporaryDirectory() as tmp:
            projects = ProjectStore(Path(tmp))
            project = projects.create('test')
            project.results.append(ResultRecord(id='a' * 32, job_id='b' * 32, path='absent.mp4',
                media_type='video/mp4', size_bytes=1, sha256='x', created_at='now',
                metadata={'model_id': 'fixture-video', 'continuation_enabled': False}))
            projects.save(project)
            with self.assertRaisesRegex(ValueError, '지원하지'):
                resolve_source(projects, project.id, 'a' * 32)

    def test_queue_references_require_owned_readable_photos_before_saving(self):
        from PIL import Image
        with TemporaryDirectory() as tmp, patch.dict('os.environ', {}, clear=True):
            root = Path(tmp)
            app = create_app(root / 'data', 'test-token')
            project = app.state.projects.create('references')
            photo = root / 'original.png'
            Image.new('RGB', (16, 16)).save(photo)
            owned = app.state.projects.import_input(project.id, photo)
            def entry(paths):
                value = request(reference_image_paths=paths).model_dump(mode='json')
                value['project_id'] = project.id
                return QueueEntryInput(kind='video', request=value)
            try:
                # Queue storage remains model-independent, including a removed provider.
                saved = app.state.queue.add(project.id, entry([owned]))
                self.assertEqual(saved.items[0].request.reference_image_paths, [owned])
                for path in (str(photo), '../original.png', str(root / 'missing.png')):
                    with self.subTest(path=path), self.assertRaises(ValueError):
                        app.state.queue.add(project.id, entry([path]))
                with self.assertRaises(ValueError):
                    app.state.queue.add_many(project.id, [entry([owned]), entry([str(photo)])])
                self.assertEqual(len(app.state.queue.get(project.id).items), 1)
                Path(owned).write_text('not an image', encoding='utf-8')
                with self.assertRaises((ValueError, OSError)):
                    app.state.queue.update(project.id, saved.items[0].id, entry([owned]))
                Path(owned).unlink()
                with self.assertRaises(ValueError):
                    app.state.queue.add(project.id, entry([owned]))
                self.assertTrue(photo.is_file())
            finally:
                app.state.queue.shutdown()
                app.state.jobs.shutdown()

    def test_app_provider_dispatch_holds_reservation_until_release_for_all_outcomes(self):
        """CPU-only fake media checks lifecycle ownership, not GPU generation or decoding."""
        from PIL import Image
        fixture_source = '''from threading import Event
entered = Event()
finish_generate = Event()
release_entered = Event()
finish_release = Event()
released = Event()
resource_started = False
constructed = 0
def readiness(model_root):
    return {'ready': True, 'reason': ''}
class Service:
    def __init__(self, model_root, workspace):
        global constructed
        constructed += 1
        self.workspace = workspace
    def generate(self, request, emit, cancelled):
        global resource_started
        from genesis.contracts.requests import GeneratedArtifact
        resource_started = True
        entered.set()
        emit({'phase': 'fixture_calculation', 'progress': 0.25})
        if not finish_generate.wait(5):
            raise RuntimeError('fixture generation gate timed out')
        if request.prompt == 'failure':
            raise RuntimeError('fixture calculation failure')
        output = self.workspace / 'fixture.mp4'
        output.write_bytes(b'CPU fixture, not a decoded video')
        return [GeneratedArtifact(path=output, media_type='video/mp4')]
    def release(self):
        global resource_started
        release_entered.set()
        if not finish_release.wait(5):
            raise RuntimeError('fixture release gate timed out')
        resource_started = False
        released.set()
def build_service(model_root, workspace):
    return Service(model_root, workspace)
'''
        for outcome, terminal in (('success', 'completed'), ('cancel', 'cancelled'), ('failure', 'failed')):
            with self.subTest(outcome=outcome), TemporaryDirectory() as tmp, patch.dict('os.environ', {}, clear=True):
                root = Path(tmp)
                addons = root / 'addons'
                addons.mkdir()
                manifest = addon(addons)
                (manifest.parent / 'provider.py').write_text(fixture_source, encoding='utf-8')
                app = create_app(root / 'data', 'test-token', model_root=root / 'models', video_addon_root=addons)
                client = TestClient(app)
                headers = {'X-Genesis-Token': 'test-token'}
                project = app.state.projects.create('lifecycle')
                photo = root / 'photo.png'
                Image.new('RGB', (16, 16)).save(photo)
                owned = app.state.projects.import_input(project.id, photo)
                body = request(reference_image_paths=[owned]).model_dump(mode='json')
                body.update(project_id=project.id, prompt=outcome)
                registry = app.state.video_providers
                # Construction may configure the service, but must not start resources.
                registry.build_service(VideoRequest(**body), root / 'models', root / 'probe')
                module = registry._module(registry._addons()['fixture-video'])
                self.assertEqual(module.constructed, 1)
                self.assertFalse(module.resource_started)
                self.assertFalse(module.entered.is_set())
                try:
                    response = client.post('/jobs/video', json=body, headers=headers)
                    self.assertEqual(response.status_code, 200, response.text)
                    job_id = response.json()['id']
                    self.assertTrue(module.entered.wait(2))
                    self.assertTrue(module.resource_started)
                    if outcome == 'cancel':
                        self.assertEqual(client.post(f'/jobs/{job_id}/cancel', headers=headers).status_code, 200)
                    module.finish_generate.set()
                    self.assertTrue(module.release_entered.wait(2))
                    self.assertFalse(module.released.is_set())
                    self.assertEqual(app.state.jobs.active_id, job_id)
                    self.assertNotIn(app.state.jobs.get(job_id).state, {'completed', 'failed', 'cancelled'})
                    busy = client.post('/jobs/video', json=body, headers=headers)
                    self.assertEqual(busy.status_code, 409, busy.text)
                    module.finish_release.set()
                    finished = app.state.jobs.wait_terminal(job_id)
                    self.assertEqual(finished.state, terminal)
                    self.assertTrue(module.released.is_set())
                    self.assertFalse(module.resource_started)
                    self.assertIsNone(app.state.jobs.active_id)
                    results = app.state.projects.get(project.id).results
                    self.assertEqual(len(results), 1 if outcome == 'success' else 0)
                    if results:
                        self.assertEqual(results[0].metadata['model_id'], 'fixture-video')
                        self.assertFalse(results[0].metadata['continuation_enabled'])
                    # The same public route can reserve and complete the next job.
                    body['prompt'] = 'success'
                    following = client.post('/jobs/video', json=body, headers=headers)
                    self.assertEqual(following.status_code, 200, following.text)
                    self.assertEqual(app.state.jobs.wait_terminal(following.json()['id']).state, 'completed')
                    self.assertIsNone(app.state.jobs.active_id)
                    self.assertFalse(list((root / 'data' / 'temp').iterdir()))
                finally:
                    module.finish_generate.set()
                    module.finish_release.set()
                    app.state.queue.shutdown()
                    app.state.jobs.shutdown()


if __name__ == '__main__':
    unittest.main()

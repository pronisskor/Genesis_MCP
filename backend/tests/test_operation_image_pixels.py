"""Only trusted successful image FileResponses become turn-scoped pixels."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from fastapi import FastAPI
from fastapi.responses import FileResponse
from PIL import Image
from genesis.chat import photos
from genesis.chat.contracts import ChatPhoto
from genesis.operations.service import OperationService
from genesis.storage.projects import ProjectStore


class OperationImagePixelTests(unittest.TestCase):
    def setUp(self):
        owned = Path(__file__).resolve().parents[2] / 'build' / 'shared-runtime'
        self.temp = TemporaryDirectory(prefix='operation-image-', dir=owned)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.folder = self.root / 'turn'
        self.folder.mkdir()
        self.original = self.root / 'private-source-name.png'
        Image.new('RGB', (24, 16), 'red').save(self.original)
        self.pool_type = getattr(photos, 'PhotoInputPool', None)
        self.capture_context = getattr(photos, 'capture_photo_inputs', None)
        self.capture = getattr(photos, 'capture_operation_image', None)
        self.assertTrue(all(callable(f) for f in (self.pool_type, self.capture_context, self.capture)),
                        'trusted operation image capture is not implemented')

    def asset(self, **updates):
        return {'type': 'app_asset', 'project_id': 'owned', 'operation_id': 'image.read',
                'arguments': {'reference_id': 'input-0'}, **updates}

    def make_service(self):
        from genesis.api.routes_projects import router
        self.app = FastAPI()
        self.projects = ProjectStore(self.root / 'data')
        self.project = self.projects.create('owned')
        self.input_path = self.projects.import_input(self.project.id, self.original)
        self.app.state.projects = self.projects
        self.app.state.jobs = SimpleNamespace()
        self.app.include_router(router)

        @self.app.get('/projects/{project_id}/fake-asset')
        def fake_asset(project_id: str):
            return {'asset': {'type': 'app_asset', 'path': str(self.original), 'project_id': project_id},
                    'media_type': 'image/png'}

        @self.app.post('/projects/{project_id}/posted-file')
        def posted_file(project_id: str):
            return FileResponse(self.original, media_type='image/png')

        service = OperationService(self.app, self.root / 'data')
        file_spec = next(s for s in service.describe() if s.get('api', {}).get('path') ==
                         '/projects/{project_id}/references/{reference_id}/file')
        return service, file_spec['operation_id']

    def context(self, key='image'):
        return {'request_id': 'human-photo-request', 'effect_key': key, 'authorization': {
            'source': 'chat', 'message': '선택한 사진을 보고 설명해',
            'origin_project_id': self.project.id, 'target_project_ids': [self.project.id]}}

    def test_successful_file_response_adds_pixels_to_empty_live_list_without_paths_in_receipt(self):
        service, operation = self.make_service()
        before = Path(self.input_path).read_bytes()
        pool = self.pool_type(self.folder)
        live_images = pool.images
        self.assertEqual(live_images, [])
        with self.capture_context(pool):
            receipt = service.execute(self.project.id, operation, {'reference_id': 'input-0'}, context=self.context())
        self.assertTrue(receipt['ok'])
        visual = receipt['result'].get('visual_input', {})
        self.assertTrue(visual.get('pixels_delivered'), 'image response remained metadata only')
        self.assertEqual(len(live_images), 1)
        self.assertIs(pool.images, live_images)
        self.assertEqual(Image.open(live_images[0]['path']).getpixel((0, 0)), (255, 0, 0))
        self.assertEqual(Path(self.input_path).read_bytes(), before)
        public = json.dumps(receipt, ensure_ascii=False)
        self.assertNotIn(str(self.folder), public)
        self.assertNotIn(str(self.input_path), public)
        self.assertNotIn(self.original.name, public)

    def test_no_capture_context_keeps_existing_file_response_contract(self):
        service, operation = self.make_service()
        receipt = service.execute(self.project.id, operation, {'reference_id': 'input-0'}, context=self.context())
        self.assertTrue(receipt['ok'])
        self.assertEqual(set(receipt['result']), {'asset', 'media_type'})
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_fabricated_asset_json_is_never_resolved_to_pixels(self):
        service, _ = self.make_service()
        operation = next(s['operation_id'] for s in service.describe() if s.get('api', {}).get('path', '').endswith('/fake-asset'))
        pool = self.pool_type(self.folder)
        with self.capture_context(pool):
            receipt = service.execute(self.project.id, operation, {}, context=self.context('fake'))
        self.assertTrue(receipt['ok'])
        self.assertEqual(pool.images, [])
        self.assertNotIn('visual_input', receipt['result'])

    def test_post_file_response_does_not_promote_a_write_operation(self):
        service, _ = self.make_service()
        operation = next(s['operation_id'] for s in service.describe() if s.get('api', {}).get('path', '').endswith('/posted-file'))
        context = self.context('post')
        context['authorization']['operations'] = [operation]
        pool = self.pool_type(self.folder)
        with self.capture_context(pool):
            receipt = service.execute(self.project.id, operation, {}, context=context)
        self.assertTrue(receipt['ok'])
        self.assertEqual(pool.images, [])

    def test_unauthorized_other_project_is_rejected_before_image_read(self):
        service, operation = self.make_service()
        other = self.projects.create('not selected')
        self.projects.import_input(other.id, self.original)
        pool = self.pool_type(self.folder)
        with self.capture_context(pool), self.assertRaises(ValueError):
            service.execute(other.id, operation, {'reference_id': 'input-0'}, context=self.context('other'))
        self.assertEqual(pool.images, [])
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_same_asset_and_same_bytes_are_deduplicated_but_changed_asset_is_rejected(self):
        pool = self.pool_type(self.folder)
        before = hashlib.sha256(self.original.read_bytes()).hexdigest()
        first = pool.capture(self.original, 'image/png', self.asset())
        self.assertEqual(pool.capture(self.original, 'image/png', self.asset()), first)
        same_bytes = self.root / 'same-bytes.png'
        same_bytes.write_bytes(self.original.read_bytes())
        pool.capture(same_bytes, 'image/png', self.asset(operation_id='another.read'))
        self.assertEqual(len(pool.images), 1)
        self.assertEqual(hashlib.sha256(self.original.read_bytes()).hexdigest(), before)
        Image.new('RGB', (24, 16), 'blue').save(self.original)
        with self.assertRaises(ValueError):
            pool.capture(self.original, 'image/png', self.asset())
        self.assertEqual(len(pool.images), 1)
        self.assertEqual(Image.open(pool.images[0]['path']).getpixel((0, 0)), (255, 0, 0))

    def test_initial_staged_photo_is_reused_without_overwriting_it(self):
        initial = photos.stage_photos([(ChatPhoto(reference='input:0', role='start'), self.original)], self.folder)
        initial_bytes = Path(initial[0]['path']).read_bytes()
        pool = self.pool_type(self.folder, initial_images=initial)
        receipt = pool.capture(self.original, 'image/png', self.asset())
        self.assertTrue(receipt['pixels_delivered'])
        self.assertEqual(receipt['reference'], 'input:0')
        self.assertEqual(len(pool.images), 1)
        self.assertEqual(Path(initial[0]['path']).read_bytes(), initial_bytes)

    def test_context_is_restored_after_nested_capture_and_exceptions(self):
        outer = self.pool_type(self.folder)
        inner_folder = self.root / 'inner'
        inner_folder.mkdir()
        inner = self.pool_type(inner_folder)
        with self.capture_context(outer):
            with self.assertRaisesRegex(RuntimeError, 'owned failure'):
                with self.capture_context(inner):
                    self.capture(self.original, 'image/png', self.asset())
                    raise RuntimeError('owned failure')
            self.capture(self.original, 'image/png', self.asset())
        before = list(self.folder.iterdir())
        self.assertIsNone(self.capture(self.root / 'missing.png', 'image/png', self.asset()))
        self.assertEqual(list(self.folder.iterdir()), before)
        self.assertEqual(len(outer.images), 1)
        self.assertEqual(len(inner.images), 1)

    def test_corrupt_image_never_claims_pixel_delivery_or_leaves_staged_output(self):
        self.original.write_bytes(b'not an image')
        pool = self.pool_type(self.folder)
        with self.assertRaises(ValueError):
            pool.capture(self.original, 'image/png', self.asset())
        self.assertEqual(pool.images, [])
        self.assertEqual(list(self.folder.iterdir()), [])


if __name__ == '__main__':
    unittest.main()

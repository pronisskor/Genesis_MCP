import hashlib
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from fastapi.testclient import TestClient
from PIL import Image
from genesis.api.app import create_app
from genesis.contracts.queue import QueueEntryInput
from genesis.contracts.upscale import UpscaleRequest, target_size
from genesis.upscale.timeline import output_times


class UpscaleTransparencyTests(unittest.TestCase):
    def test_palette_and_rgb_transparency_survive_image_preparation(self):
        from genesis.upscale.worker import prepare_image
        for mode, color, transparent in [('P', 0, 0), ('RGB', (255, 0, 0), (255, 0, 0))]:
            with self.subTest(mode=mode):
                encoded = BytesIO()
                Image.new(mode, (16, 16), color).save(encoded, format='PNG', transparency=transparent)
                encoded.seek(0)
                with Image.open(encoded) as original:
                    rgb, alpha = prepare_image(original, (32, 32))
                    self.assertEqual(rgb.mode, 'RGB')
                    self.assertIsNotNone(alpha)
                    self.assertEqual(alpha.size, (32, 32))
                    self.assertEqual(alpha.getextrema(), (0, 0))

    def test_rgba_alpha_and_opaque_images(self):
        from genesis.upscale.worker import prepare_image
        rgb, alpha = prepare_image(Image.new('RGBA', (16, 16), (20, 30, 40, 80)), (32, 32))
        self.assertEqual(rgb.getpixel((0, 0)), (20, 30, 40))
        self.assertEqual(alpha.getextrema(), (80, 80))
        _, opaque = prepare_image(Image.new('RGB', (16, 16), 'red'), (32, 32))
        self.assertIsNone(opaque)


class UpscaleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.original = self.root / 'original.png'
        Image.new('RGBA', (320, 180), (20, 70, 160, 80)).save(self.original)
        self.digest = hashlib.sha256(self.original.read_bytes()).hexdigest()
        self.app = create_app(self.root / 'data', 'test')
        self.client = TestClient(self.app, headers={'X-Genesis-Token': 'test'})
        self.pid = self.app.state.projects.create('upscale').id

    def tearDown(self):
        self.app.state.queue.shutdown()
        self.app.state.jobs.shutdown()
        self.tmp.cleanup()

    def imported(self):
        response = self.client.post(f'/projects/{self.pid}/upscale/media', json={'path': str(self.original)})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_owned_import_is_also_a_reference_photo(self):
        value = self.imported()
        self.assertEqual((value['width'], value['height']), (320, 180))
        self.assertEqual(len(self.app.state.projects.get(self.pid).inputs), 1)
        self.assertEqual(self.client.get(f'/projects/{self.pid}/references').json()['total'],1)
        other = self.app.state.projects.create('other').id
        invalid = {'project_id': other, 'source_id': value['id']}
        response = self.client.post('/jobs/upscale', json=invalid)
        self.assertEqual(response.status_code, 422)
        self.assertIsNone(self.app.state.jobs.active_id)
        self.assertEqual(hashlib.sha256(self.original.read_bytes()).hexdigest(), self.digest)

    def test_draft_restart_and_queue_roundtrip(self):
        value = self.imported()
        body = {'project_id': self.pid, 'source_id': value['id'], 'quality': 'ultra', 'scale': 3}
        response = self.client.put(f'/projects/{self.pid}/draft/upscale', json=body)
        self.assertEqual(response.status_code, 200, response.text)
        entry = QueueEntryInput(kind='upscale', request=body)
        self.app.state.queue.add(self.pid, entry)
        restored = self.app.state.projects.get(self.pid).requests['upscale']
        self.assertEqual(restored['scale'], 3)
        self.assertEqual(self.app.state.queue.get(self.pid).items[0].request.source_id, value['id'])

    def test_invalid_source_kind_empty_and_unknown_rejected_before_execution(self):
        value = self.imported()
        for body in [{'project_id': self.pid}, {'project_id': self.pid, 'source_id': '../x'},
                     {'project_id': self.pid, 'source_id': value['id'], 'operation': 'video'},
                     {'project_id': self.pid, 'source_id': value['id'], 'width': 1}]:
            response = self.client.post('/jobs/upscale', json=body)
            self.assertEqual(response.status_code, 422, response.text)
        self.assertIsNone(self.app.state.jobs.active_id)

    def test_original_file_and_path_not_exposed_in_media_records(self):
        value = self.imported()
        self.assertNotIn('path', value)
        listed = self.client.get(f'/projects/{self.pid}/upscale/media').json()
        self.assertEqual(listed[0]['id'], value['id'])
        self.assertEqual(hashlib.sha256(self.original.read_bytes()).hexdigest(), self.digest)

    def test_aspect_size_and_video_even_pixels(self):
        req = UpscaleRequest(project_id=self.pid, sizing='size', width=1000, height=1000)
        self.assertEqual(target_size(req, 320, 180), (1000, 562))
        req.operation = 'video'
        w, h = target_size(req, 321, 181)
        self.assertEqual((w % 2, h % 2), (0, 0))
        with self.assertRaises(ValueError): target_size(req, 2000, 2000)

    def test_fractional_fps_and_short_last_interval(self):
        times = list(output_times('1.001', '60000/1001'))
        self.assertEqual(len(times), 60)
        self.assertEqual(times[0], 0)
        self.assertLess(times[-1], 1.001)
        self.assertTrue(all(a < b for a, b in zip(times, times[1:])))
        self.assertEqual(len(list(output_times('0.101', 30))), 4)

if __name__ == '__main__':
    unittest.main()

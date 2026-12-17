import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from fastapi.testclient import TestClient
from genesis.api.app import create_app


class ManagedModelsTests(unittest.TestCase):
    def test_explicit_installation_location_is_used_without_user_settings(self):
        with TemporaryDirectory() as folder:
            data = Path(folder) / 'new-data'
            models = Path(folder) / 'separate-model-store'
            with TestClient(create_app(data, 'test-session', model_root=models)) as client:
                response = client.get('/settings', headers={'X-Genesis-Token': 'test-session'})
                self.assertEqual(response.json()['model_root'], str(models.resolve()))
                self.assertFalse(data.exists())

    def test_user_settings_cannot_replace_app_managed_models(self):
        with TemporaryDirectory() as folder:
            data = Path(folder) / 'data'
            data.mkdir()
            old = {'model_root': str(Path(folder) / 'wrong'), 'image_support_root': 'wrong-support'}
            saved = data / 'settings.json'
            saved.write_text(json.dumps(old), encoding='utf-8')
            expected = str((data / 'models').resolve())
            with TestClient(create_app(data, 'test-session')) as client:
                headers = {'X-Genesis-Token': 'test-session'}
                response = client.get('/settings', headers=headers)
                self.assertEqual(response.json()['model_root'], expected)
                self.assertIsNone(response.json()['image_support_root'])
                rejected = client.put('/settings', json=old, headers=headers)
                self.assertEqual(rejected.status_code, 403)
                self.assertEqual(client.get('/settings', headers=headers).json()['model_root'], expected)
                self.assertEqual(json.loads(saved.read_text(encoding='utf-8')), old)

    def test_missing_image_models_are_not_reported_ready(self):
        with TemporaryDirectory() as folder:
            data = Path(folder) / 'not-created'
            with TestClient(create_app(data, 'test-session')) as client:
                health = client.get('/health', headers={'X-Genesis-Token': 'test-session'}).json()
                self.assertIn('image_ready', health)
                self.assertFalse(health.get('image_ready'))
                self.assertEqual(len(health['image_models']['missing']), 3)
                self.assertFalse(data.exists())


if __name__ == '__main__':
    unittest.main()

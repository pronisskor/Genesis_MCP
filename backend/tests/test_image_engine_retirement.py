import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from pydantic import ValidationError
from genesis.api.app import create_app
from genesis.contracts.requests import ImageRequest
from genesis.runtime.engines import engine_root


class ImageEngineRetirementTests(unittest.TestCase):
    def test_only_supported_image_requests_are_accepted(self):
        request={'project_id':'test','prompt':'A quiet garden','width':256,'height':256}
        self.assertEqual(ImageRequest(**request).model_id,'z-image-turbo')
        for patch_value in [{'model_id':'qwen-image-2.1'},{'qwen':{}},{'qwen':None},{'width':257},{'width':4096}]:
            with self.subTest(patch=patch_value),self.assertRaises(ValidationError):ImageRequest(**{**request,**patch_value})

    def test_catalog_routes_and_schema_do_not_offer_retired_engine(self):
        with tempfile.TemporaryDirectory() as folder,patch.dict('os.environ',{'GENESIS_RELEASE_TRACK':'base'}):
            app=create_app(Path(folder),'retirement-test')
            with TestClient(app,headers={'X-Genesis-Token':'retirement-test'}) as client:
                self.assertEqual([row['id'] for row in client.get('/image/models').json()],['z-image-turbo'])
                self.assertEqual(client.get('/image/qwen/settings').status_code,404)
                self.assertEqual(client.put('/image/qwen/settings',json={}).status_code,404)
                self.assertEqual(client.post('/jobs/image',json={'project_id':'test','prompt':'garden','model_id':'qwen-image-2.1'}).status_code,422)
                schema=client.get('/openapi.json').json()
                self.assertNotIn('QwenOptions',schema['components']['schemas'])
                self.assertNotIn('qwen',schema['components']['schemas']['ImageRequest']['properties'])
                self.assertNotIn('/image/qwen',json.dumps(schema))
                self.assertNotIn('qwen_settings',vars(app.state._state)) if hasattr(app.state._state,'__dict__') else self.assertNotIn('qwen_settings',app.state._state)

    def test_internal_retired_engine_is_not_resolved(self):
        with self.assertRaises(ValueError):engine_root('qwen')
        self.assertEqual(engine_root('h3').name,'h3')

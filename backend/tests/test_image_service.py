import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image
from genesis.contracts.requests import ImageRequest
from genesis.image.service import ImageService
from ltx_py_engine.contracts.engine_adapter_types import EngineCancelled


class ImageServiceTests(unittest.TestCase):
    def test_cancel_before_setup_never_loads_models(self):
        with TemporaryDirectory() as tmp:
            service = ImageService(model_root=Path(tmp), workspace=Path(tmp) / "jobs")
            with self.assertRaises(EngineCancelled):
                service.generate(ImageRequest(project_id="p", prompt="image"), lambda e: None, lambda: True)
            self.assertFalse(service.workspace.exists())

    def test_different_requests_reach_loader_and_outputs_are_verified(self):
        # GPU work is replaced at the loader boundary; PNG decoding and saving stay real.
        class FixtureLoader:
            def generate(self, request, emit, cancelled):
                yield Image.new("RGB", (request.width, request.height), "red" if request.prompt == "red" else "blue")
            def release(self):
                pass
        with TemporaryDirectory() as tmp:
            service = ImageService(model_root=Path(tmp), workspace=Path(tmp) / "jobs", loader=FixtureLoader())
            first = service.generate(ImageRequest(project_id="p", prompt="red", width=256, height=256), lambda e: None, lambda: False)
            second = service.generate(ImageRequest(project_id="p", prompt="blue", width=256, height=256), lambda e: None, lambda: False)
            self.assertNotEqual(first[0].path, second[0].path)
            with Image.open(first[0].path) as image:
                self.assertEqual(image.getpixel((0, 0)), (255, 0, 0))
            with Image.open(second[0].path) as image:
                self.assertEqual(image.getpixel((0, 0)), (0, 0, 255))

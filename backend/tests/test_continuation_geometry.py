"""Regression for the double-crop zoom, through the real job image preparer."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

import numpy as np
from PIL import Image
from pydantic import ValidationError

from genesis.contracts.requests import VideoRequest
from genesis.video.adapter import build_engine_request
from ltx_py_engine.generation.ltx_common.conditioning import I2VConditioning, T2VConditioning
from ltx_py_engine.generation.ltx_common.gguf_job import Ltx8GbJobPreparer

PROFILE = 'continuation-source-geometry-v1'


def image_fixture(folder, width, height):
    # Independent coordinate colors and high contrast border catch crop/zoom.
    y, x = np.indices((height, width))
    rgb = np.stack((x % 251, y % 241, (x//11+y//7) % 239), axis=-1).astype(np.uint8)
    rgb[:8] = (255, 0, 0); rgb[-8:] = (0, 255, 0)
    rgb[:, :8] = (0, 0, 255); rgb[:, -8:] = (255, 255, 0)
    path = folder/'source.png'
    Image.fromarray(rgb).save(path)
    return path, rgb


def prepare(folder, source, width, height, profile=PROFILE, mode='i2v'):
    inputs = {'width': width, 'height': height, 'genesis_resolution_resolved': True,
              'duration_seconds': 2, 'fps': 24, 'seed': 190, 'video_mode': mode,
              'image_condition_strength': 1.0}
    if mode == 'i2v': inputs['input_image'] = str(source)
    if profile is not None: inputs['image_preprocess_profile'] = profile
    conditioning = (I2VConditioning() if mode == 'i2v' else T2VConditioning()).build(inputs)
    # No models: memory estimation is the only substituted boundary.
    estimator = SimpleNamespace(estimate=lambda **values: SimpleNamespace(apply=lambda schedule: schedule))
    memory = SimpleNamespace(schedule=object(), set_schedule=lambda schedule: None)
    preparer = Ltx8GbJobPreparer(input_resolver=Path, estimator=estimator, memory_manager=memory)
    return preparer.prepare({'job_id': 'geometry', 'kind': 'video.generate', 'profile': '8gb',
                             'inputs': inputs, 'output': {'prefix': 'geometry'}},
                            conditioning, folder/'jobs', SimpleNamespace(bundle_id='cpu-no-model'))


class ContinuationGeometryTests(unittest.TestCase):
    def test_stage2_preserves_full_source_pixels_landscape_portrait_and_square(self):
        # A return to the ordinary 2MP center crop must fail this assertion.
        for width, height in ((1472, 832), (832, 1472), (1024, 1024)):
            with self.subTest(size=(width, height)), TemporaryDirectory() as tmp:
                folder = Path(tmp); source, rgb = image_fixture(folder, width, height)
                prepared = prepare(folder, source, width, height)
                actual = np.load(prepared.stage2_start_image.with_suffix('.guide.npy'), allow_pickle=False)
                np.testing.assert_array_equal(actual, rgb.astype(np.float32)/np.float32(255))
                self.assertEqual(prepared.start_image_strength, 1.0)

    def test_stage1_downsample_keeps_full_frame_instead_of_cropping_borders(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp); source, rgb = image_fixture(folder, 1472, 832)
            prepared = prepare(folder, source, 1472, 832)
            actual = np.load(prepared.stage1_start_image.with_suffix('.guide.npy'), allow_pickle=False)
            values = rgb.astype(np.float32)/np.float32(255)
            expected = (values[0::2, 0::2]+values[0::2, 1::2]+values[1::2, 0::2]+values[1::2, 1::2])/4
            np.testing.assert_allclose(actual, expected, rtol=0, atol=1e-7)

    def test_unknown_profile_is_rejected_instead_of_silently_using_crop(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp); source, _ = image_fixture(folder, 256, 256)
            with self.assertRaisesRegex(ValueError, 'profile'):
                prepare(folder, source, 256, 256, profile='continuation-typo')

    def test_continuation_profile_is_not_used_for_text_generation(self):
        with TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, 'i2v'):
                prepare(Path(tmp), None, 256, 256, mode='t2v')

    def test_source_dimensions_must_match_final_output(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp); source, _ = image_fixture(folder, 512, 256)
            with self.assertRaisesRegex(ValueError, 'dimensions'):
                prepare(folder, source, 256, 256)

    def test_execution_metadata_identifies_the_actual_geometry_profile(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp); source, _ = image_fixture(folder, 256, 256)
            prepared = prepare(folder, source, 256, 256)
            self.assertEqual(prepared.execution_metadata().get('imagePreprocessProfile'), PROFILE)

    def test_ordinary_public_request_cannot_enable_internal_continuation_profile(self):
        with self.assertRaises(ValidationError):
            VideoRequest(project_id='p', prompt='move', image_preprocess_profile=PROFILE)
        ordinary = build_engine_request(VideoRequest(project_id='p', prompt='move', start_image_path='start.png'), job_id='j')
        self.assertNotIn('image_preprocess_profile', ordinary['inputs'])


if __name__ == '__main__':
    import torch
    torch.set_num_threads(2)
    unittest.main()

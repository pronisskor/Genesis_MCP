"""H3 continuation through the real API, media verification and result store."""
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from PIL import Image

from genesis.api.app import create_app
from genesis.contracts.requests import GeneratedArtifact
from genesis.resolution import resolve_resolution, source_size
from genesis.upscale.service import ffmpeg_path
from genesis.video.continuation import scan_video
from test_continuation import digest


def clip(folder, name, color, shape):
    path = folder / f'{name}.mp4'
    subprocess.run([str(ffmpeg_path()), '-hide_banner', '-loglevel', 'error', '-nostdin',
                    '-f', 'lavfi', '-i', f'color=c={color}:s={shape[0]}x{shape[1]}:r=24',
                    '-f', 'lavfi', '-i', 'anullsrc=r=32000:cl=stereo',
                    '-t', str(25/24), '-frames:v', '25', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
                    '-c:a', 'aac', '-threads', '2', str(path)],
                   check=True, capture_output=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return path


class MinimaxContinuationTests(unittest.TestCase):
    def test_existing_h3_result_continues_at_its_original_geometry(self):
        self.verify_result((1440, 832), 1.5)

    def test_continuation_reuses_original_resolution_at_mp_rounding_boundary(self):
        self.verify_result((256, 128), 2, {'target_mp': .01, 'ratio_basis': 'video', 'selected_ratio': '16:9'})

    def test_continuation_reuses_original_photo_size_at_mp_rounding_boundary(self):
        self.verify_result((64, 224), 1.2, {'target_mp': .01, 'ratio_basis': 'image',
            'selected_ratio': '16:9', 'source_width': 100, 'source_height': 480})

    def verify_result(self, shape, factor, resolution=None):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = create_app(root / 'data', 'minimax-continuation-test', model_root=root / 'models')
            with TestClient(app, headers={'X-Genesis-Token': 'minimax-continuation-test'}) as client:
                project = app.state.projects.create('H3 continuation')
                source = clip(root, 'source', 'red', shape)
                original = app.state.results.publish(project.id, 'a'*32, [GeneratedArtifact(
                    path=source, media_type='video/mp4', metadata={
                        'model_id': 'minimax-h3', 'continuation_enabled': False, 'upscale_factor': factor,
                        'resolution': resolution})])[0]
                request = {'project_id': project.id, 'source_result_id': original.id,
                           'prompt': 'The actor looks up.', 'duration_seconds': 5, 'seed': 79}
                info = client.get(f'/projects/{project.id}/video/continuation/{original.id}')
                self.assertEqual(info.status_code, 200, info.text)
                self.assertEqual((info.json()['width'], info.json()['height']), shape)
                for invalid in ({'duration_seconds': 4}, {'sampler': 'heun'}, {'negative_prompt': 'blur'}):
                    refused = client.post('/jobs/video/continue', json={**request, **invalid})
                    self.assertEqual(refused.status_code, 422, refused.text)

                def generate(body, emit, cancelled):
                    self.assertEqual((body.model_id, body.fps, body.sampler, body.seed), ('minimax-h3', 24, 'euler', 79))
                    self.assertEqual(len(body.reference_image_paths), 1)
                    frame = body.reference_image_paths[0]
                    with Image.open(frame) as last:
                        self.assertGreater(last.getpixel((0, 0))[0], 200)
                    plan = resolve_resolution(body.resolution, source_size(frame), upscale_factor=body.upscale_factor, minimum_dimension=32)
                    self.assertEqual((plan.final_width, plan.final_height), shape)
                    segment = clip(Path(frame).parent, 'segment', 'blue', shape)
                    details = scan_video(segment, lambda: False)
                    self.assertEqual(details['audio_sample_rate'], 32000)
                    return [GeneratedArtifact(path=segment, media_type='video/mp4',
                        metadata={**details, 'media_validation': details})]

                service = Mock(generate=generate)
                provider = {'id': 'minimax-h3', 'label': 'MiniMax H3', 'capabilities': {'continuation': False}}
                with patch.object(app.state.video_providers, 'validate', return_value=provider), \
                        patch.object(app.state.video_providers, 'build_service', return_value=service):
                    response = client.post('/jobs/video/continue', json=request)
                    self.assertEqual(response.status_code, 200, response.text)
                    job = app.state.jobs.wait_terminal(response.json()['id'])
                    self.assertEqual(job.state, 'completed', job.error)
                service.release.assert_called_once()
                joined = app.state.projects.get(project.id).results[-1]
                self.assertEqual(joined.metadata['model_id'], 'minimax-h3')
                self.assertEqual(joined.metadata['continuation']['source_result_id'], original.id)
                output = scan_video(joined.path, lambda: False)
                self.assertEqual(output['frame_count'], 50)
                self.assertEqual(joined.metadata['frame_count'], 50)
                self.assertEqual(joined.metadata['duration_seconds'], output['duration_seconds'])
                self.assertEqual(joined.metadata['media_validation']['audio_sample_rate'], 48000)
                self.assertEqual(digest(original.path), original.sha256)

"""CPU service fixtures preserve identity across media operations, not SDK/GPU claims."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from genesis.contracts.projects import ResultRecord
from genesis.contracts.upscale import MediaInfo, UpscaleRequest
from genesis.contracts.cut_edit import CutRequest
from genesis.storage.projects import ProjectStore
from genesis.upscale.service import UpscaleService
from genesis.cut_edit.service import CutService


class VideoProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.projects = ProjectStore(self.root / 'data')
        self.project = self.projects.create('identity')

    def tearDown(self):
        self.temp.cleanup()

    def source(self, metadata):
        self.project.results = [ResultRecord(id='a' * 32, job_id='b' * 32, path=str(self.root / 'source.mp4'),
            media_type='video/mp4', size_bytes=1, sha256='x', created_at='now', metadata=metadata)]
        self.projects.save(self.project)
        return self.project.results[0]

    def test_upscale_and_interpolation_keep_provider_identity_but_use_actual_media_facts(self):
        identities = ({'model_id': 'fixture-video', 'model_label': 'Fixture video', 'continuation_enabled': False}, {})
        for identity in identities:
            source = self.source({**identity, 'width': 999, 'height': 888, 'fps': 99})
            for operation in ('video', 'interpolate'):
                with self.subTest(identity=identity, operation=operation):
                    service = UpscaleService(self.projects)
                    folder = self.root / (operation + ('-provider' if identity else '-legacy'))
                    folder.mkdir()
                    size = (64, 32) if operation == 'video' else (32, 16)
                    fps = 24 if operation == 'video' else 48
                    before = MediaInfo(id='result:' + source.id, name='source', media_type='video',
                        width=32, height=16, fps=24, duration=2, frame_count=48, has_audio=False)
                    after = MediaInfo(id='', name='output', media_type='video', width=size[0], height=size[1],
                        fps=fps, duration=2, frame_count=fps * 2, has_audio=False)
                    request = UpscaleRequest(project_id=self.project.id, source_id='result:' + source.id,
                        operation=operation, target_fps=48)
                    def worker(command, workspace, cancelled, emit, **kwargs):
                        payload = json.loads(Path(command[-1]).read_text(encoding='utf-8'))
                        Path(payload['output']).write_bytes(b'CPU fixture')
                        return {'width': 1234, 'fps': 1234}
                    with patch.object(service.media, 'validate', return_value=(Path(source.path), before, size)), \
                            patch('genesis.upscale.service.readiness', return_value={'ready': True}), \
                            patch('genesis.upscale.service.owned_process', side_effect=worker), \
                            patch('genesis.upscale.service.inspect_media', return_value=after):
                        artifact = service.generate(request, lambda event: None, lambda: False, folder)[0]
                    self.assertEqual((artifact.metadata['width'], artifact.metadata['height'], artifact.metadata['fps']), (*size, fps))
                    for key, value in identity.items():
                        self.assertEqual(artifact.metadata[key], value)
                    if not identity:
                        self.assertTrue(all(key not in artifact.metadata for key in ('model_id', 'model_label', 'continuation_enabled')))
                    self.assertEqual(artifact.metadata['operation'], operation)

    def test_cut_render_keeps_identity_and_legacy_shape_without_copying_source_media_facts(self):
        identities = ({'model_id': 'fixture-video', 'model_label': 'Fixture video', 'continuation_enabled': False}, {})
        for identity in identities:
            with self.subTest(identity=identity):
                source_result = self.source({**identity, 'width': 999, 'height': 888, 'fps': 99, 'duration_seconds': 15})
                service = CutService(self.projects)
                request = CutRequest(project_id=self.project.id, source_id='source', operation='render',
                    analysis_id='analysis', edit_id='edit', edit_version=1)
                source = {'id': 'source', 'result_id': source_result.id}
                edit = {'id': 'edit', 'version': 1}
                output = self.root / 'cut.mp4'
                output.write_bytes(b'CPU render fixture')
                actual = {'width': 64, 'height': 32, 'fps': 24, 'duration_seconds': 1.5, 'operation': 'cut'}
                with patch.object(service.store, 'validate', return_value=source), \
                        patch.object(service.store, 'source_path', return_value=Path(source_result.path)), \
                        patch.object(service.store, 'read', return_value=edit), \
                        patch('genesis.cut_edit.render.render', return_value=(output, dict(actual))):
                    artifact = service.generate(request, lambda event: None, lambda: False, self.root)[0]
                self.assertEqual({key: artifact.metadata[key] for key in actual}, actual)
                for key, value in identity.items():
                    self.assertEqual(artifact.metadata[key], value)
                if not identity:
                    self.assertEqual(artifact.metadata, actual)


if __name__ == '__main__':
    unittest.main()

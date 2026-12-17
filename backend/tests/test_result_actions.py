from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from genesis.storage.result_naming import build_result_basename
from genesis.storage.projects import ProjectStore
from genesis.storage.results import ResultStore
from genesis.contracts.requests import GeneratedArtifact


class CompactResultTests(unittest.TestCase):
    def test_more_than_100_shared_names_preserve_all_originals(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);projects=ProjectStore(root/'data');project=projects.create('New')
            source=root/'source.png';source.write_bytes(b'new image')
            export=root/'export';export.mkdir()
            for n in range(1,102):(export/f'Genesis_Img_{n:03d}.png').write_bytes(b'user original')
            result=ResultStore(projects).publish(project.id,'new',[GeneratedArtifact(path=source,media_type='image/png')],output_directory=str(export))[0]
            self.assertEqual(Path(result.path).name,'Genesis_Img_102.png')
            for n in range(1,102):self.assertEqual((export/f'Genesis_Img_{n:03d}.png').read_bytes(),b'user original')

    def test_six_short_names_ignore_project_and_timestamp(self):
        for kind, tag, extension in (
            ('이미지생성', 'Img', '.png'), ('영상생성', 'Vid', '.mp4'),
            ('이미지업스케일', 'ImgUp', '.png'), ('영상이어만들기', 'Ext', '.mp4'),
            ('영상보간', 'Interp', '.mp4'), ('영상업스케일', 'VidUp', '.mp4')):
            for project, year in [('한글 프로젝트', 2026), ('Other project', 2027)]:
                with self.subTest(kind=kind, project=project):
                    self.assertEqual(build_result_basename(project, kind, 12,
                        datetime(year, 1, 1, tzinfo=timezone.utc), extension),
                        f'Genesis_{tag}_012{extension}')

    def test_shared_export_collision_reserves_next_number_without_overwrite(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp); projects = ProjectStore(root/'data')
            a, b = projects.create('A'), projects.create('B')
            source = root/'source.png'; source.write_bytes(b'original')
            artifact = GeneratedArtifact(path=source, media_type='image/png')
            results = ResultStore(projects); export = root/'export'
            first = results.publish(a.id, 'one', [artifact], output_directory=str(export))[0]
            source.write_bytes(b'different')
            second = results.publish(b.id, 'two', [artifact], output_directory=str(export))[0]
            self.assertEqual(Path(first.path).name, 'Genesis_Img_001.png')
            self.assertEqual(Path(second.path).name, 'Genesis_Img_002.png')
            self.assertEqual((export/'Genesis_Img_001.png').read_bytes(), b'original')
            self.assertEqual((export/'Genesis_Img_002.png').read_bytes(), b'different')

    def test_selected_result_is_stable_input_and_video_draft_survives_reopen(self):
        from PIL import Image
        from fastapi.testclient import TestClient
        from scope_fixtures import create_app
        with TemporaryDirectory() as tmp:
            root = Path(tmp); app = create_app(root/'data', 'test')
            with TestClient(app) as client:
                client.headers['X-Genesis-Token'] = 'test'
                project = app.state.projects.create('Test')
                source = root/'source.png'; Image.new('RGB', (96,64), 'blue').save(source)
                record = ResultStore(app.state.projects).publish(project.id, 'one',
                    [GeneratedArtifact(path=source, media_type='image/png')])[0]
                selected = client.post(f'/projects/{project.id}/references/result-{record.id}/select')
                self.assertEqual(selected.status_code, 200)
                path = Path(selected.json()['path'])
                self.assertNotEqual(path, Path(record.path))
                self.assertEqual(path.read_bytes(), source.read_bytes())
                draft = {'project_id':project.id, 'prompt':'Keep this prompt', 'seed':190,
                         'duration_seconds':2, 'start_image_path':str(path), 'end_image_path':None}
                self.assertEqual(client.put(f'/projects/{project.id}/draft/video', json=draft).status_code,200)
                reopened = ProjectStore(root/'data').get(project.id)
                self.assertIn(str(path), reopened.inputs)
                self.assertEqual(reopened.requests['video']['prompt'], draft['prompt'])
                self.assertEqual(reopened.requests['video']['start_image_path'], str(path))
                self.assertFalse(app.state.jobs.jobs)
                foreign = app.state.projects.create('Other')
                self.assertEqual(client.post(f'/projects/{foreign.id}/references/result-{record.id}/select').status_code,404)

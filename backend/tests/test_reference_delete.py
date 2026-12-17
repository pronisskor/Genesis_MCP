"""Reference-library deletion must not destroy stable work/photo links."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient
from PIL import Image
from genesis.api.app import create_app
from genesis.contracts.projects import ResultRecord


class ReferenceDeleteTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.app = create_app(self.root / 'app', 'test')
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.client.headers['X-Genesis-Token'] = 'test'
        self.project = self.app.state.projects.create('Delete library')
        self.route = f'/projects/{self.project.id}'
        self.sources = []
        self.paths = []
        for n in range(3):
            source = self.root / f'photo-{n}.png'
            Image.new('RGB', (64, 128), (n * 50, 100, 200)).save(source)
            self.sources.append(source)
            self.paths.append(self.app.state.projects.import_input(self.project.id, source))

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp.cleanup()

    def delete(self, reference):
        return self.client.delete(self.route + '/references/' + reference)

    def test_input_deletion_preserves_indices_work_and_files(self):
        draft = {'project_id': self.project.id, 'prompt': '[SHOT] A', 'negative_prompt': 'B',
                 'start_image_path': self.paths[0], 'end_image_path': self.paths[1]}
        self.assertEqual(self.client.put(self.route + '/draft/video', json=draft).status_code, 200)
        self.assertEqual(self.client.post(self.route + '/queue/items', json={'kind': 'video', 'request': draft}).status_code, 200)
        directory = self.app.state.projects.directory(self.project.id)
        # Persisted attachment references must continue pointing at their original input positions.
        conversation = directory / 'conversation.json'
        conversation.write_text(json.dumps({'attachments': ['input:0', 'input:1']}), encoding='utf8')
        protected = [*self.sources, *map(Path, self.paths), directory / 'queue.json', conversation]
        hashes = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in protected}
        before = self.app.state.projects.get(self.project.id)
        answer = self.delete('input-0')
        self.assertEqual(answer.status_code, 200, answer.text)
        saved = answer.json()['project']
        self.assertEqual(saved['inputs'], before.inputs)
        self.assertEqual(saved['requests'], before.requests)
        self.assertEqual(saved['input_metadata'], before.input_metadata)
        self.assertEqual(saved['hidden_reference_ids'], [], 'shared removals leave project records intact')
        self.assertEqual(self.client.get(self.route + '/references?q=photo-0').json()['total'], 0)
        self.assertEqual({str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in protected}, hashes)
        self.assertEqual(self.client.get(self.route + '/inputs/0/file').status_code, 200)
        self.assertEqual(self.client.get(self.route + '/references/input-0/file').content, Path(self.paths[0]).read_bytes())

    def test_hidden_selection_rejected_and_duplicate_delete_idempotent(self):
        self.assertEqual(self.delete('input-0').status_code, 200)
        self.assertEqual(self.delete('input-00').status_code, 200)
        self.assertEqual(self.client.post(self.route + '/references/input-00/select').status_code, 409)
        self.assertEqual(self.client.post(self.route + '/references/input-1/select').status_code, 200)
        saved = self.app.state.projects.get(self.project.id)
        self.assertEqual(saved.hidden_reference_ids, [])
        self.assertEqual(saved.inputs, self.paths)

    def test_unknown_foreign_and_external_paths_rejected_without_write(self):
        before = self.app.state.projects.get(self.project.id).model_dump(mode='json')
        for reference in ('input-99', 'unknown', 'result-foreign'):
            self.assertEqual(self.delete(reference).status_code, 404)
        self.assertEqual(self.app.state.projects.get(self.project.id).model_dump(mode='json'), before)
        self.client.headers.pop('X-Genesis-Token')
        self.assertEqual(self.delete('input-0').status_code, 401)
        self.client.headers['X-Genesis-Token'] = 'test'
        project = self.app.state.projects.get(self.project.id)
        project.inputs.append(str(self.sources[0]))
        self.app.state.projects.save(project)
        self.assertEqual(self.delete('input-3').status_code, 422)
        self.assertEqual(self.app.state.projects.get(self.project.id).hidden_reference_ids, [])

    def test_result_deletion_preserves_gallery_and_file(self):
        directory = self.app.state.projects.directory(self.project.id) / 'results'
        directory.mkdir()
        file = directory / 'made.png'
        Image.new('RGB', (64, 64)).save(file)
        project = self.app.state.projects.get(self.project.id)
        result = ResultRecord(id='made', job_id='cpu', path=str(file), media_type='image/png',
                              size_bytes=file.stat().st_size, sha256=hashlib.sha256(file.read_bytes()).hexdigest(), created_at=project.created_at)
        project.results.append(result)
        self.app.state.projects.save(project)
        before = file.read_bytes()
        self.assertEqual(self.delete('result-made').status_code, 200)
        self.assertEqual(file.read_bytes(), before)
        self.assertEqual(self.client.get(self.route + '/results').json(), [result.model_dump(mode='json')])
        self.assertEqual(self.client.get(self.route + '/results/made/file').status_code, 200)
        self.assertEqual(self.client.post(self.route + '/references/result-made/select').status_code, 409)
        self.assertNotIn('result-made', [r['id'] for r in self.client.get(self.route + '/references').json()['items']])

    def test_search_pagination_and_restart_exclude_hidden(self):
        self.assertEqual(self.delete('input-1').status_code, 200)
        listing = self.client.get(self.route + '/references?limit=1').json()
        self.assertEqual(listing['total'], 2)
        self.assertEqual(len(listing['items']), 1)
        self.assertEqual(self.client.get(self.route + '/references?q=photo-1').json()['total'], 0)
        other = create_app(self.root / 'app', 'test')
        with TestClient(other) as c:
            c.headers['X-Genesis-Token'] = 'test'
            self.assertEqual(c.get(self.route).json()['hidden_reference_ids'], [])
            self.assertEqual(c.get(self.route + '/references').json()['total'], 2)

    def test_legacy_default_and_new_import_remain_compatible(self):
        file = self.app.state.projects.directory(self.project.id) / 'project.json'
        raw = json.loads(file.read_text(encoding='utf8'))
        raw.pop('hidden_reference_ids', None)
        file.write_text(json.dumps(raw), encoding='utf8')
        self.assertEqual(self.client.get(self.route).json()['hidden_reference_ids'], [])
        self.assertEqual(self.delete('input-0').status_code, 200)
        new_path = self.app.state.projects.import_input(self.project.id, self.sources[0])
        saved = self.app.state.projects.get(self.project.id)
        self.assertEqual(saved.inputs, [*self.paths, new_path])
        self.assertEqual(saved.hidden_reference_ids, [])
        self.assertIn('input-3', [r['source_reference_id'] for r in self.client.get(self.route + '/references').json()['items']])


if __name__ == '__main__':
    unittest.main()

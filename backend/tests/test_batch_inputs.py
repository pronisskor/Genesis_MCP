from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from genesis.storage.projects import ProjectStore


class BatchInputTests(unittest.TestCase):
    def test_multiple_photos_preserve_selection_order_names_and_originals_after_reopen(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = [root / name for name in ('02.png', "01's.jpg", '03.webp')]
            for n, file in enumerate(files):
                file.write_bytes(f'original-{n}'.encode())
            store = ProjectStore(root / 'data')
            p = store.create('batch')
            paths = store.import_inputs(p.id, files)
            fresh = ProjectStore(root / 'data').get(p.id)
            self.assertEqual(fresh.inputs, paths)
            self.assertEqual([fresh.input_metadata[path]['name'] for path in paths], [f.name for f in files])
            for n, path in enumerate(paths):
                self.assertEqual(Path(path).read_bytes(), files[n].read_bytes())
                self.assertNotEqual(Path(path), files[n])

    def test_missing_photo_validates_entire_batch_before_copy(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = root / 'first.png'
            first.write_bytes(b'original')
            store = ProjectStore(root / 'data')
            p = store.create('batch')
            with self.assertRaises(FileNotFoundError):
                store.import_inputs(p.id, [first, root / 'missing.png'])
            self.assertEqual(store.get(p.id).inputs, [])
            self.assertEqual(list(store.directory(p.id).glob('inputs/*')), [])
            self.assertEqual(first.read_bytes(), b'original')

    def test_copy_or_save_failure_removes_only_new_copies(self):
        import shutil
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'photo.png'
            source.write_bytes(b'original')
            store = ProjectStore(root / 'data')
            p = store.create('batch')
            prior = store.import_input(p.id, source)
            project_file = store.directory(p.id) / 'project.json'
            before = project_file.read_bytes()
            original_copy = shutil.copyfile
            count = 0
            def failing_copy(a, b):
                nonlocal count
                count += 1
                if count == 2:
                    Path(b).write_bytes(b'partial')
                    raise OSError('fixture copy failure')
                return original_copy(a, b)
            for mocked in (patch('genesis.storage.projects.shutil.copyfile', side_effect=failing_copy),
                           patch.object(store, 'save', side_effect=OSError('fixture save failure'))):
                with mocked, self.assertRaises(OSError):
                    store.import_inputs(p.id, [source, source])
                self.assertEqual(project_file.read_bytes(), before)
                self.assertEqual(list(store.directory(p.id).glob('inputs/*')), [Path(prior)])
                self.assertEqual(source.read_bytes(), b'original')

    def test_batch_http_contract_requires_images_and_keeps_single_import(self):
        from fastapi.testclient import TestClient
        from genesis.api.app import create_app
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = [root / 'a.png', root / 'b.jpg']
            for f in files:
                f.write_bytes(b'fixture')
            app = create_app(root / 'data', 'fixture-session')
            with TestClient(app) as client:
                headers = {'X-Genesis-Token': 'fixture-session'}
                p = client.post('/projects', json={'name': 'batch'}, headers=headers).json()
                route = f"/projects/{p['id']}/inputs"
                response = client.post(route + '/batch', json={'paths': [str(f) for f in files]}, headers=headers)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(len(response.json()['paths']), 2)
                for body in ({'paths': []}, {'paths': [str(root / 'bad.exe')]}, {'paths': [str(files[0])], 'extra': 1}):
                    rejected = client.post(route + '/batch', json=body, headers=headers)
                    self.assertIn(rejected.status_code, (400, 422))
                self.assertEqual(len(app.state.projects.get(p['id']).inputs), 2)
                self.assertEqual(client.post(route, json={'path': str(files[0])}, headers=headers).status_code, 200)


if __name__ == '__main__':
    unittest.main()

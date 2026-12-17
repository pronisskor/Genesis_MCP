import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from genesis.api.app import create_app
from genesis.contracts.projects import ResultRecord
from genesis.runtime.generation import legacy_context
from genesis.storage.h3_project_views import project_views


class H3DeleteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        with patch.dict(os.environ, GENESIS_RELEASE_TRACK='minimax-h3-16gb'):
            self.app = create_app(Path(self.tmp.name), 'owned-test', runtime=legacy_context())
        self.store = self.app.state.projects
        self.a, self.b = self.store.create('A'), self.store.create('B')
        self.ra, self.rb = self.output(self.a, 'one'), self.output(self.b, 'two')
        self.client = TestClient(self.app, headers={'X-Genesis-Token': 'owned-test'})
        self.route = f'/projects/{self.a.id}/h3/results/{self.ra.id}'

    def tearDown(self):
        self.app.state.queue.shutdown()
        self.app.state.jobs.shutdown()
        self.client.close()
        self.tmp.cleanup()

    def output(self, project, name):
        file = self.store.directory(project.id) / 'results' / (name + '.mp4')
        file.parent.mkdir(parents=True, exist_ok=True)
        content = ('owned video ' + name).encode()
        file.write_bytes(content)
        result = ResultRecord(id=name, job_id='fixture-' + name, path=str(file),
            media_type='video/mp4', size_bytes=len(content), sha256=hashlib.sha256(content).hexdigest(),
            created_at=project.created_at, metadata={'model_id': 'minimax-h3'})
        current = self.store.get(project.id)
        current.results.append(result)
        self.store.save(current)
        return result

    def test_deletes_actual_file_and_view_but_keeps_other_and_export(self):
        export = Path(self.tmp.name) / 'separate-copy.mp4'
        export.write_bytes(Path(self.ra.path).read_bytes())
        value = self.store.get(self.a.id)
        value.results[0].metadata['export_path'] = str(export)
        self.store.save(value)
        views = project_views(self.app)
        self.assertEqual(views.view(self.a.id)['h3_results_total'], 1)
        other = Path(self.rb.path).read_bytes()
        response = self.client.delete(self.route)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()['file_deleted'])
        self.assertFalse(Path(self.ra.path).exists())
        self.assertEqual(views.view(self.a.id)['h3_results_total'], 0)
        self.assertEqual(Path(self.rb.path).read_bytes(), other)
        self.assertTrue(export.is_file())
        self.assertFalse(list(Path(self.ra.path).parent.glob('.h3-delete-*')))
        self.assertEqual(self.client.get(f'/projects/{self.a.id}/results/{self.ra.id}/file').status_code, 404)
        self.assertEqual(self.client.delete(self.route).status_code, 404)

    def test_no_request_is_no_change_and_authentication_is_required(self):
        record = self.store.directory(self.a.id) / 'project.json'
        before = record.read_bytes()
        self.assertEqual(self.client.get(f'/projects/{self.a.id}/h3-view').status_code, 200)
        self.assertEqual(record.read_bytes(), before)
        response = self.client.delete(self.route, headers={'X-Genesis-Token': 'wrong'})
        self.assertEqual(response.status_code, 401)
        self.assertTrue(Path(self.ra.path).exists())

    def test_foreign_id_and_foreign_path_are_rejected(self):
        self.assertEqual(self.client.delete(f'/projects/{self.b.id}/h3/results/{self.ra.id}').status_code, 404)
        value = self.store.get(self.a.id)
        value.results[0].path = self.rb.path
        self.store.save(value)
        self.assertEqual(self.client.delete(self.route).status_code, 422)
        self.assertTrue(Path(self.rb.path).exists())
        self.assertTrue(Path(self.ra.path).exists())

    def test_alias_from_another_manifest_is_protected(self):
        other = self.store.get(self.b.id)
        other.results.append(self.ra.model_copy(update={'id': 'alias'}))
        self.store.save(other)
        self.assertEqual(self.client.delete(self.route).status_code, 422)
        self.assertTrue(Path(self.ra.path).exists())

    def test_changed_file_is_not_deleted(self):
        Path(self.ra.path).write_bytes(b'externally replaced file')
        self.assertEqual(self.client.delete(self.route).status_code, 422)
        self.assertTrue(Path(self.ra.path).exists())

    def test_save_failure_restores_video(self):
        before = Path(self.ra.path).read_bytes()
        with patch.object(self.store, 'save', side_effect=PermissionError('owned save failure')):
            self.assertEqual(self.client.delete(self.route).status_code, 409)
        self.assertEqual(Path(self.ra.path).read_bytes(), before)
        self.assertEqual(len(self.store.get(self.a.id).results), 1)

    def test_unlink_failure_restores_video_and_record_then_retry_works(self):
        unlink = Path.unlink
        def fail_staged(path, *args, **kwargs):
            if path.name.startswith('.h3-delete-'):
                raise PermissionError('owned file lock')
            return unlink(path, *args, **kwargs)
        with patch.object(Path, 'unlink', fail_staged):
            self.assertEqual(self.client.delete(self.route).status_code, 409)
        self.assertTrue(Path(self.ra.path).is_file())
        self.assertEqual(len(self.store.get(self.a.id).results), 1)
        self.assertEqual(self.client.delete(self.route).status_code, 200)

    def test_busy_same_project_is_protected_other_project_is_not_blocked(self):
        self.app.state.jobs.active_id = 'owned-busy'
        self.app.state.jobs.jobs['owned-busy'] = SimpleNamespace(project_id=self.a.id)
        self.assertEqual(self.client.delete(self.route).status_code, 409)
        self.app.state.jobs.jobs['owned-busy'].project_id = self.b.id
        self.assertEqual(self.client.delete(self.route).status_code, 200)
        self.app.state.jobs.active_id = None
        self.app.state.jobs.jobs.clear()

    def test_non_h3_shared_result_is_not_deleted(self):
        value = self.store.get(self.a.id)
        value.results[0].metadata['model_id'] = 'ltx-2.3'
        self.store.save(value)
        self.assertEqual(self.client.delete(self.route).status_code, 422)
        self.assertTrue(Path(self.ra.path).exists())

    def test_already_missing_file_removes_stale_record(self):
        Path(self.ra.path).unlink()
        response = self.client.delete(self.route)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()['file_deleted'])
        self.assertEqual(self.store.get(self.a.id).results, [])

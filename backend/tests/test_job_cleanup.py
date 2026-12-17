"""Real Windows reader locks at the owned workspace cleanup boundary; CPU only."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from genesis.jobs.manager import JobManager, BusyError
from ltx_py_engine.contracts.engine_adapter_types import EngineCancelled


def terminal(manager, identity):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        job = manager.get(identity)
        if job.state in {'completed', 'failed', 'cancelled'}:
            return job
        time.sleep(.01)
    raise AssertionError('CPU cleanup fixture did not reach terminal state')


class JobCleanupTests(unittest.TestCase):
    def test_reader_lock_retries_without_releasing_reservation_for_any_outcome(self):
        import shutil
        remove = shutil.rmtree
        for outcome in ('completed', 'cancelled', 'failed'):
            with self.subTest(outcome=outcome), TemporaryDirectory() as tmp:
                entered, finish, locked = threading.Event(), threading.Event(), threading.Event()
                def generate(request, emit, cancelled, workspace):
                    (workspace / 'startup.log').write_text('CPU fixture', encoding='utf-8')
                    entered.set()
                    if not finish.wait(2):
                        raise RuntimeError('fixture gate timed out')
                    if request == 'failed':
                        raise ValueError('original calculation failure')
                    if cancelled():
                        raise EngineCancelled('fixture cancellation')
                    return ['artifact']
                def observed_remove(path, *args, **kwargs):
                    try:
                        return remove(path, *args, **kwargs)
                    except PermissionError:
                        locked.set()
                        raise
                manager = JobManager(Path(tmp) / 'temp', {'image': generate}, lambda *a: ['saved-result'])
                held = None
                try:
                    with patch('genesis.jobs.manager.shutil.rmtree', side_effect=observed_remove):
                        job = manager.submit('image', 'fixture', outcome)
                        self.assertTrue(entered.wait(2))
                        workspace = manager.workspace / job.id
                        held = (workspace / 'startup.log').open('rb')
                        held.read()
                        if outcome == 'cancelled':
                            manager.cancel(job.id)
                        finish.set()
                        self.assertTrue(locked.wait(2), 'Expected the real Windows shared-delete denial')
                        self.assertEqual(manager.active_id, job.id)
                        self.assertNotIn(manager.get(job.id).state, {'completed', 'cancelled', 'failed'})
                        with self.assertRaises(BusyError):
                            manager.submit('image', 'fixture', 'completed')
                        held.close(); held = None
                        completed = terminal(manager, job.id)
                        self.assertEqual(completed.state, outcome)
                        self.assertFalse(workspace.exists())
                        self.assertIsNone(manager.active_id)
                        self.assertEqual(completed.output_ids, ['saved-result'] if outcome == 'completed' else [])
                        following = manager.submit('image', 'fixture', 'completed')
                        self.assertEqual(terminal(manager, following.id).state, 'completed')
                finally:
                    if held is not None:
                        held.close()
                    finish.set()
                    manager.shutdown()

    def test_persistent_reader_lock_reports_failed_and_preserves_published_outputs(self):
        with TemporaryDirectory() as tmp:
            entered, finish = threading.Event(), threading.Event()
            def generate(request, emit, cancelled, workspace):
                (workspace / 'submission.json').write_text('{}', encoding='utf-8')
                entered.set()
                if not finish.wait(2):
                    raise RuntimeError('fixture gate timed out')
                return ['artifact']
            rolled_back = []
            manager = JobManager(Path(tmp) / 'temp', {'image': generate}, lambda *a: ['saved-result'],
                                 rollback=lambda *a: rolled_back.append(True))
            held = None
            try:
                with patch('genesis.jobs.manager.CLEANUP_RETRY_SECONDS', .15):
                    job = manager.submit('image', 'fixture', {})
                    self.assertTrue(entered.wait(2))
                    workspace = manager.workspace / job.id
                    held = (workspace / 'submission.json').open('rb')
                    held.read(); finish.set()
                    failed = terminal(manager, job.id)
                    self.assertEqual(failed.state, 'failed')
                    self.assertIn('임시 파일 정리', failed.error)
                    self.assertEqual(failed.output_ids, ['saved-result'])
                    self.assertIsNotNone(failed.saved_at)
                    self.assertEqual(rolled_back, [])
                    self.assertTrue(workspace.exists())
                    evidence = json.loads((Path(tmp) / 'logs/cleanup' / (job.id + '.json')).read_text(encoding='utf-8'))
                    self.assertEqual(evidence['initial_state'], 'completed')
                    self.assertEqual(evidence['winerror'], 32)
                    self.assertTrue(evidence['published_outputs_preserved'])
                    self.assertEqual(evidence['remaining_files'][0]['path'], 'submission.json')
                    self.assertFalse(any(event['state'] == 'completed' for event in manager.events()['events']))
            finally:
                if held is not None:
                    held.close()
                finish.set()
                manager.shutdown()

    def test_cleanup_failure_preserves_initial_failure_and_cancellation_in_evidence(self):
        for outcome in ('failed', 'cancelled'):
            with self.subTest(outcome=outcome), TemporaryDirectory() as tmp:
                entered, finish = threading.Event(), threading.Event()
                def generate(request, emit, cancelled, workspace):
                    (workspace / 'startup.log').write_text('CPU fixture', encoding='utf-8')
                    entered.set()
                    if not finish.wait(2):
                        raise RuntimeError('fixture gate timed out')
                    if cancelled():
                        raise EngineCancelled('fixture cancellation')
                    raise ValueError('original calculation failure')
                manager = JobManager(Path(tmp) / 'temp', {'image': generate}, lambda *a: [])
                held = None
                try:
                    with patch('genesis.jobs.manager.CLEANUP_RETRY_SECONDS', .15):
                        job = manager.submit('image', 'fixture', {})
                        self.assertTrue(entered.wait(2))
                        held = (manager.workspace / job.id / 'startup.log').open('rb')
                        held.read()
                        if outcome == 'cancelled':
                            manager.cancel(job.id)
                        finish.set()
                        failed = terminal(manager, job.id)
                        self.assertEqual(failed.state, 'failed')
                        self.assertIn('임시 파일 정리', failed.error)
                        evidence = json.loads((Path(tmp) / 'logs/cleanup' / (job.id + '.json')).read_text(encoding='utf-8'))
                        self.assertEqual(evidence['initial_state'], outcome)
                        self.assertEqual(evidence['cancel_requested'], outcome == 'cancelled')
                        if outcome == 'failed':
                            self.assertIn('original calculation failure', failed.error)
                            self.assertEqual(evidence['initial_error'], 'original calculation failure')
                        self.assertEqual(failed.output_ids, [])
                finally:
                    if held is not None:
                        held.close()
                    finish.set()
                    manager.shutdown()

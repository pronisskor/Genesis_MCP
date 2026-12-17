"""Timing follows the common publish boundary, including slow export/save."""
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from genesis.contracts.requests import GeneratedArtifact
from genesis.jobs.manager import JobManager
from genesis.storage.projects import ProjectStore
from genesis.storage.results import ResultStore


class GenerationTimingTests(unittest.TestCase):
    def test_saved_timing_includes_prepare_publish_and_survives_reopen(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            projects = ProjectStore(root / 'data')
            project = projects.create('시간 검증')
            source = root / 'image.png'
            source.write_bytes(b'verified service artifact')
            results = ResultStore(projects)
            clock = [100.0]
            def reserve(): clock[0] += 2
            def generate(*args):
                clock[0] += 3
                return [GeneratedArtifact(path=source, media_type='image/png')]
            def publish(*args, **kwargs):
                clock[0] += 4  # validation, copies, optional export, project save
                return results.publish(*args, **kwargs)
            with patch('genesis.jobs.manager.time.monotonic', side_effect=lambda: clock[0]):
                manager = JobManager(root/'temp', {'image': generate}, publish,
                    results.remove_job_results, timing_publisher=results.record_timing)
                try:
                    job = manager.submit('image', project.id, {}, on_reserved=reserve)
                    terminal = manager.wait_terminal(job.id)
                    self.assertEqual(terminal.state, 'completed', terminal.error)
                    self.assertEqual(terminal.elapsed_seconds, 9)
                    self.assertIsNotNone(terminal.requested_at)
                    self.assertIsNotNone(terminal.saved_at)
                    reopened = ProjectStore(root/'data').get(project.id).results[0]
                    timing = reopened.metadata['generation_timing']
                    self.assertEqual(timing['request_to_saved_seconds'], 9)
                    self.assertEqual(timing['saved_at'], terminal.saved_at)
                    self.assertEqual(timing['requested_at'], terminal.requested_at)
                finally: manager.shutdown()

    def test_live_and_failed_cancelled_clocks_freeze_without_success_results(self):
        for cancel in (False, True):
            with self.subTest(cancel=cancel), TemporaryDirectory() as tmp:
                entered, release = threading.Event(), threading.Event()
                def generate(*args):
                    entered.set()
                    release.wait(3)
                    raise RuntimeError('owned generation failure')
                manager = JobManager(Path(tmp), {'image': generate}, lambda *args: ['result'])
                try:
                    job = manager.submit('image', 'project', {})
                    self.assertTrue(entered.wait(2))
                    first = manager.get(job.id).elapsed_seconds
                    self.assertGreaterEqual(first, 0)
                    if cancel: manager.cancel(job.id)
                    release.set()
                    terminal = manager.wait_terminal(job.id)
                    self.assertEqual(terminal.state, 'cancelled' if cancel else 'failed')
                    self.assertEqual(terminal.output_ids, [])
                    self.assertIsNone(terminal.saved_at)
                    self.assertGreaterEqual(terminal.elapsed_seconds, first)
                    self.assertEqual(manager.get(job.id).elapsed_seconds, terminal.elapsed_seconds)
                finally:
                    release.set()
                    manager.shutdown()

    def test_timing_commit_failure_rolls_back_and_never_announces_completed(self):
        with TemporaryDirectory() as tmp:
            rolled_back = []
            def fail(*args): raise OSError('timing persistence failure')
            manager = JobManager(Path(tmp), {'image': lambda *args: ['artifact']},
                lambda *args: ['result'], lambda *args: rolled_back.append(args), timing_publisher=fail)
            try:
                job = manager.submit('image', 'project', {})
                terminal = manager.wait_terminal(job.id)
                self.assertEqual(terminal.state, 'failed')
                self.assertIsNone(terminal.saved_at)
                self.assertEqual(terminal.output_ids, [])
                self.assertEqual(rolled_back, [('project', job.id)])
            finally: manager.shutdown()

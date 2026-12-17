import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from genesis.jobs.manager import JobManager, BusyError


def wait_terminal(manager, job_id):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        value = manager.get(job_id)
        if value.state in {"completed", "failed", "cancelled"}:
            return value
        time.sleep(0.01)
    raise AssertionError("job did not finish")


class JobTests(unittest.TestCase):
    def test_video_and_image_share_one_reservation_and_cancel_releases_it(self):
        entered = threading.Event()
        def generate(req, emit, cancelled, workspace):
            entered.set()
            while not cancelled():
                time.sleep(0.005)
            return []
        with TemporaryDirectory() as tmp:
            manager = JobManager(Path(tmp), {"video": generate, "image": generate}, lambda *args: [])
            try:
                first = manager.submit("video", "project", {})
                self.assertTrue(entered.wait(1))
                with self.assertRaises(BusyError) as caught:
                    manager.submit("image", "project", {})
                self.assertEqual(caught.exception.active_job_id, first.id)
                manager.cancel(first.id)
                self.assertEqual(wait_terminal(manager, first.id).state, "cancelled")
                second = manager.submit("image", "project", {})
                manager.cancel(second.id)
                self.assertEqual(wait_terminal(manager, second.id).state, "cancelled")
            finally:
                manager.shutdown()

    def test_failure_in_publishing_releases_slot_without_completed_event(self):
        def publish(*args):
            raise OSError("disk failure")
        with TemporaryDirectory() as tmp:
            manager = JobManager(Path(tmp), {"video": lambda *args: ["artifact"]}, publish)
            try:
                first = manager.submit("video", "project", {})
                self.assertEqual(wait_terminal(manager, first.id).state, "failed")
                self.assertEqual(manager.get(first.id).output_ids, [])
                second = manager.submit("video", "project", {})
                self.assertEqual(wait_terminal(manager, second.id).state, "failed")
            finally:
                manager.shutdown()

    def test_completed_is_visible_only_after_publish_returns(self):
        publishing, finish = threading.Event(), threading.Event()
        def publish(*args):
            publishing.set()
            finish.wait(2)
            return ["result-id"]
        with TemporaryDirectory() as tmp:
            manager = JobManager(Path(tmp), {"video": lambda *args: ["artifact"]}, publish)
            try:
                job = manager.submit("video", "project", {})
                self.assertTrue(publishing.wait(1))
                self.assertNotEqual(manager.get(job.id).state, "completed")
                finish.set()
                value = wait_terminal(manager, job.id)
                self.assertEqual(value.state, "completed")
                self.assertEqual(value.output_ids, ["result-id"])
            finally:
                finish.set()
                manager.shutdown()

    def test_unknown_kind_does_not_reserve_slot(self):
        with TemporaryDirectory() as tmp:
            manager = JobManager(Path(tmp), {"video": lambda *args: []}, lambda *args: [])
            try:
                with self.assertRaises(ValueError):
                    manager.submit("other", "project", {})
                value = manager.submit("video", "project", {})
                self.assertEqual(wait_terminal(manager, value.id).state, "failed")
            finally:
                manager.shutdown()

    def test_failure_after_reserving_does_not_leave_gpu_busy(self):
        def persist():
            raise OSError("cannot save request")
        with TemporaryDirectory() as tmp:
            manager = JobManager(Path(tmp), {"video": lambda *args: ["result"]}, lambda *args: ["id"])
            try:
                with self.assertRaises(OSError):
                    manager.submit("video", "project", {}, on_reserved=persist)
                job = manager.submit("video", "project", {})
                self.assertEqual(wait_terminal(manager, job.id).state, "completed")
            finally:
                manager.shutdown()

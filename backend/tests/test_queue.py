import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from genesis.contracts.queue import QueueEntryInput
from genesis.jobs.manager import BusyError, JobManager
from genesis.jobs.queue import QueueManager
from genesis.storage.projects import ProjectStore
from genesis.storage.queue import QueueStore


def wait_queue(queue, pid):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        value = queue.get(pid)
        if value.state not in {'running', 'stopping'}:
            return value
        time.sleep(.01)
    raise AssertionError('queue did not finish')


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.projects = ProjectStore(self.root)
        self.pid = self.projects.create('mixed').id
        self.store = QueueStore(self.projects)
        self.calls = []
        def generate(req, emit, cancelled, workspace):
            self.assertFalse(any(workspace.parent.glob('*')) and len(list(workspace.parent.glob('*'))) > 1)
            self.calls.append(req.prompt)
            if req.prompt == 'fail':
                raise ValueError('actual failure')
            if req.prompt == 'wait':
                while not cancelled(): time.sleep(.005)
            return ['artifact']
        self.jobs = JobManager(self.root / 'temp', {'image': generate, 'video': generate}, lambda *a: ['saved'])
        self.queue = QueueManager(self.store, self.jobs)

    def tearDown(self):
        self.queue.shutdown()
        self.jobs.shutdown()
        self.tmp.cleanup()

    def add(self, kind, prompt, **extra):
        return self.queue.add(self.pid, QueueEntryInput(kind=kind, request={'project_id': self.pid, 'prompt': prompt, **extra}))

    def test_mixed_order_saved_before_next_and_no_duplicate_on_restart(self):
        self.add('image', 'a'); self.add('video', 'b'); self.add('image', 'c')
        self.queue.start(self.pid)
        value = wait_queue(self.queue, self.pid)
        self.assertEqual(value.state, 'completed')
        self.assertEqual(self.calls, ['a', 'b', 'c'])
        self.assertTrue(all(i.output_ids == ['saved'] for i in value.items))
        self.queue.start(self.pid)
        self.assertEqual(self.calls, ['a', 'b', 'c'])
        restored = QueueStore(self.projects).get(self.pid)
        self.assertEqual([i.request.prompt for i in restored.items], ['a', 'b', 'c'])
        self.assertTrue(all(i.state == 'completed' for i in restored.items))

    def test_publish_and_cleanup_block_next_and_direct_generate(self):
        publishing, finish = threading.Event(), threading.Event()
        def publish(*args):
            publishing.set(); finish.wait(2)
            return ['saved']
        self.jobs.publisher = publish
        self.add('image', 'a'); self.add('video', 'b')
        self.queue.start(self.pid)
        self.assertTrue(publishing.wait(1))
        self.assertEqual(self.calls, ['a'])
        with self.assertRaises(BusyError): self.jobs.submit('video', self.pid, {})
        with self.assertRaises(BusyError): self.add('image', 'c')
        finish.set()
        self.assertEqual(wait_queue(self.queue, self.pid).state, 'completed')
        self.assertFalse(list((self.root / 'temp').iterdir()))

    def test_failure_stops_and_cancel_keeps_future_items_pending(self):
        self.add('image', 'fail'); self.add('video', 'future')
        self.queue.start(self.pid)
        value = wait_queue(self.queue, self.pid)
        self.assertEqual(value.state, 'failed')
        self.assertEqual([i.state for i in value.items], ['failed', 'pending'])
        self.queue.update(self.pid, value.items[0].id, QueueEntryInput(kind='image', request={'project_id': self.pid, 'prompt': 'wait'}))
        self.queue.start(self.pid)
        deadline = time.monotonic() + 2
        while 'wait' not in self.calls and time.monotonic() < deadline: time.sleep(.01)
        self.queue.stop(self.pid)
        value = wait_queue(self.queue, self.pid)
        self.assertEqual(value.state, 'paused')
        self.assertEqual([i.state for i in value.items], ['cancelled', 'pending'])

    def test_reorder_project_photos_and_recovery(self):
        first = self.add('image', 'a').items[0]
        self.add('video', 'b')
        value = self.queue.get(self.pid)
        self.queue.reorder(self.pid, [value.items[1].id, first.id])
        self.assertEqual(self.queue.get(self.pid).items[0].request.prompt, 'b')
        with self.assertRaises(ValueError): self.queue.reorder(self.pid, [first.id, first.id])
        with self.assertRaises(ValueError): self.add('video', 'x', end_image_path='end')
        with self.assertRaises(ValueError): self.add('video', 'x', start_image_path=str(self.root / 'unowned.png'))
        from PIL import Image
        photo = self.root / 'source.png'; Image.new('RGB', (16,16)).save(photo)
        saved = self.projects.import_input(self.pid, photo)
        self.add('video', 'photo', start_image_path=saved, end_image_path=saved)
        value = self.store.get(self.pid)
        value.state = 'running'; value.items[0].state = 'running'
        self.store.save(value)
        restored = QueueStore(self.projects).get(self.pid)
        self.assertEqual(restored.state, 'paused')
        self.assertEqual(restored.items[0].state, 'interrupted')
        self.assertTrue(photo.exists())

    def test_sequence_reservation_blocks_another_project(self):
        self.jobs.reserve_sequence('sequence')
        with self.assertRaises(BusyError): self.queue.start(self.pid)
        self.jobs.release_sequence('sequence')


import http.client
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from genesis.video.minimax_h3 import owned_server


BAD_STATUS = b"GET /system_stats HTTP/1.1\r\n"
READY = b'HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n{"system": {}}'


class H3StartupTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        (root / "settings.json").write_text('{"custom_nodes": [], "startup_timeout_seconds": 240}', encoding="utf-8")
        self.server = owned_server.OwnedServer(root, root, root / "run")
        # Simulate Windows job cleanup without invoking taskkill on a fake PID.
        self.enterContext(patch.object(owned_server, "os", SimpleNamespace(name="posix", environ={})))
        self.server.job = Mock()
        self.server.job.stop.return_value = True
        self.enterContext(patch.object(owned_server, "owned_ffmpeg", return_value="ffmpeg"))
        self.launch = self.enterContext(patch.object(owned_server.subprocess, "Popen"))
        self.child = self.launch.return_value
        self.child.pid, self.child.returncode = 42, None
        self.child.poll.side_effect = lambda: self.child.returncode
        self.child.terminate.side_effect = self.exit_child
        self.addCleanup(self.stop_if_running)

        # Let urllib parse the actual response bytes and write the probe log.
        self.connect = self.enterContext(patch.object(owned_server.socket, "create_connection"))
        self.clock = self.enterContext(patch.object(owned_server, "time"))
        self.clock.time.return_value = self.clock.monotonic.return_value = 0

    def exit_child(self):
        self.child.returncode = 0

    def stop_if_running(self):
        if self.server.log is not None:
            self.server.stop()

    def test_bad_status_retries_only_the_startup_probe(self):
        self.connect.return_value.makefile.side_effect = [BytesIO(BAD_STATUS), BytesIO(READY), BytesIO(BAD_STATUS)]
        self.assertEqual(self.server.start(load_node_info=False), {"system": {}})
        self.launch.assert_called_once()
        self.child.terminate.assert_not_called()
        self.clock.sleep.assert_called_once_with(0.25)
        with self.assertRaises(http.client.BadStatusLine):
            self.server.call("/prompt", {"prompt": {}})
        log = (self.server.workspace / "api_probes.jsonl").read_text(encoding="utf-8")
        probes = [json.loads(line) for line in log.splitlines()]
        self.assertEqual([p["route"] for p in probes], ["/system_stats", "/system_stats", "/prompt"])
        self.assertEqual(probes[0]["error_type"], "BadStatusLine")
        self.assertEqual(probes[1]["status"], 200)

    def test_bad_status_cannot_extend_startup_deadline(self):
        def advance(seconds):
            self.clock.monotonic.return_value += seconds

        self.connect.return_value.makefile.side_effect = [BytesIO(BAD_STATUS), BytesIO(BAD_STATUS)]
        self.clock.sleep.side_effect = advance
        with self.assertRaises(TimeoutError):
            self.server.start(startup_timeout=0.5, load_node_info=False)
        self.assertEqual(self.connect.call_count, 2)
        self.assertTrue(self.server.receipt["stopped"])

    def test_child_exit_after_bad_status_fails_before_next_probe(self):
        def crash(_seconds):
            self.child.returncode = 1

        self.connect.return_value.makefile.return_value = BytesIO(BAD_STATUS)
        self.clock.sleep.side_effect = crash
        with self.assertRaisesRegex(RuntimeError, "exit=1"):
            self.server.start(load_node_info=False)
        self.connect.assert_called_once()
        self.assertTrue(self.server.receipt["stopped"])

    def test_cancellation_after_bad_status_stops_before_next_probe(self):
        self.connect.return_value.makefile.return_value = BytesIO(BAD_STATUS)
        self.server.cancelled = Mock(side_effect=[False, True])
        with self.assertRaises(InterruptedError):
            self.server.start(load_node_info=False)
        self.connect.assert_called_once()
        self.assertTrue(self.server.receipt["stopped"])

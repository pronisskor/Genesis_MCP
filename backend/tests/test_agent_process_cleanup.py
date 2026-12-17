"""Native owned CLI regressions; no provider, account, network or GPU calls."""
from contextlib import contextmanager
import ctypes
import json
import os
from pathlib import Path
from types import SimpleNamespace
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

import psutil
from genesis.chat.cancellation import current_token, TurnCancelled, TurnToken
from genesis.prompts.providers import communicate_owned, invoke, ProviderError

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "workspace/verification/agent-generation-reference-repair/process-cleanup"

CLI = r'''
import json,os,subprocess,sys,time
from pathlib import Path
import psutil
folder,records,mode=sys.argv[1:]
records=Path(records)
(records/'root.json').write_text(json.dumps({'pid':os.getpid(),'birth':psutil.Process().create_time()}))
child_code="import json,os,sys,time;from pathlib import Path;import psutil;os.chdir(sys.argv[1]);Path(sys.argv[2]).write_text(json.dumps({'pid':os.getpid(),'birth':psutil.Process().create_time()}));time.sleep(20)"
subprocess.Popen([sys.executable,'-B','-c',child_code,folder,str(records/'child.json')],
    stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
deadline=time.monotonic()+5
while not (records/'child.json').is_file():
    if time.monotonic()>deadline:raise RuntimeError('owned child readiness timeout')
    time.sleep(.01)
if mode=='model':
    print(json.dumps({'event':'result','result':{'status':'ERROR','error':'unknown model'}}),flush=True)
    sys.exit(7)
print(json.dumps({'decision':'allow','tasks':['generation']}),flush=True)
if mode=='hold':time.sleep(20)
'''


@unittest.skipUnless(os.name == "nt", "Actual Windows process ownership boundary")
class AgentProcessCleanupTests(unittest.TestCase):
    def setUp(self):
        self.root = EVIDENCE / uuid4().hex
        self.root.mkdir(parents=True)
        self.addCleanup(self.stop_recorded)

    def stop_recorded(self):
        # Only exact PIDs/birth times emitted by this test's fixed tiny CLI.
        children = []
        for name in ("root.json", "child.json"):
            file = self.root / name
            if not file.exists():
                continue
            record = json.loads(file.read_text())
            try:
                process = psutil.Process(record["pid"])
                if process.create_time() != record["birth"]:
                    continue
                self.assertEqual(Path(process.exe()).resolve(), Path(sys.executable).resolve())
                process.kill()
                children.append(process)
            except psutil.NoSuchProcess:
                pass
        _, alive = psutil.wait_procs(children, timeout=5)
        self.assertFalse(alive, "The test's fallback must leave no owned child alive")

    def command(self, folder, mode="normal"):
        return [sys.executable, "-B", "-X", "utf8", "-c", CLI, str(folder), str(self.root), mode]

    def environment(self):
        env = {name: os.environ[name] for name in ("SYSTEMROOT", "WINDIR", "PATH", "COMSPEC") if name in os.environ}
        return {**env, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1", "TEMP": str(self.root), "TMP": str(self.root)}

    def assert_descendant_exited(self):
        record = json.loads((self.root / "child.json").read_text())
        try:
            process = psutil.Process(record["pid"])
            if process.create_time() == record["birth"]:
                if process.is_running():
                    from ctypes import wintypes
                    api=ctypes.WinDLL('kernel32',use_last_error=True)
                    api.OpenProcess.argtypes=(wintypes.DWORD,wintypes.BOOL,wintypes.DWORD);api.OpenProcess.restype=wintypes.HANDLE
                    api.WaitForSingleObject.argtypes=(wintypes.HANDLE,wintypes.DWORD);api.WaitForSingleObject.restype=wintypes.DWORD
                    api.GetExitCodeProcess.argtypes=(wintypes.HANDLE,ctypes.POINTER(wintypes.DWORD));api.GetExitCodeProcess.restype=wintypes.BOOL
                    api.CloseHandle.argtypes=(wintypes.HANDLE,);api.CloseHandle.restype=wintypes.BOOL
                    handle=api.OpenProcess(0x100000|0x1000,False,process.pid)
                    diagnostic={'pid':process.pid,'same_birth':True,'psutil_version':psutil.__version__,'handle_opened':bool(handle)}
                    if handle:
                        try:
                            code=wintypes.DWORD();diagnostic['wait_status']=int(api.WaitForSingleObject(handle,0));diagnostic['exit_code_read']=bool(api.GetExitCodeProcess(handle,ctypes.byref(code)));diagnostic['exit_code']=code.value
                        finally:api.CloseHandle(handle)
                    print('OWNED_CHILD_EXIT_DIAGNOSTIC '+json.dumps(diagnostic),flush=True)
                self.assertFalse(process.is_running(), "Normal CLI return must stop its still-live cwd-holding child")
        except psutil.NoSuchProcess:
            pass

    @contextmanager
    def workspace(self):
        temporary = TemporaryDirectory(prefix="scope-", dir=self.root)
        folder = Path(temporary.name) / "scope-input"
        folder.mkdir()
        try:
            yield folder
            temporary.cleanup()  # Must succeed before the test's fallback cleanup.
            self.assertFalse(Path(temporary.name).exists())
        finally:
            self.stop_recorded()
            temporary.cleanup()

    def test_normal_response_stops_descendants_before_workspace_cleanup(self):
        with self.workspace() as folder:
            output, error, code = communicate_owned(self.command(folder), "", folder, self.environment(), 10)
            self.assertEqual(code, 0)
            self.assertEqual(error, b"")
            self.assertEqual(json.loads(output), {"decision": "allow", "tasks": ["generation"]})
            self.assert_descendant_exited()

    def test_invoke_model_error_is_preserved_after_cli_tree_and_workspace_cleanup(self):
        cfg = SimpleNamespace(mode="agent", provider="antigravity", model="owned-high",
                              reasoning_effort="high", detected_executable=sys.executable)
        caught = None
        with self.workspace() as folder:
            with patch("genesis.prompts.providers.executable_command", return_value=self.command(folder, "model")):
                try:
                    invoke(cfg, None, "Owned CPU scope test", "No real provider", folder,
                           schema={"type": "object", "properties": {}}, timeout=10)
                except ProviderError as error:
                    caught = error
            self.assertIsNotNone(caught)
            self.assertEqual(caught.kind, "model")
            self.assert_descendant_exited()
        self.assertEqual(caught.kind, "model")

    def test_timeout_stops_the_root_and_its_cwd_holding_child(self):
        with self.workspace() as folder:
            with self.assertRaises(ProviderError) as caught:
                communicate_owned(self.command(folder, "hold"), "", folder, self.environment(), 2)
            self.assertEqual(caught.exception.kind, "timeout")
            self.assert_descendant_exited()

    def test_cancel_stops_the_root_and_its_cwd_holding_child(self):
        token = TurnToken()
        binding = current_token.set(token)
        def cancel_when_ready():
            deadline = time.monotonic() + 8
            while not (self.root / "child.json").is_file() and time.monotonic() < deadline:
                time.sleep(.01)
            token.cancelled.set()
        cancellation = threading.Thread(target=cancel_when_ready)
        cancellation.start()
        try:
            with self.workspace() as folder:
                with self.assertRaises(TurnCancelled):
                    communicate_owned(self.command(folder, "hold"), "", folder, self.environment(), 10)
                self.assert_descendant_exited()
        finally:
            current_token.reset(binding)
            cancellation.join(timeout=10)
        self.assertFalse(token.resources)

    def test_primary_thread_validation_failure_never_runs_cli_code(self):
        with self.workspace() as folder:
            with patch.object(psutil.Process, "threads", return_value=[]):
                with self.assertRaises(OSError):
                    communicate_owned(self.command(folder), "", folder, self.environment(), 10)
            self.assertFalse((self.root / "root.json").exists(), "A suspended root must be verified before any CLI code runs")

    def test_job_assignment_failure_kills_only_the_suspended_root(self):
        import subprocess
        from genesis.prompts import processes
        created = []
        launch = subprocess.Popen
        def observed(*args, **kwargs):
            process = launch(*args, **kwargs)
            created.append(process)
            return process
        with self.workspace() as folder:
            with patch.object(processes.subprocess, "Popen", side_effect=observed), \
                    patch.object(processes.WindowsJob, "assign", side_effect=PermissionError(13, "owned assignment refusal")):
                with self.assertRaises(PermissionError):
                    communicate_owned(self.command(folder), "", folder, self.environment(), 10)
            self.assertEqual(len(created), 1)
            self.assertIsNotNone(created[0].returncode)
            self.assertFalse((self.root / "root.json").exists())

    def test_timeout_keeps_cleanup_diagnostic_without_masking_its_reason(self):
        from genesis.prompts import processes
        close = processes.WindowsJob.close
        def close_then_report(job):
            close(job)
            raise PermissionError(13, "owned close diagnostic after real handle close")
        with self.workspace() as folder:
            with patch.object(processes.WindowsJob, "close", close_then_report):
                with self.assertRaises(ProviderError) as caught:
                    communicate_owned(self.command(folder, "hold"), "", folder, self.environment(), 2)
            self.assertEqual(caught.exception.kind, "timeout")
            self.assertEqual(caught.exception.cleanup_diagnostic["stage"], "cli-cleanup")
            self.assert_descendant_exited()

    def test_zero_accounting_still_waits_for_the_owned_process_exit_signal(self):
        from genesis.prompts import processes
        initialize = processes.WindowsJob.__init__
        timers = []
        requested = []
        termination_sent = threading.Event()
        def delayed_job(job):
            initialize(job)
            terminate, query = job.api.TerminateJobObject, job.api.QueryInformationJobObject
            def delayed_termination(handle, code):
                requested.append(time.monotonic())
                def finish():
                    if job.handle == handle:
                        termination_sent.set()
                        terminate(handle, code)
                timer = threading.Timer(.25, finish)
                timers.append(timer)
                timer.start()
                return True
            def early_accounting(handle, kind, data, size, returned):
                result = query(handle, kind, data, size, returned)
                if result and kind == 1:
                    ctypes.cast(data, ctypes.POINTER(job.accounting)).contents.ActiveProcesses = 0
                return result
            job.api.TerminateJobObject = delayed_termination
            job.api.QueryInformationJobObject = early_accounting
        try:
            with self.workspace() as folder:
                with patch.object(processes.WindowsJob, '__init__', delayed_job):
                    communicate_owned(self.command(folder), '', folder, self.environment(), 10)
                self.assertEqual(len(requested), 1)
                self.assertTrue(termination_sent.is_set(), 'Accounting zero cannot finish before the deferred termination')
                self.assertGreaterEqual(time.monotonic()-requested[0], .2)
                self.assert_descendant_exited()
        finally:
            for timer in timers:
                timer.join(timeout=10)
                self.assertFalse(timer.is_alive())


if __name__ == "__main__":
    unittest.main(verbosity=2)

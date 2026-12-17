"""Scope workspace cleanup preserves primary failures and waits for owned work."""
from contextvars import copy_context
from pathlib import Path
import shutil
import threading
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from genesis.chat.cancellation import current_token, interruptible, owned_resource, TurnCancelled, TurnToken
from genesis.prompts.providers import invoke, ProviderError
from types import SimpleNamespace
try:
    from genesis.prompts.workspace import provider_workspace, WorkspaceCleanupError
except ModuleNotFoundError:
    provider_workspace = WorkspaceCleanupError = None

ROOT = Path(__file__).resolve().parents[2]


class ScopeWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(callable(provider_workspace), "An owned provider workspace must preserve the primary failure")
        self.root = ROOT / "workspace/verification/agent-generation-reference-repair/workspace-cleanup" / uuid4().hex
        self.root.mkdir(parents=True)

    def test_success_removes_only_the_created_workspace(self):
        sentinel = self.root / "unrelated.txt"
        sentinel.write_bytes(b"keep")
        with provider_workspace(self.root, "scope-") as folder:
            temporary = Path(folder)
            (temporary / "schema.json").write_text("{}")
        self.assertFalse(temporary.exists())
        self.assertEqual(sentinel.read_bytes(), b"keep")

    def test_model_failure_is_preserved_and_cleanup_failure_is_explicit(self):
        primary = ProviderError("owned model refusal", kind="model")
        with patch("genesis.prompts.workspace.shutil.rmtree", side_effect=PermissionError(13, "owned locked workspace")):
            with self.assertRaises(ProviderError) as caught:
                with provider_workspace(self.root, "scope-") as folder:
                    temporary = Path(folder)
                    raise primary
        self.assertIs(caught.exception, primary)
        self.assertEqual(caught.exception.kind, "model")
        self.assertEqual(primary.cleanup_diagnostic["stage"], "workspace-cleanup")
        self.assertEqual(primary.cleanup_diagnostic["type"], "PermissionError")
        self.assertTrue(temporary.is_dir(), "A failed cleanup must be retained, never silently forgotten")
        shutil.rmtree(temporary)

    def test_cleanup_failure_without_primary_is_fail_closed(self):
        with patch("genesis.prompts.workspace.shutil.rmtree", side_effect=PermissionError(13, "owned locked workspace")):
            with self.assertRaises(WorkspaceCleanupError) as caught:
                with provider_workspace(self.root, "scope-") as folder:
                    temporary = Path(folder)
        self.assertEqual(caught.exception.kind, "connection")
        self.assertEqual(caught.exception.cleanup_diagnostic["stage"], "workspace-cleanup")
        self.assertTrue(temporary.is_dir())
        shutil.rmtree(temporary)

    def test_workspace_waits_for_current_turn_owned_resource_before_removal(self):
        token = TurnToken()
        binding = current_token.set(token)
        entered, release = threading.Event(), threading.Event()
        def resource():
            with owned_resource():
                entered.set()
                release.wait(5)
        try:
            with provider_workspace(self.root, "scope-") as folder:
                temporary = Path(folder)
                context = copy_context()
                child = threading.Thread(target=lambda: context.run(resource))
                child.start()
                self.assertTrue(entered.wait(2))
                timer = threading.Timer(.2, release.set)
                timer.start()
                started = time.monotonic()
            self.assertGreaterEqual(time.monotonic() - started, .15)
            self.assertFalse(temporary.exists())
        finally:
            release.set()
            current_token.reset(binding)
            child.join(timeout=5)
            timer.join(timeout=5)
        self.assertFalse(token.resources)

    def test_cancellation_waits_for_agent_file_preparation_before_cleanup(self):
        token = TurnToken()
        binding = current_token.set(token)
        entered, release, prepared = threading.Event(), threading.Event(), threading.Event()
        cfg = SimpleNamespace(mode='agent', provider='antigravity', model='owned-high',
                              reasoning_effort='high', detected_executable='never-launched.exe')
        def stage(folder, images):
            entered.set()
            release.wait(5)
            try:
                (Path(folder) / 'owned-preparation.txt').write_text('owned CPU fixture')
            finally:
                prepared.set()
        def cancel_preparation():
            entered.wait(2)
            token.cancelled.set()
            time.sleep(.2)
            release.set()
        cancelling = threading.Thread(target=cancel_preparation)
        cancelling.start()
        try:
            with self.assertRaises(TurnCancelled):
                with provider_workspace(self.root, 'scope-') as folder:
                    with patch('genesis.prompts.agent_policy.stage_agent', side_effect=stage), \
                            patch('genesis.prompts.providers.communicate_owned') as communicate:
                        interruptible(lambda: invoke(cfg, None, 'owned CPU fixture', 'no real provider', folder))
            self.assertTrue(prepared.is_set(), 'Cancellation must wait for owned agent preparation before deleting its workspace')
            self.assertFalse(Path(folder).exists())
            communicate.assert_not_called()
        finally:
            release.set()
            self.assertTrue(prepared.wait(5))
            cancelling.join(timeout=5)
            current_token.reset(binding)
        self.assertFalse(token.resources)


if __name__ == "__main__":
    unittest.main(verbosity=2)

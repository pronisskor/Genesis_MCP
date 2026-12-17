"""Readiness must read local files only; private paths cannot alias old app data."""
import unittest
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from genesis.runtime.support import probe_support
from genesis.runtime.paths import RuntimePaths


class RuntimeTests(unittest.TestCase):
    def test_missing_support_probe_does_not_create_or_download_files(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "missing-model-root"
            result = probe_support(root)
            self.assertFalse(result.ready)
            self.assertIn("tokenizer/tokenizer_config.json", " ".join(result.missing_paths))
            self.assertFalse(root.exists())

    def test_private_paths_are_derived_from_explicit_root(self):
        with TemporaryDirectory() as tmp:
            paths = RuntimePaths(Path(tmp) / "Genesis")
            self.assertEqual(paths.temp, Path(tmp) / "Genesis" / "temp")
            self.assertEqual(paths.python, Path(tmp) / "Genesis" / "runtime" / "python.exe")
            self.assertFalse(paths.root.exists())

    def test_health_is_authenticated_and_does_not_change_startup_records_or_acquire_models(self):
        from fastapi.testclient import TestClient
        from genesis.api.app import create_app
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "new-app"
            with TestClient(create_app(root, "test-session")) as client:
                def records():
                    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                            for p in root.rglob("*") if p.is_file()}
                before = records()
                self.assertEqual(set(before), {"workflows/state.sqlite3"})
                self.assertEqual(client.get("/health").status_code, 401)
                response = client.get("/health", headers={"X-Genesis-Token": "test-session"})
                self.assertEqual(response.status_code, 200)
                self.assertFalse(response.json()["video_ready"])
                self.assertEqual(records(), before)
                self.assertFalse((root / "models").exists())


if __name__ == "__main__":
    unittest.main()

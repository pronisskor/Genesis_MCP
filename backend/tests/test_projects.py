import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from genesis.storage.projects import ProjectStore
from genesis.storage.settings import SettingsStore


class ProjectTests(unittest.TestCase):
    def test_empty_project_and_settings_reopen(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = ProjectStore(root)
            project = store.create("Night skyline")
            store.save_request(project.id, "video", {"seed": 42, "resolution": {"target_mp": 0.35}})
            reopened = ProjectStore(root).get(project.id)
            self.assertEqual(reopened.requests["video"]["resolution"]["target_mp"], 0.35)
            self.assertEqual(reopened.results, [])
            self.assertEqual(ProjectStore(root).list()[0].name, "Night skyline")

    def test_input_copy_preserves_original_and_survives_external_removal(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.png"
            source.write_bytes(b"reference image")
            store = ProjectStore(root / "app")
            project = store.create("project")
            stored = store.import_input(project.id, source)
            self.assertEqual(source.read_bytes(), b"reference image")
            source.unlink()
            self.assertEqual(Path(stored).read_bytes(), b"reference image")

    def test_traversal_is_rejected(self):
        with TemporaryDirectory() as tmp:
            store = ProjectStore(Path(tmp))
            with self.assertRaises(ValueError):
                store.get("../outside")

    def test_settings_read_does_not_create_app_data(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "new"
            settings = SettingsStore(root)
            self.assertIsNone(settings.get().model_root)
            self.assertFalse(root.exists())
            settings.put({"model_root": str(Path(tmp) / "models")})
            self.assertEqual(SettingsStore(root).get().model_root, str(Path(tmp) / "models"))

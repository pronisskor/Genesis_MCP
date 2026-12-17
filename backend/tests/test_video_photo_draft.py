import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from genesis.api.app import create_app


class VideoPhotoDraftTests(unittest.TestCase):
    def test_end_photo_only_draft_reopens_without_deleting_inputs(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "photo.png"
            source.write_bytes(b"owned reference")
            app = create_app(root / "app", "local-test")
            with TestClient(app) as client:
                client.headers["X-Genesis-Token"] = "local-test"
                pid = client.post("/projects", json={"name": "Removal"}).json()["id"]
                saved = client.post(f"/projects/{pid}/inputs", json={"path": str(source)}).json()["path"]
                body = {"project_id": pid, "prompt": "Fixed camera", "start_image_path": None, "end_image_path": saved}
                response = client.put(f"/projects/{pid}/draft/video", json=body)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(client.post("/jobs/video", json=body).status_code, 422)
                self.assertEqual(client.post(f"/projects/{pid}/queue/items", json={"kind": "video", "request": body}).status_code, 422)
                self.assertEqual(client.get(f"/projects/{pid}/queue").json()["items"], [])
                self.assertFalse(app.state.jobs.jobs)
            with TestClient(create_app(root / "app", "local-test")) as client:
                client.headers["X-Genesis-Token"] = "local-test"
                project = client.get(f"/projects/{pid}").json()
                self.assertIsNone(project["requests"]["video"]["start_image_path"])
                self.assertEqual(project["requests"]["video"]["end_image_path"], saved)
                self.assertEqual(project["inputs"], [saved])
                self.assertEqual(Path(saved).read_bytes(), b"owned reference")
                self.assertEqual(source.read_bytes(), b"owned reference")

    def test_start_only_and_text_drafts_still_save(self):
        with TemporaryDirectory() as tmp, TestClient(create_app(Path(tmp), "local-test")) as client:
            client.headers["X-Genesis-Token"] = "local-test"
            pid = client.post("/projects", json={"name": "Draft"}).json()["id"]
            for start in (None, "start.png"):
                body = {"project_id": pid, "prompt": "", "start_image_path": start, "end_image_path": None}
                self.assertEqual(client.put(f"/projects/{pid}/draft/video", json=body).status_code, 200)
                project = client.get(f"/projects/{pid}").json()
                self.assertEqual(project["requests"]["video"]["start_image_path"], start)
                self.assertIsNone(project["requests"]["video"]["end_image_path"])

    def test_draft_other_validation_is_preserved(self):
        with TemporaryDirectory() as tmp, TestClient(create_app(Path(tmp), "local-test")) as client:
            client.headers["X-Genesis-Token"] = "local-test"
            pid = client.post("/projects", json={"name": "Draft"}).json()["id"]
            for patch in ({"duration_seconds": 0}, {"unexpected": True}, {"project_id": "other"}):
                body = {"project_id": pid, "prompt": "", "end_image_path": "end.png", **patch}
                self.assertEqual(client.put(f"/projects/{pid}/draft/video", json=body).status_code, 422)

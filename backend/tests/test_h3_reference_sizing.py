import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError

from genesis.api.app import create_app
from genesis.contracts.requests import VideoRequest
from genesis.video.minimax_h3 import service
from genesis.video.minimax_h3.reference_sizing import (
    ROLE_METADATA, automatic_sizes, prepare_reference, reference_dimensions, reference_role,
)


def h3_request(**changes):
    return VideoRequest.model_validate({
        "project_id": "project", "model_id": "minimax-h3", "prompt": "A room.",
        "sampler": "lcm", **changes,
    })


class StopBeforeInference(Exception):
    pass


class H3ReferenceSizingTests(unittest.TestCase):
    def test_presets_and_custom_intermediate_size(self):
        for preset, stage, general, character in (
            ("540p", 288, 320, 384), ("720p", 352, 384, 512), ("1080p", 544, 576, 640),
        ):
            with self.subTest(preset=preset):
                boxes = automatic_sizes(preset, stage)
                self.assertEqual(reference_dimensions(1774, 887, "face", boxes), (2 * general, general))
                self.assertEqual(reference_dimensions(2048, 2048, "character", boxes), (character, character))
                self.assertEqual(reference_dimensions(2048, 2048, "auto", boxes), (general, general))
                self.assertEqual(reference_dimensions(2048, 2048, "scene", boxes), (general, general))
                self.assertEqual(reference_dimensions(100, 160, "character", boxes), (100, 160))
        self.assertEqual(automatic_sizes("720p", 416), {"general": 448, "character": 608, "background": 448, "prop": 448})

    def test_filename_tag_precedes_manual_role_and_selects_its_own_limit(self):
        boxes = {"general": 384, "character": 544, "background": 416, "prop": 320}
        for name, role, size in (("char_actor.png", "character", 544), ("BG_room.png", "scene", 416),
                                 ("PROP_car.png", "prop", 320), ("square.png", "auto", 384)):
            with self.subTest(name=name):
                actual = reference_role({"name": name})
                self.assertEqual(actual, role)
                self.assertEqual(reference_dimensions(1024, 1024, actual, boxes), (size, size))
        self.assertEqual(reference_role({"name": "Bg_square.png", ROLE_METADATA: "character"}), "scene")
        self.assertEqual(reference_role({"name": "old_square.png", ROLE_METADATA: "character"}), "character")

    def test_oriented_source_keeps_aspect_and_original_bytes(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            original = folder / "photo.jpg"
            exif = Image.Exif()
            exif[274] = 6
            Image.new("RGB", (1920, 1080)).save(original, exif=exif)
            before = original.read_bytes()
            output, detail = prepare_reference(original, folder / "ref.jpg", "scene", automatic_sizes("720p", 352))
            self.assertEqual(detail["original"], [1080, 1920])
            with Image.open(output) as image:
                self.assertEqual(image.size, (384, 683))
            self.assertEqual(original.read_bytes(), before)

    def test_prepare_h3_request_before_comfy_loads(self):
        from genesis.storage.projects import ProjectStore

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            projects = ProjectStore(root / "data")
            project = projects.create("H3")
            original = root / "sheet.png"
            Image.new("RGB", (2048, 2048)).save(original)
            path = projects.import_input(project.id, original)
            project = projects.get(project.id)
            project.input_metadata[path][ROLE_METADATA] = "character"
            projects.save(project)
            request = h3_request(project_id=project.id, reference_image_paths=[path],
                                 resolution={"preset": "1080p"},
                                 h3_reference_size_overrides={"1080p": {"character": 704}, "720p": {"character": 256}})

            def capture(_root, **args):
                with Image.open(args["references"][0]) as prepared:
                    self.assertEqual(prepared.size, (704, 704))
                self.assertEqual((args["stage1_width"], args["stage1_height"]), (960, 544))
                self.assertEqual(args["upscale_factor"], 2)
                return {}, {}

            modules = {
                "provider": SimpleNamespace(readiness=lambda *_args, **_kwargs: {"ready": True}),
                "graph": SimpleNamespace(build_graph=capture),
                "runtime_identity": SimpleNamespace(validate_runtime=lambda value: value,
                                                    runtime_metadata=lambda *_args: {}),
                "owned_server": SimpleNamespace(),
                "ws_client": SimpleNamespace(),
            }

            def stop(_state):
                raise StopBeforeInference

            with patch.object(service, "_load", side_effect=lambda _root, name: modules[name]):
                engine = service.H3Service(root, root, root / "data/jobs/workspace")
                with self.assertRaises(StopBeforeInference):
                    engine.generate(request, stop, lambda: False)
            with Image.open(path) as untouched:
                self.assertEqual(untouched.size, (2048, 2048))

    def test_role_api_preview_and_queue_copy(self):
        environment = {"GENESIS_RELEASE_TRACK": "minimax-h3-16gb", "GENESIS_MCP_SERVICE": "1"}
        with TemporaryDirectory() as tmp, patch.dict(os.environ, environment):
            root = Path(tmp)
            app = create_app(root / "data", "reference-sizing-test")
            with TestClient(app, headers={"X-Genesis-Token": "reference-sizing-test"}) as client:
                source = app.state.projects.create("source")
                target = app.state.projects.create("target")
                photo = root / "source.png"
                Image.new("RGB", (128, 128)).save(photo)
                path = app.state.projects.import_input(source.id, photo)
                route = f"/projects/{source.id}"
                self.assertEqual(client.put(route + "/h3/reference-roles", json={"roles": {"1": "character"}}).status_code, 404)
                self.assertEqual(client.get(route + "/h3/reference-roles?input=0").json(), {"roles": {"0": "auto"}, "tagged": []})
                self.assertEqual(client.put(route + "/h3/reference-roles", json={"roles": {"0": "character"}}).status_code, 200)
                preview = client.post("/resolution/preview", json={"model_id": "minimax-h3", "resolution": {"preset": "720p"}})
                self.assertEqual(preview.status_code, 200, preview.text)
                self.assertEqual(preview.json()["h3_reference_auto"],
                                 {"general": 384, "character": 512, "background": 384, "prop": 384})
                request = h3_request(project_id=source.id, reference_image_paths=[path],
                                     h3_reference_size_overrides={"720p": {"general": 416}}).model_dump(mode="json")
                added = client.post(route + "/queue/items", json={"kind": "video", "title": "H3", "request": request})
                self.assertEqual(added.status_code, 200, added.text)
                copied = client.post(route + "/queue/copy", json={"target_project_id": target.id, "position": "back"})
                self.assertEqual(copied.status_code, 200, copied.text)
                self.assertEqual(client.get(f"/projects/{target.id}/h3/reference-roles?input=0").json(),
                                 {"roles": {"0": "character"}, "tagged": []})
                item = client.get(f"/projects/{target.id}/queue").json()["items"][0]
                self.assertEqual(item["request"]["h3_reference_size_overrides"], {"720p": {"general": 416}})

    def test_tagged_import_preserves_original_and_background_setting(self):
        environment = {"GENESIS_RELEASE_TRACK": "minimax-h3-16gb", "GENESIS_MCP_SERVICE": "1"}
        with TemporaryDirectory() as tmp, patch.dict(os.environ, environment):
            root = Path(tmp)
            app = create_app(root / "data", "reference-tag-test")
            with TestClient(app, headers={"X-Genesis-Token": "reference-tag-test"}) as client:
                project = app.state.projects.create("source")
                photo = root / "PROP_room.png"
                Image.new("RGB", (1024, 1024)).save(photo)
                route = f"/projects/{project.id}"
                imported = client.post(route + "/inputs/batch", json={"paths": [str(photo)], "h3_reference_tag": "BG"})
                self.assertEqual(imported.status_code, 200, imported.text)
                imported_path = imported.json()["paths"][0]
                metadata = imported.json()["project"]["input_metadata"][imported_path]
                self.assertEqual(metadata["name"], "BG_room.png")
                self.assertEqual(metadata["original_name"], "PROP_room.png")
                self.assertEqual(Path(imported_path).read_bytes(), photo.read_bytes())
                roles = client.get(route + "/h3/reference-roles?input=0")
                self.assertEqual(roles.json(), {"roles": {"0": "scene"}, "tagged": [0]})
                changed = client.put(route + "/h3/reference-roles", json={"roles": {"0": "character"}})
                self.assertEqual(changed.status_code, 422, changed.text)

    def test_invalid_sizes_and_shared_model(self):
        for preset, pixels in (("720p", 300), ("720p", 2112), ("4k", 640), ("720p", "640")):
            with self.assertRaises(ValidationError):
                h3_request(h3_reference_size_overrides={preset: {"general": pixels}})
        with self.assertRaises(ValidationError):
            VideoRequest(project_id="project", prompt="A room.",
                         h3_reference_size_overrides={"720p": {"character": 640}})

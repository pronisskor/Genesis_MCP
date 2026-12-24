import json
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
    ROLE_METADATA, automatic_sizes, prepare_reference, reference_boxes, reference_dimensions, reference_role,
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
        for preset, stage, short_edge, character, prop in (
            ("540p", 288, 320, 384, 224), ("720p", 352, 384, 512, 224), ("1080p", 544, 576, 640, 320),
        ):
            with self.subTest(preset=preset):
                boxes = automatic_sizes(preset, stage)
                self.assertEqual(boxes["prop"], prop)
                self.assertEqual(reference_dimensions(1774, 887, "prop", boxes), (2 * prop, prop))
                self.assertEqual(reference_dimensions(2048, 2048, "character", boxes), (character, character))
                self.assertEqual(reference_dimensions(1774, 887, "character", boxes), (2 * character, character))
                self.assertEqual(reference_dimensions(887, 1774, "character", boxes), (character, 2 * character))
                self.assertEqual(reference_dimensions(2048, 2048, "scene", boxes), (short_edge, short_edge))
                self.assertEqual(reference_dimensions(100, 160, "character", boxes), (100, 160))
        self.assertEqual(reference_dimensions(2048, 512, "character", automatic_sizes("720p", 352)), (1024, 256))
        self.assertEqual(automatic_sizes("720p", 416), {"character": 608, "background": 448, "prop": 224})

    def test_adjustment_applies_to_the_selected_presets_automatic_values(self):
        plan = SimpleNamespace(stage1_width=640, stage1_height=352)
        request = h3_request(resolution={"preset": "720p"}, h3_reference_size_overrides={
            "720p": {"auto_offset": 96, "background": 512}, "1080p": {"auto_offset": -192},
        })
        restored = VideoRequest.model_validate_json(request.model_dump_json())
        self.assertEqual(reference_boxes(plan, restored), {"character": 608, "background": 512, "prop": 320})
        restored.resolution.preset = "540p"
        self.assertEqual(reference_boxes(plan, restored), automatic_sizes("540p", 352))
        restored.resolution.preset = "1080p"
        self.assertEqual(reference_boxes(SimpleNamespace(stage1_width=960, stage1_height=544), restored),
                         {"character": 448, "background": 384, "prop": 128})

    def test_filename_tag_precedes_manual_role_and_selects_its_own_limit(self):
        boxes = {"character": 544, "background": 416, "prop": 320}
        for name, role, size in (("char_actor.png", "character", 544), ("BG_room.png", "scene", 416),
                                 ("PROP_car.png", "prop", 320), ("square.png", "prop", 320)):
            with self.subTest(name=name):
                actual = reference_role({"name": name})
                self.assertEqual(actual, role)
                self.assertEqual(reference_dimensions(1024, 1024, actual, boxes), (size, size))
        self.assertEqual(reference_role({"name": "Bg_square.png", ROLE_METADATA: "character"}), "scene")
        self.assertEqual(reference_role({"name": "old_square.png", ROLE_METADATA: "character"}), "character")
        for role in ("auto", "face"):
            self.assertEqual(reference_role({ROLE_METADATA: role}), "prop")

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
            Image.new("RGB", (2048, 1024)).save(original)
            path = projects.import_input(project.id, original)
            prop_photo = root / "car.png"
            Image.new("RGB", (1600, 800)).save(prop_photo)
            prop_path = projects.import_input(project.id, prop_photo)
            project = projects.get(project.id)
            project.input_metadata[path][ROLE_METADATA] = "character"
            projects.save(project)
            request = h3_request(project_id=project.id, reference_image_paths=[path, prop_path],
                                 resolution={"preset": "720p"},
                                 h3_reference_size_overrides={"720p": {"character": 704},
                                                              "1080p": {"character": 256, "auto_offset": 96}})

            def capture(_root, **args):
                with Image.open(args["references"][0]) as prepared:
                    self.assertEqual(prepared.size, character_size)
                with Image.open(args["references"][1]) as prepared:
                    self.assertEqual(prepared.size, prop_size)
                self.assertEqual((args["stage1_width"], args["stage1_height"]), stage_size)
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
                for preset, stage_size, character_size, prop_size in (
                    ("720p", (640, 352), (1408, 704), (448, 224)),
                    ("1080p", (960, 544), (512, 256), (832, 416)),
                ):
                    with self.subTest(preset=preset), self.assertRaises(StopBeforeInference):
                        request.resolution.preset = preset
                        engine.generate(request, stop, lambda: False)
            with Image.open(path) as untouched:
                self.assertEqual(untouched.size, (2048, 1024))

    def test_continuation_frame_uses_background_size_before_comfy_loads(self):
        from genesis.storage.projects import ProjectStore
        from genesis.video.minimax_continuation import H3ContinuationInput

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            projects = ProjectStore(root / "data")
            project = projects.create("H3 continuation")
            sources = [root / name for name in ("CHAR_last.png", "CHAR_actor.png", "PROP_car.png")]
            colors = ("blue", "red", "green")
            for source, color in zip(sources, colors):
                Image.new("RGB", (1024, 1024), color).save(source)
            paths = [projects.import_input(project.id, source) for source in sources]
            modules = {
                "provider": SimpleNamespace(readiness=lambda *_args, **_kwargs: {"ready": True}),
                "runtime_identity": SimpleNamespace(validate_runtime=lambda value: value,
                                                    runtime_metadata=lambda *_args: {}),
                "owned_server": SimpleNamespace(), "ws_client": SimpleNamespace(),
            }

            def capture(_root, **args):
                self.assertTrue(args["continuation"])
                self.assertEqual(args["prompt"], request.prompt)
                self.assertEqual(len(args["references"]), 3)
                for index, (prepared, size, color) in enumerate(zip(args["references"], expected, colors), 1):
                    self.assertEqual(prepared.name, f"reference-{index:02d}.png")
                    with Image.open(prepared) as image:
                        self.assertEqual(image.size, size)
                        self.assertEqual(image.getpixel((0, 0)), Image.new("RGB", (1, 1), color).getpixel((0, 0)))
                return {}, {}

            def stop(_state):
                raise StopBeforeInference

            modules["graph"] = SimpleNamespace(build_graph=capture)
            cases = (
                ("540p", "16:9", (1024, 576), {}, (569, 320), 384, 224),
                ("720p", "16:9", (1280, 704), {}, (698, 384), 512, 224),
                ("1080p", "16:9", (1920, 1088), {}, (1016, 576), 640, 320),
                ("720p", "9:16", (704, 1280), {}, (384, 698), 512, 224),
                ("720p", "16:9", (1280, 704), {"background": 512}, (931, 512), 512, 224),
                ("720p", "16:9", (1280, 704), {"auto_offset": 96}, (873, 480), 608, 320),
                ("720p", "16:9", (128, 64), {}, (128, 64), 512, 224),
            )
            with patch.object(service, "_load", side_effect=lambda _root, name: modules[name]):
                engine = service.H3Service(root, root, root / "data/jobs/workspace")
                for queued in (True, False):
                    for preset, ratio, original, override, frame_size, character, prop in cases:
                        with self.subTest(queued=queued, preset=preset, ratio=ratio, override=override, original=original):
                            Image.new("RGB", original, colors[0]).save(paths[0])
                            before = [Path(path).read_bytes() for path in paths]
                            expected = (frame_size, (character, character), (prop, prop))
                            request = H3ContinuationInput(
                                project_id=project.id, prompt="Continue <Picture 1> with <Picture 2> and <Picture 3>.",
                                sampler="lcm", reference_image_paths=paths, queued_scene=queued,
                                resolution={"preset": preset, "ratio": ratio},
                                h3_reference_size_overrides={preset: override},
                            )
                            with self.assertRaises(StopBeforeInference):
                                engine.generate(request, stop, lambda: False)
                            self.assertEqual([Path(path).read_bytes() for path in paths], before)
                            self.assertEqual(request.reference_image_paths, paths)
                metadata_paths = list((root / "data/h3-runs").glob("*/metadata.json"))
                self.assertEqual(len(metadata_paths), 2 * len(cases))
                for metadata_path in metadata_paths:
                    detail = json.loads(metadata_path.read_text(encoding="utf-8"))["h3_reference_sizes"][0]
                    self.assertEqual(detail["role"], "scene")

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
                self.assertEqual(client.get(route + "/h3/reference-roles?input=0").json(), {"roles": {"0": "prop"}, "tagged": []})
                legacy = client.put(route + "/h3/reference-roles", json={"roles": {"0": "face"}})
                self.assertEqual(legacy.json(), {"roles": {"0": "prop"}})
                self.assertEqual(client.put(route + "/h3/reference-roles", json={"roles": {"0": "character"}}).status_code, 200)
                for ratio, dimensions in (("16:9", (1280, 704)), ("9:16", (704, 1280))):
                    preview = client.post("/resolution/preview", json={
                        "model_id": "minimax-h3", "resolution": {"preset": "720p", "ratio": ratio},
                    })
                    self.assertEqual(preview.status_code, 200, preview.text)
                    plan = preview.json()
                    self.assertEqual((plan["final_width"], plan["final_height"]), dimensions)
                    self.assertEqual(plan["h3_reference_auto"], {"character": 512, "background": 384, "prop": 224})
                for preset, pixels in (("540p", 224), ("1080p", 320)):
                    preview = client.post("/resolution/preview", json={
                        "model_id": "minimax-h3", "resolution": {"preset": preset},
                    })
                    self.assertEqual(preview.status_code, 200, preview.text)
                    self.assertEqual(preview.json()["h3_reference_auto"]["prop"], pixels)
                request = h3_request(project_id=source.id, reference_image_paths=[path],
                                     h3_reference_size_overrides={"720p": {"prop": 416}}).model_dump(mode="json")
                request["h3_reference_size_overrides"]["720p"]["general"] = 640
                added = client.post(route + "/queue/items", json={"kind": "video", "title": "H3", "request": request})
                self.assertEqual(added.status_code, 200, added.text)
                copied = client.post(route + "/queue/copy", json={"target_project_id": target.id, "position": "back"})
                self.assertEqual(copied.status_code, 200, copied.text)
                self.assertEqual(client.get(f"/projects/{target.id}/h3/reference-roles?input=0").json(),
                                 {"roles": {"0": "character"}, "tagged": []})
                item = client.get(f"/projects/{target.id}/queue").json()["items"][0]
                self.assertEqual(item["request"]["h3_reference_size_overrides"], {"720p": {"prop": 416}})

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
                h3_request(h3_reference_size_overrides={preset: {"prop": pixels}})
        for offset in (32, 2016, "96", True):
            with self.assertRaises(ValidationError):
                h3_request(h3_reference_size_overrides={"720p": {"auto_offset": offset}})
        with self.assertRaises(ValidationError):
            VideoRequest(project_id="project", prompt="A room.",
                         h3_reference_size_overrides={"720p": {"character": 640}})

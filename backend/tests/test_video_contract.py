"""Request mapping regressions: modes, guide strength, seeds and rejected inputs."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import ValidationError
from genesis.contracts.requests import VideoRequest
from genesis.video.adapter import build_engine_request
from genesis.video.service import VideoService
from ltx_py_engine.contracts.engine_adapter_types import EngineCancelled


class VideoContractTests(unittest.TestCase):
    def test_text_request_preserves_negative_prompt_and_seed(self):
        req = VideoRequest(project_id="project", prompt="A bright room", negative_prompt="music", seed=17)
        mapped = build_engine_request(req, job_id="job-1")
        self.assertEqual(mapped["inputs"]["video_mode"], "t2v")
        self.assertEqual(mapped["inputs"]["negative_prompt"], "music")
        self.assertEqual(mapped["inputs"]["seed"], 17)
        self.assertEqual(mapped["inputs"]["duration_seconds"], 5)
        self.assertEqual(mapped["inputs"]["fps"], 24)
        self.assertEqual(mapped["profile"], "auto")

    def test_start_and_end_images_share_configured_strength(self):
        req = VideoRequest(project_id="project", prompt="Transition", start_image_path="start.png",
                           end_image_path="end.png", image_condition_strength=0.75)
        mapped = build_engine_request(req, job_id="job-2")
        self.assertEqual(mapped["inputs"]["video_mode"], "start_end")
        self.assertEqual(mapped["inputs"]["input_image"], "start.png")
        self.assertEqual(mapped["inputs"]["end_image"], "end.png")
        self.assertEqual(mapped["inputs"]["start_image_strength"], 0.75)
        self.assertEqual(mapped["inputs"]["end_image_strength"], 0.75)

    def test_one_image_selects_image_to_video(self):
        mapped = build_engine_request(VideoRequest(project_id="p", prompt="Move", start_image_path="start.png"), job_id="j")
        self.assertEqual(mapped["inputs"]["video_mode"], "i2v")
        self.assertNotIn("end_image", mapped["inputs"])

    def test_invalid_requests_do_not_reach_engine(self):
        for values in [{"end_image_path": "end.png"}, {"duration_seconds": 0}, {"prompt": " "},
                       {"image_condition_strength": 1.1}, {"fps": 0}, {"seed": -1}, {"sampler": "bad"}]:
            with self.subTest(values=values), self.assertRaises(ValidationError):
                VideoRequest(**({"project_id": "p", "prompt": "valid"} | values))

    def test_job_id_cannot_escape_workspace(self):
        with self.assertRaises(ValueError):
            build_engine_request(VideoRequest(project_id="p", prompt="valid"), job_id="../outside")

    def test_cancel_before_setup_does_not_create_workspace(self):
        with TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "jobs"
            service = VideoService(model_root=Path(tmp) / "models", workspace=workspace)
            with self.assertRaises(EngineCancelled):
                service.generate(VideoRequest(project_id="p", prompt="valid"), lambda event: None, lambda: True)
            self.assertFalse(workspace.exists())


if __name__ == "__main__":
    unittest.main()

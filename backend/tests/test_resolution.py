import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image
from genesis.contracts.requests import ResolutionRequest, VideoRequest
from genesis.resolution import resolve_resolution, source_size
from genesis.video.adapter import build_engine_request
from ltx_py_engine.generation.ltx_common.gguf_job import resolve_8gb_dimensions
from fastapi.testclient import TestClient
from genesis.api.app import create_app


class ResolutionTests(unittest.TestCase):
    def test_arrow_output_table_matches_preview_and_engine_for_both_bases(self):
        outputs=[(608,352),(736,416),(864,480),(960,544),(1056,608),(1152,640),(1216,672),(1280,736),(1344,768),(1376,768),(1504,832),(1664,928),(1824,1024),(1920,1088)]
        with TemporaryDirectory() as tmp:
            start=Path(tmp)/'start.png'
            Image.new('RGB',(1920,1080)).save(start)
            for basis in ['video','image']:
                for width,height in outputs:
                    with self.subTest(basis=basis,output=(width,height)):
                        target=width*height/1_000_000
                        resolution=ResolutionRequest(target_mp=target,ratio='16:9',ratio_basis=basis)
                        plan=resolve_resolution(resolution,(1920,1080))
                        self.assertEqual((plan.stage1_width,plan.stage1_height),(width,height))
                        self.assertEqual((plan.final_width,plan.final_height),(width*2,height*2))
                        request=VideoRequest(project_id='p',prompt='Exact output',start_image_path=str(start),resolution=resolution)
                        engine=build_engine_request(request,job_id='arrow-size')
                        self.assertEqual(engine['inputs']['resolution_target_mp'],target)
                        self.assertEqual(resolve_8gb_dimensions(engine['inputs']),(width*2,height*2))

    def test_draft_precision_survives_reopen_before_prompt_exists(self):
        with TemporaryDirectory() as tmp:
            with TestClient(create_app(Path(tmp),"local-test")) as client:
                client.headers["X-Genesis-Token"]="local-test"
                project=client.post("/projects",json={"name":"Draft"}).json()
                pid=project["id"]
                request={"project_id":pid,"prompt":"","resolution":{"target_mp":0.147456}}
                self.assertEqual(client.put(f"/projects/{pid}/draft/video",json=request).status_code,200)
                reopened=client.get(f"/projects/{pid}").json()
                self.assertEqual(reopened["requests"]["video"]["resolution"]["target_mp"],0.147456)
                self.assertEqual(client.post("/jobs/video",json=request).status_code,422)
    def test_selected_ratio_matches_resize_box_examples(self):
        for target, expected in [(0.2,(1216,640)),(0.3,(1472,832)),(0.4,(1664,960))]:
            with self.subTest(target=target):
                plan = resolve_resolution(ResolutionRequest(target_mp=target,ratio="16:9"))
                self.assertEqual((plan.final_width,plan.final_height),expected)
                self.assertEqual(plan.target_mp,target)

    def test_image_ratio_uses_input_ratio_node_not_selected_ratio_node(self):
        plan = resolve_resolution(ResolutionRequest(target_mp=0.2,ratio_basis="image"), (1920,1080))
        self.assertEqual((plan.final_width,plan.final_height),(1152,704))
        self.assertEqual(plan.ratio_basis,"image")

    def test_presets_keep_working_dimensions_and_add_1080(self):
        for preset, expected in [("540p",(1024,576)),("720p",(1280,704)),("1080p",(1920,1088))]:
            plan = resolve_resolution(ResolutionRequest(preset=preset))
            self.assertEqual((plan.final_width,plan.final_height),expected)
            portrait = resolve_resolution(ResolutionRequest(preset=preset,ratio="9:16"))
            self.assertEqual((portrait.final_width,portrait.final_height),expected[::-1])

    def test_missing_image_basis_returns_visible_fallback(self):
        plan = resolve_resolution(ResolutionRequest(ratio_basis="image"))
        self.assertEqual(plan.ratio_basis,"video")
        self.assertTrue(plan.image_basis_fallback)

    def test_all_eight_ratios_have_valid_final_dimensions(self):
        for ratio in ["1:2","2:1","2:3","3:2","3:4","4:3","16:9","9:16"]:
            plan = resolve_resolution(ResolutionRequest(ratio=ratio,target_mp=0.35))
            self.assertEqual(plan.final_width % 64,0)
            self.assertEqual(plan.final_height % 64,0)
            self.assertEqual(plan.target_mp,0.35)
            x,y = map(int,ratio.split(":"))
            self.assertEqual(plan.final_width > plan.final_height,x > y)

    def test_adapter_and_engine_use_same_preview_even_with_portrait_input(self):
        with TemporaryDirectory() as tmp:
            start = Path(tmp)/"start.png"
            Image.new("RGB",(900,1600)).save(start)
            req = VideoRequest(project_id="p",prompt="City",start_image_path=str(start),
                resolution=ResolutionRequest(ratio="16:9",target_mp=0.2,ratio_basis="video"))
            mapped = build_engine_request(req,job_id="job")
            self.assertEqual(resolve_8gb_dimensions(mapped["inputs"]),(1216,640))
            self.assertEqual(mapped["inputs"]["resolution_target_mp"],0.2)


class SourcePhotoResolutionTests(unittest.TestCase):
    def test_landscape_and_portrait_keep_nearby_size_with_less_ratio_error(self):
        for size, expected in [((1672, 941), (1600, 896)), ((941, 1672), (896, 1600))]:
            with self.subTest(size=size):
                plan = resolve_resolution(ResolutionRequest(ratio_basis='image', source_size_auto=True), size)
                self.assertEqual((plan.final_width, plan.final_height), expected)
                self.assertLess(abs(plan.final_width / plan.final_height / (size[0] / size[1]) - 1), .01)
                for actual, original in zip(expected, size):
                    self.assertLessEqual(abs(actual / original - 1), .05)

    def test_original_size_auto_keeps_source_dimensions_instead_of_doubling_them(self):
        for size in [(1024, 576), (768, 1024), (1024, 1024), (900, 1600), (1001, 777)]:
            with self.subTest(size=size):
                plan = resolve_resolution(ResolutionRequest(ratio_basis='image', source_size_auto=True), size)
                self.assertEqual((plan.source_width, plan.source_height), size)
                self.assertEqual(plan.target_mp, size[0] * size[1] / 4_000_000)
                self.assertTrue(plan.is_custom)
                self.assertEqual(plan.stage1_width % 32, 0)
                self.assertEqual(plan.stage1_height % 32, 0)
                self.assertEqual(plan.final_width % 64, 0)
                self.assertEqual(plan.final_height % 64, 0)
                self.assertLessEqual(abs(plan.final_width / size[0] - 1), .05)
                self.assertLessEqual(abs(plan.final_height / size[1] - 1), .05)
        arbitrary = resolve_resolution(ResolutionRequest(ratio_basis='image', source_size_auto=True), (1001, 777))
        self.assertEqual((arbitrary.final_width, arbitrary.final_height), (960, 768))

    def test_preview_adapter_engine_agree_without_changing_generation_settings(self):
        with TemporaryDirectory() as tmp:
            for size in [(1672, 941), (941, 1672), (900, 1600)]:
                with self.subTest(size=size):
                    photo = Path(tmp) / 'source.png'
                    Image.new('RGB', size).save(photo)
                    request = VideoRequest(project_id='p', prompt='keep prompt', duration_seconds=60,
                        start_image_path=str(photo), resolution=ResolutionRequest(ratio_basis='image', source_size_auto=True))
                    before = request.model_dump()
                    plan = resolve_resolution(request.resolution, source_size(str(photo)))
                    mapped = build_engine_request(request, job_id='photo-ratio')
                    self.assertEqual(resolve_8gb_dimensions(mapped['inputs']), (plan.final_width, plan.final_height))
                    self.assertEqual(mapped['inputs']['resolution_target_mp'], plan.target_mp)
                    self.assertEqual(request.model_dump(), before)
                    self.assertEqual(mapped['inputs']['prompt'], 'keep prompt')
                    self.assertEqual(mapped['inputs']['duration_seconds'], 60)

    def test_exif_orientation_uses_visible_original_dimensions(self):
        with TemporaryDirectory() as tmp:
            photo = Path(tmp) / 'turned.jpg'
            exif = Image.Exif()
            exif[274] = 6
            Image.new('RGB', (1600, 900)).save(photo, exif=exif)
            self.assertEqual(source_size(str(photo)), (900, 1600))
            plan = resolve_resolution(ResolutionRequest(ratio_basis='image', source_size_auto=True), source_size(str(photo)))
            self.assertEqual((plan.final_width, plan.final_height), (896, 1600))

    def test_explicit_mp_preserves_manual_calculation_and_missing_photo_falls_back(self):
        manual = ResolutionRequest(ratio_basis='image', source_size_auto=True, target_mp=.2)
        plan = resolve_resolution(manual, (1920, 1080))
        self.assertEqual((plan.final_width, plan.final_height), (1152, 704))
        missing = resolve_resolution(ResolutionRequest(ratio_basis='image', source_size_auto=True))
        self.assertTrue(missing.image_basis_fallback)
        self.assertEqual((missing.final_width, missing.final_height), (1024, 576))

    def test_auto_size_retains_existing_mp_and_output_range_errors(self):
        for size in [(64, 64), (20000, 12000), (1000, 200), (8440, 1000)]:
            with self.subTest(size=size), self.assertRaises(ValueError):
                resolve_resolution(ResolutionRequest(ratio_basis='image', source_size_auto=True), size)

    def test_variable_upscale_compares_aligned_final_size_to_original(self):
        for factor, expected in [(1.5, (1600, 896)), (2.35, (1664, 896)), (4, (1664, 896))]:
            with self.subTest(factor=factor):
                plan = resolve_resolution(ResolutionRequest(ratio_basis='image', source_size_auto=True), (1672, 941),
                    upscale_factor=factor, minimum_dimension=32)
                self.assertEqual((plan.final_width, plan.final_height), expected)
                self.assertEqual(plan.final_width % 32, 0)
                self.assertEqual(plan.final_height % 32, 0)
                self.assertLessEqual(abs(plan.final_width / 1672 - 1), .05)
                self.assertLessEqual(abs(plan.final_height / 941 - 1), .05)

    def test_unavailable_nearby_candidate_uses_nearest_aligned_output(self):
        plan = resolve_resolution(ResolutionRequest(ratio_basis='image', source_size_auto=True), (257, 400),
            upscale_factor=2.35, minimum_dimension=32)
        self.assertEqual((plan.stage1_width, plan.stage1_height), (128, 160))
        self.assertEqual((plan.final_width, plan.final_height), (288, 384))

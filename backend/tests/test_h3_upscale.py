"""User-selected H3 scale survives API, drafts, queue and chat; CPU only."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from PIL import Image
from pydantic import ValidationError
from fastapi.testclient import TestClient
from genesis.api.app import create_app
from genesis.contracts.requests import VideoRequest, ResolutionRequest
from genesis.resolution import resolve_resolution
from genesis.video.providers import VideoProviders
from genesis.chat.contracts import ChatAction
from genesis.chat.service import ChatService

ROOT = Path(__file__).resolve().parents[2]
def graph_module():
    spec=importlib.util.spec_from_file_location('h3_scale_contract',ROOT/'video-addons/h3/graph.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

class H3UpscaleTests(unittest.TestCase):
    def test_legacy_default_and_model_limits(self):
        self.assertEqual(VideoRequest(project_id='p',prompt='scene').upscale_factor,2)
        provider=VideoProviders(ROOT/'video-addons')
        caps=provider.get('minimax-h3')['capabilities']
        self.assertEqual(caps['upscale_range'],{'min':1,'max':4,'default':2,'step':.05,'alignment':32})
        for scale in (1,1.05,1.23,1.5,2,3,4):
            value=VideoRequest(project_id='p',model_id='minimax-h3',prompt='scene',reference_image_paths=['photo'],upscale_factor=scale)
            self.assertEqual(provider.validate(value)['id'],'minimax-h3')
        for scale in (0,.99,4.01,float('nan'),float('inf')):
            with self.subTest(scale=scale),self.assertRaises(ValidationError):
                VideoRequest(project_id='p',model_id='minimax-h3',prompt='scene',upscale_factor=scale)
        for scale in (1,1.5,3,4):
            with self.subTest(scale=scale),self.assertRaises(ValidationError):
                VideoRequest(project_id='p',prompt='scene',upscale_factor=scale)

    def test_exact_aligned_output_and_graph_keep_stage1_and_audio(self):
        module=graph_module()
        for scale,output in ((1,(512,288)),(1.05,(544,288)),(1.5,(768,448)),(2,(1024,576)),(3,(1536,864)),(4,(2048,1152))):
            with self.subTest(scale=scale):
                plan=resolve_resolution(ResolutionRequest(),upscale_factor=scale,minimum_dimension=32)
                self.assertEqual((plan.stage1_width,plan.stage1_height),(512,288))
                self.assertEqual((plan.final_width,plan.final_height),output)
                graph,metadata=module.build_graph(ROOT/'video-addons/h3',prompt='scene',references=['photo.png'],seconds=5,seed=190,stage1_width=512,stage1_height=288,upscale_factor=scale)
                self.assertEqual(graph['197']['inputs']['mode.scale'],scale)
                self.assertEqual((metadata['width'],metadata['height']),output)
                self.assertEqual(metadata['video_latent_upscale'],scale)
                self.assertEqual(graph['198']['inputs']['audio_latent'],['196',1])
                self.assertEqual(graph['141']['inputs']['width'],512)
                self.assertEqual(graph['141']['inputs']['height'],288)
                self.assertEqual(graph['194']['inputs']['step'],7)
                self.assertEqual(graph['185']['inputs']['steps'],8)
                self.assertEqual(metadata['request_overrides']['original_upscale_factor'],2)

    def test_portrait_custom_mp_image_basis_and_small_stage_remain_on_grid(self):
        for ratio in ('16:9','9:16','2:1','1:2','3:2','2:3','4:3','3:4'):
            for basis in ('video','image'):
                request=ResolutionRequest(ratio=ratio,ratio_basis=basis,target_mp=.3)
                base=resolve_resolution(request,(900,1600))
                for scale in (1,1.05,1.5,2,3,4):
                    plan=resolve_resolution(request,(900,1600),upscale_factor=scale,minimum_dimension=32)
                    self.assertEqual((plan.stage1_width,plan.stage1_height),(base.stage1_width,base.stage1_height))
                    self.assertEqual((plan.final_width,plan.final_height),tuple(round(v*scale/32)*32 for v in (base.stage1_width,base.stage1_height)))
        small=resolve_resolution(ResolutionRequest(target_mp=.01),upscale_factor=1,minimum_dimension=32)
        self.assertGreaterEqual(min(small.final_width,small.final_height),32)

    def test_preview_validates_provider_without_gpu_and_matches_selected_scale(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=create_app(Path(tmp),'local-test',video_addon_root=ROOT/'video-addons')
            client=TestClient(app);client.headers['X-Genesis-Token']='local-test'
            try:
                response=client.post('/resolution/preview',json={'model_id':'minimax-h3','upscale_factor':1.5,'resolution':{}})
                self.assertEqual(response.status_code,200,response.text)
                plan=response.json()
                self.assertEqual((plan['final_width'],plan['final_height'],plan['upscale_factor']),(768,448,1.5))
                legacy=client.post('/resolution/preview',json={'resolution':{}}).json()
                self.assertEqual((legacy['final_width'],legacy['final_height']),(1024,576))
                for body in ({'model_id':'ltx-2.3','upscale_factor':3},{'model_id':'missing','upscale_factor':2},{'model_id':'minimax-h3','upscale_factor':4.01}):
                    self.assertEqual(client.post('/resolution/preview',json={'resolution':{},**body}).status_code,422)
                self.assertIsNone(app.state.jobs.active_id)
            finally:app.state.queue.shutdown();app.state.jobs.shutdown()

    def test_draft_queue_chat_round_trip_and_model_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=create_app(Path(tmp),'local-test',video_addon_root=ROOT/'video-addons')
            client=TestClient(app);client.headers['X-Genesis-Token']='local-test'
            try:
                project=app.state.projects.create('scale')
                photo=Path(tmp)/'original.png';Image.new('RGB',(96,64)).save(photo)
                app.state.projects.import_input(project.id,photo)
                def action(name,payload):
                    return app.state.chat.actions.execute(project.id,ChatAction(name=name,arguments=json.dumps(payload)))
                action('set_draft',{'kind':'video','request':{'model_id':'minimax-h3','prompt':'scene','reference_image_paths':['input:0'],'upscale_factor':1.5}})
                self.assertEqual(client.get('/projects/'+project.id).json()['requests']['video']['upscale_factor'],1.5)
                item=action('add_item',{'kind':'video','request':{}})['added_id']
                action('update_item',{'id':item,'entry':{'kind':'video','request':{'upscale_factor':3}}})
                action('update_item',{'id':item,'entry':{'kind':'video','request':{'prompt':'new scene'}}})
                queue=client.get('/projects/'+project.id+'/queue').json()
                self.assertEqual(queue['items'][0]['request']['upscale_factor'],3)
                self.assertEqual(app.state.projects.get(project.id).requests['video']['upscale_factor'],1.5)
                action('set_draft',{'kind':'video','request':{'model_id':'ltx-2.3'}})
                self.assertEqual(app.state.projects.get(project.id).requests['video']['upscale_factor'],2)
                action('set_draft',{'kind':'video','request':{'model_id':'minimax-h3'}})
                self.assertEqual(app.state.projects.get(project.id).requests['video']['upscale_factor'],2)
                with self.assertRaises(ValueError):
                    action('set_draft',{'kind':'video','request':{'model_id':'ltx-2.3','upscale_factor':3}})
                self.assertIsNone(app.state.jobs.active_id)
                self.assertTrue(photo.exists())
            finally:app.state.queue.shutdown();app.state.jobs.shutdown()

    def test_provider_guide_exposes_field_and_removes_fixed_x2_claim(self):
        providers=VideoProviders(ROOT/'video-addons')
        guide=providers.prompt_guide('minimax-h3')['text']
        self.assertIn('upscale_factor',guide)
        self.assertNotIn('after video latent x2 upscaling',guide)
        self.assertIn('upscale_factor',ChatService.production_guide({'id':'minimax-h3'}))

    def test_result_context_keeps_result_scale_separate_from_current_draft(self):
        from genesis.contracts.projects import ResultRecord
        with tempfile.TemporaryDirectory() as tmp:
            app=create_app(Path(tmp),'local-test',video_addon_root=ROOT/'video-addons')
            try:
                project=app.state.projects.create('result context')
                project.requests['video']={'model_id':'minimax-h3','upscale_factor':3}
                project.results.append(ResultRecord(id='a'*32,job_id='b'*32,path='owned.mp4',media_type='video/mp4',size_bytes=1,sha256='x',created_at='now',metadata={'model_id':'minimax-h3','upscale_factor':1.5,'video_latent_upscale':1.5}))
                app.state.projects.save(project)
                context=app.state.chat.actions.context(project.id)
                self.assertEqual(context['drafts']['video']['upscale_factor'],3)
                self.assertEqual(context['results'][0]['metadata']['upscale_factor'],1.5)
                self.assertEqual(context['results'][0]['metadata']['video_latent_upscale'],1.5)
            finally:app.state.queue.shutdown();app.state.jobs.shutdown()

if __name__=='__main__':unittest.main(verbosity=2)

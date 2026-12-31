import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
import wave
from fastapi.testclient import TestClient
from PIL import Image
from genesis.api.app import create_app
from genesis.automation.mcp_dispatch import McpError
from genesis.contracts.requests import GeneratedArtifact
from genesis.contracts.projects import ResultRecord
from ltx_py_engine.contracts.engine_adapter_types import EngineCancelled


class McpAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.app=create_app(self.root/'data','adapter-fixture')
        self.client=TestClient(self.app,headers={'X-Genesis-Token':'adapter-fixture'});self.client.__enter__()
        self.a=self.app.state.projects.create('A');self.b=self.app.state.projects.create('B')
        self.source=self.root/'chosen';self.source.mkdir();Image.new('RGB',(256,256),(30,80,120)).save(self.source/'photo.png')
        self.grant=dict(installation_id='a'*24,grant_id='b'*32,projects=[self.a.id,self.b.id],rights=['read','write','generate','cancel'],features=['video','image','voice','music','upscale','cut'],import_roots=[{'id':'chosen','path':str(self.source)}],allow_create=True)
        self.adapter=self.app.state.mcp_adapters;self.release=threading.Event();self.release.set();self.computations=0
        def image(request,emit,cancelled,workspace):
            self.computations+=1;emit({'stage':'cpu-fixture','progress':.3})
            while not self.release.wait(.01):
                if cancelled():raise EngineCancelled()
            workspace.mkdir(parents=True,exist_ok=True);file=workspace/'fixture.png';Image.new('RGB',(256,256)).save(file)
            return [GeneratedArtifact(path=file,media_type='image/png',metadata={'width':256,'height':256,'fixture_only':True})]
        self.app.state.jobs.services['image']=image

    def tearDown(self):
        self.release.set();self.client.__exit__(None,None,None);self.temp.cleanup()

    def call(self,tool,args,grant=None):
        grant=grant or self.grant
        identity=json.dumps([grant['installation_id'],grant['grant_id'],args.get('project_id','installation'),args.get('request_key')],separators=(',',':'))
        return self.app.state.mcp.execute(dict(tool=tool,arguments=args,grant=grant,effect_key=hashlib.sha256(identity.encode()).hexdigest() if args.get('request_key') else None))

    def ready_fixture(self):
        self.adapter.ensure_ready=lambda *args:None

    def h3_contract_fixture(self):
        # Only provider metadata is supplied; the original validation and copy code run unchanged.
        original=self.app.state.video_providers.get
        def get(identity):
            if identity!='minimax-h3':return original(identity)
            return {'id':identity,'capabilities':{'input_mode':'references','min_reference_images':1,'max_reference_images':9,
                'max_reference_audios':3,'negative_prompt':False,'fps':24,'samplers':['lcm'],'upscale':2,'duration':{'min':1,'max':16},
                'first_pass_steps':{'min':1,'max':6,'default':6},'refine_steps':{'min':0,'max':1,'default':1}}}
        self.app.state.video_providers.get=get

    def image_args(self,key='generate-one',project=None):
        return dict(project_id=project or self.a.id,request_key=key,kind='image',request={'prompt':'  CPU fixture\n그대로  ','width':256,'height':256})

    def test_reference_import_tags_match_the_gui_without_changing_original_files(self):
        from genesis.video.minimax_h3.reference_sizing import reference_role
        original=(self.source/'photo.png').read_bytes()
        for tag,role in [('CHAR','character'),('BG','scene'),('PROP','prop')]:
            imported=self.call('genesis_assets',dict(action='import',project_id=self.a.id,request_key='tag-'+tag,kind='image',root_id='chosen',relative_path='photo.png',h3_reference_tag=tag))
            project=self.app.state.projects.get(self.a.id);index=int(imported['asset_id'].split(':')[1]);metadata=project.input_metadata[project.inputs[index]]
            self.assertEqual(metadata['name'],tag+'_photo.png');self.assertEqual(metadata['original_name'],'photo.png')
            self.assertEqual(reference_role(metadata),role)
        with self.assertRaisesRegex(McpError,'INVALID_INPUT'):
            self.call('genesis_assets',dict(action='import',project_id=self.a.id,request_key='tag-invalid',kind='image',root_id='chosen',relative_path='photo.png',h3_reference_tag='GENERAL'))
        self.assertEqual((self.source/'photo.png').read_bytes(),original)

    def test_all_scope_includes_future_projects_without_granting_creation(self):
        grant = {**self.grant, 'project_scope': 'all', 'projects': [], 'allow_create': False}
        self.assertEqual(self.call('genesis_projects', {'action': 'list'}, grant)['total'], 2)

        future = self.app.state.projects.create('Created after authorization')
        listed = self.call('genesis_projects', {'action': 'list', 'limit': 2}, grant)
        self.assertEqual((listed['total'], listed['next_offset']), (3, 2))
        details = self.call('genesis_projects', {'action': 'get', 'project_id': future.id}, grant)
        self.assertEqual(details['project_id'], future.id)
        self.call('genesis_queue', {'action': 'add', 'project_id': future.id, 'request_key': 'future-queue',
                                    'entry': {'kind': 'image', 'request': self.image_args()['request']}}, grant)
        self.assertEqual(self.call('genesis_queue', {'action': 'list', 'project_id': future.id}, grant)['total'], 1)

        with self.assertRaisesRegex(McpError, 'PERMISSION_DENIED'):
            self.call('genesis_projects', {'action': 'get', 'project_id': future.id})
        with self.assertRaisesRegex(McpError, 'PERMISSION_DENIED'):
            self.call('genesis_projects', {'action': 'create', 'name': 'No creation permission',
                                            'request_key': 'new-project'}, grant)
        with self.assertRaisesRegex(McpError, 'PERMISSION_DENIED'):
            self.call('genesis_projects', {'action': 'get', 'project_id': 'app-agent-workspace'}, grant)
        with self.assertRaisesRegex(McpError, 'NOT_FOUND'):
            self.call('genesis_projects', {'action': 'get', 'project_id': 'missing-project'}, grant)

    def test_installed_features_are_separate_from_hardware_fit_and_missing_returns_needs_setup(self):
        value=self.call('genesis_status',{})
        self.assertFalse(value['hardware_fit']['measured']);self.assertEqual(value['hardware_fit']['target_vram_gb'],8)
        self.assertNotIn('qwen-image',str(value))
        self.assertFalse(value['features']['image']['ready'])
        with self.assertRaisesRegex(McpError,'NEEDS_SETUP'):self.call('genesis_submit',self.image_args())
        self.assertEqual(self.computations,0)

    def test_owned_import_preview_and_path_escape_do_not_change_source(self):
        digest=hashlib.sha256((self.source/'photo.png').read_bytes()).hexdigest()
        args=dict(action='import',project_id=self.a.id,request_key='import-one',kind='image',root_id='chosen',relative_path='photo.png')
        imported=self.call('genesis_assets',args);self.assertEqual(imported['asset_id'],'input:0')
        self.assertEqual(self.call('genesis_assets',args)['asset_id'],'input:0')
        preview=self.call('genesis_assets',dict(action='get',project_id=self.a.id,asset_id='input:0'))
        self.assertTrue(base64.b64decode(preview['inline_image']['base64']).startswith(b'\xff\xd8'))
        self.assertEqual(hashlib.sha256((self.source/'photo.png').read_bytes()).hexdigest(),digest)
        for relative in ['../photo.png','C:\\private.png','/private.png']:
            with self.assertRaises(McpError):self.call('genesis_assets',{**args,'request_key':'invalid-'+str(len(relative)),'relative_path':relative})

    def test_actual_manager_submission_publication_retry_and_other_project_rejection(self):
        self.ready_fixture();args=self.image_args()
        with ThreadPoolExecutor(max_workers=6) as pool:answers=list(pool.map(lambda _:self.call('genesis_submit',args),range(8)))
        self.assertEqual(len({answer['job_id'] for answer in answers}),1)
        job=self.app.state.jobs.wait_terminal(answers[0]['job_id']);self.assertEqual(job.state,'completed');self.assertEqual(self.computations,1)
        self.assertEqual(self.call('genesis_submit',args)['state'],'completed')
        stored=self.app.state.jobs.ledger.get(job.id)['request'];self.assertEqual(stored['prompt'],args['request']['prompt'])
        result=self.call('genesis_results',dict(action='list',project_id=self.a.id))
        self.assertEqual(result['total'],1);self.assertTrue(Path(self.app.state.projects.get(self.a.id).results[0].path).is_file())
        with self.assertRaisesRegex(McpError,'PERMISSION_DENIED'):self.call('genesis_job',dict(action='get',project_id=self.b.id,kind='image',job_id=job.id))
        self.assertEqual(type(self.app.state.jobs).__name__,'CacheAwareJobs');self.assertIs(self.app.state.tts.jobs,self.app.state.jobs);self.assertIs(self.app.state.music.jobs,self.app.state.jobs)

    def test_busy_key_can_retry_after_existing_job_and_cancel_is_explicit(self):
        self.ready_fixture();self.release.clear()
        first=self.call('genesis_submit',self.image_args('held'))
        with self.assertRaisesRegex(McpError,'BUSY'):self.call('genesis_submit',self.image_args('retry-later'))
        self.call('genesis_job',dict(action='cancel',project_id=self.a.id,request_key='stop-held',kind='image',job_id=first['job_id']))
        self.assertEqual(self.app.state.jobs.wait_terminal(first['job_id']).state,'cancelled')
        self.release.set();second=self.call('genesis_submit',self.image_args('retry-later'))
        self.assertEqual(self.app.state.jobs.wait_terminal(second['job_id']).state,'completed')

    def test_queue_title_number_update_order_start_and_retry_use_existing_queue(self):
        self.ready_fixture()
        ids=[]
        for n in range(2):
            entry={'kind':'image','title':'cut-title-'+str(n),'request':self.image_args()['request']}
            value=self.call('genesis_queue',dict(action='add',project_id=self.a.id,request_key='add-'+str(n),entry=entry));ids.append(value['items'][-1]['id'])
        self.assertEqual([row['number'] for row in value['items']],[1,2])
        self.call('genesis_queue',dict(action='update',project_id=self.a.id,request_key='update-item',item_id=ids[0],entry={'kind':'image','title':'kept title','request':{'prompt':'modified'}}))
        self.call('genesis_queue',dict(action='reorder',project_id=self.a.id,request_key='order',ids=list(reversed(ids))))
        args=dict(action='start',project_id=self.a.id,request_key='start-once')
        first=self.call('genesis_queue',args);second=self.call('genesis_queue',args);self.assertEqual(first['queue_run_id'],second['queue_run_id'])
        deadline=time.monotonic()+10
        while self.app.state.queue.active_project and time.monotonic()<deadline:time.sleep(.01)
        final=self.call('genesis_queue',dict(action='list',project_id=self.a.id));self.assertEqual([row['title'] for row in final['items']],['cut-title-1','kept title'])
        self.assertTrue(all(row['state']=='completed' for row in final['items']));self.assertEqual(self.computations,2)

    def test_h3_waiting_copy_has_independent_references_and_deleting_b_preserves_a_result(self):
        self.ready_fixture();self.h3_contract_fixture();generated=self.call('genesis_submit',self.image_args());self.app.state.jobs.wait_terminal(generated['job_id'])
        self.call('genesis_assets',dict(action='import',project_id=self.b.id,request_key='b-reference',kind='image',root_id='chosen',relative_path='photo.png'))
        self.call('genesis_queue',dict(action='add',project_id=self.b.id,request_key='b-cut',entry={'kind':'video','title':'H3 preserved title','request':{'model_id':'minimax-h3','prompt':'static fixture prompt','duration_seconds':3,'reference_image_paths':['input:0']}}))
        answer=self.call('genesis_queue',dict(action='copy',project_id=self.b.id,target_project_id=self.a.id,position='back',request_key='copy-b-a'));self.assertEqual(answer['copied'],1)
        a=self.app.state.projects.get(self.a.id);b=self.app.state.projects.get(self.b.id)
        self.assertNotEqual(a.inputs[0],b.inputs[0]);self.assertEqual(Path(a.inputs[0]).read_bytes(),Path(b.inputs[0]).read_bytes())
        original_result=Path(a.results[0].path)
        self.assertEqual(self.client.delete('/projects/'+self.b.id).status_code,200)
        self.assertTrue(original_result.is_file());self.assertTrue(Path(a.inputs[0]).is_file())
        self.assertEqual(self.app.state.queue.get(self.a.id).items[0].title,'H3 preserved title')

    def h3_sequence(self):
        self.ready_fixture()
        self.h3_contract_fixture()
        self.call('genesis_assets',dict(action='import',project_id=self.a.id,request_key='sequence-photo',
            kind='image',root_id='chosen',relative_path='photo.png'))
        return dict(action='add_sequence',project_id=self.a.id,request_key='three-scenes',scenes=[
            {'title':'Opening','request':{'prompt':'Start with <Picture 1>.','reference_image_paths':['input:0']}},
            {'title':'Reaction','request':{'prompt':'Move toward <Picture 1>.','reference_image_paths':['input:0'],
                                          'h3_first_pass_steps':2,'h3_refine_steps':0,'seed':-79}},
            {'title':'Ending','request':{'prompt':'The character looks back.'}},
        ])

    def test_h3_sequence_uses_saved_last_frame_and_runs_once(self):
        from test_minimax_continuation import clip
        from genesis.upscale.service import ffmpeg_path
        from genesis.video.continuation import scan_video
        from genesis.video.minimax_continuation import H3ContinuationInput

        sequence=self.h3_sequence()
        registered=self.call('genesis_queue',sequence)
        identities=registered['sequence_item_ids']
        self.assertEqual(self.call('genesis_queue',sequence),registered)
        self.assertEqual([item.get('continue_from_item_id') for item in registered['items']],[None,*identities[:2]])
        self.assertEqual(self.app.state.projects.get(self.a.id).results,[])
        with self.assertRaisesRegex(McpError,'PERMISSION_DENIED'):
            self.call('genesis_queue',dict(action='start',project_id=self.a.id,request_key='no-start'),
                {**self.grant,'rights':['read','write']})
        self.call('genesis_queue',dict(action='update',project_id=self.a.id,item_id=identities[1],
            request_key='edit-linked-scene',entry={'title':'Reaction','kind':'video','request':{'prompt':'Walk beside <Picture 1>.'}}))
        calls=[]
        def generate(body,emit,cancelled):
            calls.append(body)
            index=len(calls)-1
            shape=(320,192)
            if index:
                self.assertIsInstance(body,H3ContinuationInput)
                self.assertTrue(body.queued_scene)
                self.assertEqual(len(self.app.state.projects.get(self.a.id).results),index)
                with Image.open(body.reference_image_paths[0]) as frame:
                    pixel=frame.getpixel((5,5))
                    self.assertGreater(pixel[0 if index==1 else 2],200)
                self.assertEqual(len(body.reference_image_paths),2 if index==1 else 1)
            if index==1:
                self.assertEqual(body.prompt,'Walk beside <Picture 2>.')
                self.assertEqual((body.seed,body.h3_first_pass_steps,body.h3_refine_steps),(-79,2,0))
                self.assertEqual(body.reference_image_paths[1],self.app.state.projects.get(self.a.id).inputs[0])
            workspace=Path(body.reference_image_paths[0]).parent if index else self.root
            file=clip(workspace,f'clip-{index}',['red','blue','green'][index],shape)
            return [GeneratedArtifact(path=file,media_type='video/mp4',metadata={
                'upscale_factor':body.upscale_factor,'preset':body.resolution.preset})]

        provider={'id':'minimax-h3','label':'MiniMax H3','capabilities':{'continuation':True}}
        catalog=self.app.state.video_providers.get
        def get(identity):
            return {**catalog(identity),'label':'MiniMax H3'} if identity==provider['id'] else catalog(identity)
        with patch.object(self.app.state.video_providers,'get',side_effect=get), \
                patch.object(self.app.state.video_providers,'build_service',return_value=Mock(generate=generate)):
            start=dict(action='start',project_id=self.a.id,request_key='start-three-scenes')
            first=self.call('genesis_queue',start)
            self.assertEqual(first['queue_run_id'],self.call('genesis_queue',start)['queue_run_id'])
            self.app.state.queue.thread.join(30)
        final=self.app.state.queue.get(self.a.id)
        self.assertEqual(final.state,'completed',final.error)
        self.assertEqual([row.state for row in final.items],['completed']*3)
        self.assertEqual(len(calls),3)
        results=self.app.state.projects.get(self.a.id).results
        for index in (1,2):
            result=results[index]
            self.assertEqual(result.metadata['continuation']['source_result_id'],results[index-1].id)
            self.assertEqual(scan_video(result.path,lambda:False)['frame_count'],25)
            first_pixel = subprocess.run([str(ffmpeg_path()), '-v', 'error', '-i', result.path, '-vf', 'crop=2:2:0:0',
                '-frames:v', '1', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'], capture_output=True, check=True,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout[:3]
            self.assertGreater(first_pixel[0 if index==1 else 2],200)
            remake=self.call('genesis_video_action',dict(action='remake',project_id=self.a.id,
                request_key=f'remake-scene-{index}',result_id=result.id))
            self.assertEqual(len(remake['inputs']['reference_image_paths']),3-index)

    def test_h3_sequence_rejects_bad_links_and_copies_the_whole_chain(self):
        sequence=self.h3_sequence()
        bad={**sequence,'request_key':'unmatched-picture','scenes':[sequence['scenes'][0],
            {'request':{'prompt':'Use <Picture 1> without an attachment.'}}]}
        with self.assertRaisesRegex(McpError,'INVALID_INPUT'):
            self.call('genesis_queue',bad)
        with self.assertRaisesRegex(McpError,'PERMISSION_DENIED'):
            self.call('genesis_queue',sequence,{**self.grant,'features':['image']})
        self.assertEqual(self.app.state.queue.get(self.a.id).items,[])
        ids=self.call('genesis_queue',sequence)['sequence_item_ids']
        for action,fields in [('reorder',{'ids':list(reversed(ids))}),('remove',{'item_id':ids[0]})]:
            with self.assertRaisesRegex(McpError,'INVALID_INPUT'):
                self.call('genesis_queue',dict(action=action,project_id=self.a.id,request_key=action,**fields))
        self.call('genesis_queue',dict(action='copy',project_id=self.a.id,target_project_id=self.b.id,
                                     position='back',request_key='copy-sequence'))
        copy=self.app.state.queue.get(self.b.id).items
        self.assertEqual([item.continue_from_item_id for item in copy],[None,copy[0].id,copy[1].id])
        self.assertFalse(set(ids).intersection(item.id for item in copy))


    def test_h3_audio_import_and_foreign_audio_rejected_before_admission(self):
        self.h3_contract_fixture()
        with wave.open(str(self.source/'ref.wav'),'wb') as writer:writer.setparams((1,2,16000,0,'NONE',''));writer.writeframes(b'\x00\x00'*32000)
        imported=self.call('genesis_assets',dict(action='import',project_id=self.a.id,request_key='audio-reference',kind='audio',purpose='h3_reference',root_id='chosen',relative_path='ref.wav'))
        self.assertAlmostEqual(imported['seconds'],2)
        self.ready_fixture();self.call('genesis_assets',dict(action='import',project_id=self.b.id,request_key='photo-for-b',kind='image',root_id='chosen',relative_path='photo.png'))
        with self.assertRaises(McpError):self.call('genesis_submit',dict(project_id=self.b.id,request_key='foreign-audio',kind='video',request={'model_id':'minimax-h3','prompt':'fixture','reference_image_paths':['input:0'],'h3_audio_reference_ids':[imported['id']]}))
        self.assertEqual(self.app.state.jobs.ledger.all(),[])

    def test_large_result_list_uses_metadata_only_and_is_bounded(self):
        project=self.app.state.projects.get(self.a.id)
        for n in range(1000):project.results.append(ResultRecord(id=f'{n:032x}',job_id=f'{n:032x}',path=str(self.root/'not-opened'/f'{n}.mp4'),media_type='video/mp4',size_bytes=100,sha256='0'*64,created_at=f'2026-{n:06d}',metadata={'model_id':'minimax-h3','duration_seconds':3}))
        self.app.state.projects.save(project)
        with patch('genesis.upscale.media.inspect_media',side_effect=AssertionError('No eager media probe')):
            result=self.call('genesis_results',dict(action='list',project_id=self.a.id,offset=24,limit=24))
            summary=self.call('genesis_projects',dict(action='get',project_id=self.a.id))
        self.assertEqual(result['total'],1000);self.assertEqual(len(result['items']),24);self.assertEqual(result['next_offset'],48);self.assertEqual(summary['results_total'],1000)
        self.assertLess(len(json.dumps(result)),30000)

    def test_video_audio_music_upscale_requests_share_the_original_gpu_reservation(self):
        self.ready_fixture();self.h3_contract_fixture();self.release.clear()
        self.call('genesis_assets',dict(action='import',project_id=self.a.id,request_key='mutex-photo',kind='image',root_id='chosen',relative_path='photo.png'))
        self.app.state.jobs.services['video']=self.app.state.jobs.services['image']
        self.app.state.tts.health=lambda:{'ready':True}
        self.app.state.music.health=lambda:{'ready':True}
        held=self.call('genesis_submit',dict(project_id=self.a.id,request_key='held-video',kind='video',request={'model_id':'minimax-h3','prompt':'CPU reservation only','reference_image_paths':['input:0']}))
        for kind,request in [('voice',{'text':'CPU voice fixture'}),('music',{'caption':'CPU music fixture','duration_seconds':10}),('upscale',{'source_id':'input:0','scale':2})]:
            with self.assertRaisesRegex(McpError,'BUSY'):self.call('genesis_submit',dict(project_id=self.a.id,request_key='busy-'+kind,kind=kind,request=request))
        self.call('genesis_job',dict(action='cancel',project_id=self.a.id,request_key='stop-video',kind='video',job_id=held['job_id']))
        self.assertEqual(self.app.state.jobs.wait_terminal(held['job_id']).state,'cancelled')

    def test_h3_submit_preserves_explicit_settings_and_owned_result_remake_and_queue(self):
        self.ready_fixture();self.h3_contract_fixture()
        self.call('genesis_assets',dict(action='import',project_id=self.a.id,request_key='h3-photo',kind='image',root_id='chosen',relative_path='photo.png'))
        def video(request,emit,cancelled,workspace):
            import av
            import numpy as np
            file=workspace/'fixture.mp4';workspace.mkdir(parents=True,exist_ok=True)
            with av.open(str(file),'w') as container:
                stream=container.add_stream('libx264',rate=24);stream.width=256;stream.height=256;stream.pix_fmt='yuv420p'
                for n in range(24):
                    frame=av.VideoFrame.from_ndarray(np.full((256,256,3),n*8,dtype=np.uint8),format='rgb24')
                    for packet in stream.encode(frame):container.mux(packet)
                for packet in stream.encode():container.mux(packet)
            return [GeneratedArtifact(path=file,media_type='video/mp4',metadata={'model_id':'minimax-h3','fixture_only':True,'duration_seconds':1,'width':256,'height':256})]
        self.app.state.jobs.services['video']=video
        raw={'model_id':'minimax-h3','prompt':'  exact external prompt\n그대로  ','duration_seconds':3,'reference_image_paths':['input:0'],
            'seed':-123,'h3_randomize_seed':False,'h3_first_pass_steps':5,'h3_refine_steps':1,'upscale_factor':2,'resolution':{'preset':'720p','ratio':'9:16','target_mp':.18}}
        submitted=self.call('genesis_submit',dict(project_id=self.a.id,request_key='explicit-h3',kind='video',request=raw))
        job=self.app.state.jobs.wait_terminal(submitted['job_id']);self.assertEqual(job.state,'completed')
        stored=self.app.state.jobs.ledger.get(job.id)['request']
        for key in ['prompt','duration_seconds','seed','h3_randomize_seed','h3_first_pass_steps','h3_refine_steps','upscale_factor']:self.assertEqual(stored[key],raw[key])
        result_id=job.output_ids[0]
        remade=self.call('genesis_video_action',dict(action='remake',project_id=self.a.id,request_key='remake',result_id=result_id))
        self.assertEqual(remade['inputs']['prompt'],raw['prompt']);self.assertEqual(remade['inputs']['reference_image_paths'],['input:0'])
        queued=self.call('genesis_video_action',dict(action='queue',project_id=self.a.id,request_key='queue-result',result_id=result_id))
        self.assertEqual(queued['total'],1);self.assertEqual(queued['items'][0]['request']['seed'],-123)
        thumb=self.call('genesis_results',dict(action='thumbnail',project_id=self.a.id,result_id=result_id,max_edge=256))
        self.assertTrue(base64.b64decode(thumb['inline_image']['base64']).startswith(b'\xff\xd8'))
        with self.assertRaises(McpError):self.call('genesis_video_action',dict(action='continue',project_id=self.a.id,request_key='reject-short',result_id=result_id,prompt='Continue this source',duration_seconds=3))
        continued=self.call('genesis_video_action',dict(action='continue',project_id=self.a.id,request_key='continue-owned',result_id=result_id,prompt='Continue this source',duration_seconds=5))
        self.assertEqual(self.app.state.jobs.wait_terminal(continued['job_id']).state,'completed')
        continuation=self.app.state.jobs.ledger.get(continued['job_id'])['request']
        self.assertEqual(continuation['source_result_id'],result_id)

    def test_voice_and_music_handles_use_existing_services_and_survive_receipt_reconnect(self):
        self.ready_fixture();self.release.clear()
        speech=self.app.state.tts;music=self.app.state.music
        speech.health=lambda:{'ready':True};music.health=lambda:{'ready':True}
        def write_wave(file):
            file.parent.mkdir(parents=True,exist_ok=True)
            with wave.open(str(file),'wb') as writer:writer.setparams((1,2,16000,0,'NONE',''));writer.writeframes(b'\x00\x00'*1600)
        def voice_run(identity,owner,request,reference,release_slot=True):
            task=speech.tasks[identity];state='completed'
            try:
                while not self.release.wait(.01):
                    if task['cancel'].is_set():state='cancelled';return
                write_wave(speech.root/'audio'/(identity+'.wav'))
                with speech.lock:
                    library=speech._read();library['clips'].insert(0,{'id':identity,'text':request.text,'project_id':request.project_id,'created_at':'2026-12-16','duration':.1,'voice_id':identity})
                    library['voices'].insert(0,{'id':identity,'project_id':request.project_id});speech._write(library)
                    task['job'].update(output_id=identity,voice_id=identity)
            finally:
                if release_slot:speech.jobs.release_sequence(owner)
                with speech.lock:task['job'].update(state=state,phase=state);speech.active=None;speech.threads.discard(threading.current_thread())
        speech._run=voice_run
        request=dict(project_id=self.a.id,request_key='voice-once',kind='voice',request={'text':'CPU 음성 제공자'})
        admitted=self.call('genesis_submit',request)
        self.assertTrue(str(self.app.state.jobs.sequence_id).startswith('tts-'))
        with self.assertRaisesRegex(McpError,'BUSY'):self.call('genesis_submit',dict(project_id=self.a.id,request_key='music-after-voice',kind='music',request={'caption':'CPU music','duration_seconds':10}))
        self.release.set();deadline=time.monotonic()+5
        while speech.active is not None and time.monotonic()<deadline:time.sleep(.01)
        self.assertEqual(self.call('genesis_submit',request)['state'],'completed')
        self.assertEqual(self.call('genesis_results',dict(action='list',project_id=self.a.id,kind='voice'))['total'],1)
        self.adapter.assets.resolve(self.a.id,'voice:'+admitted['provider_job_id'])
        class CpuRunner:
            def __init__(self,config,workspace):self.folder=workspace
            def run(inner,request,cancelled,emit):
                import subprocess,imageio_ffmpeg
                wav=inner.folder/'song.wav';mp3=inner.folder/'song.mp3';write_wave(wav)
                subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-nostdin','-v','error','-i',str(wav),str(mp3)],check=True,creationflags=getattr(__import__('subprocess'),'CREATE_NO_WINDOW',0))
                return {'wav':wav,'mp3':mp3,'elapsed_seconds':.1,'runtime':'CPU test provider'}
        music.runner_factory=CpuRunner
        args=dict(project_id=self.a.id,request_key='music-after-voice',kind='music',request={'caption':'CPU music','duration_seconds':10})
        song=self.call('genesis_submit',args);deadline=time.monotonic()+10
        while music.active is not None and time.monotonic()<deadline:time.sleep(.01)
        self.assertEqual(self.call('genesis_submit',args)['state'],'completed')
        self.assertEqual(self.call('genesis_results',dict(action='list',project_id=self.a.id,kind='music'))['total'],1)
        self.assertTrue(music.store.audio(self.a.id,song['provider_job_id'],'mp3').is_file())


if __name__=='__main__':unittest.main()

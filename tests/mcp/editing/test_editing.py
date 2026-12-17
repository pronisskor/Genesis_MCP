import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from fastapi.testclient import TestClient
from genesis.api.app import create_app
from genesis.automation.mcp_dispatch import McpError
from genesis.storage.projects import atomic_json
from genesis.mcp_editing.plan import EditPlan, subtitle_captions
from genesis.mcp_editing.composition import stage

ROOT=Path(__file__).resolve().parents[3]
TOOLS=json.loads(os.environ['GENESIS_HF_TEST_TOOLS'])
OUT=Path(os.environ['GENESIS_HF_TEST_OUT'])

class EditingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source=ROOT.parent/'Genesis_newPY'/'build'/'ace-step-probes'/'acceptance'/'1797057513895'
        cls.originals=[next((source/kind/'data'/'projects').glob('*/results/*.mp4')) for kind in ('h3-before','h3-after')]
        cls.original_hashes=[hashlib.sha256(p.read_bytes()).hexdigest() for p in cls.originals]
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.data=self.root/'data'
        self.app=create_app(self.data,'editing-fixture');self.client=TestClient(self.app,headers={'X-Genesis-Token':'editing-fixture'});self.client.__enter__()
        self.project=self.app.state.projects.create('편집 원본 보존 시험');self.foreign=self.app.state.projects.create('다른 프로젝트')
        self.p=self.app.state.mcp_editing
        atomic_json(self.data/'mcp'/'hyperframes-toolchain.json',TOOLS)
        from genesis.upscale.media import MediaStore
        self.refs=[MediaStore(self.app.state.projects).import_file(self.project.id,file).id for file in self.originals]
        self.grant=dict(installation_id='a'*24,grant_id='b'*32,projects=[self.project.id],rights=['read','write','generate','cancel','edit'],features=['editing'],allow_create=False)
    def tearDown(self):
        if self.app.state.jobs.busy_id():self.app.state.jobs.cancel(self.app.state.jobs.busy_id())
        self.client.__exit__(None,None,None)
        if (self.data/'logs'/'mcp-editing').is_dir():shutil.copytree(self.data/'logs'/'mcp-editing',OUT/'failure-logs',dirs_exist_ok=True)
        self.temp.cleanup()
        self.assertEqual([hashlib.sha256(p.read_bytes()).hexdigest() for p in self.originals],self.original_hashes)
    def call(self,tool,args):
        args={'project_id':self.project.id,**args}
        identity=json.dumps([self.grant['installation_id'],self.grant['grant_id'],args['project_id'],args.get('request_key')],separators=(',',':'))
        return self.app.state.mcp.execute(dict(tool=tool,arguments=args,grant=self.grant,effect_key=hashlib.sha256(identity.encode()).hexdigest() if args.get('request_key') else None))
    def create(self):return self.call('genesis_edit',{'action':'create','request_key':'create','asset_ids':self.refs,'name':'두 장면 편집'})
    def wait(self,job,timeout=240):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            value=self.call('genesis_job',{'action':'get','kind':'editing','job_id':job})
            if value['state'] in {'completed','cancelled','failed'}:return value
            time.sleep(.1)
        self.fail('Real editing job did not finish')
    def test_versions_security_subtitles_and_shared_gui_revision(self):
        value=self.create();edit=value['edit_id'];plan=value['plan'];self.assertFalse(self.p.engine.status()['asr']['ready'])
        plan.update(revision=2);plan['viewport']={'width':320,'height':180};plan['clips'][0]['in']=.25;plan['clips'][0]['out']=1.25;plan['clips'][1]['timeline_start']=1;plan['clips'][1]['out']=1
        plan['captions']=[{'id':'test-caption','start':.1,'end':1.8,'text':'한국어 자막 <script>악성</script>'}]
        answer=self.client.put(f'/mcp-editing/{self.project.id}/edits/{edit}',json={'expected_revision':1,'plan':plan});self.assertEqual(answer.status_code,200,answer.text)
        self.assertEqual(self.call('genesis_edit',{'action':'get','edit_id':edit})['plan']['revision'],2)
        stale=self.client.put(f'/mcp-editing/{self.project.id}/edits/{edit}',json={'expected_revision':1,'plan':plan});self.assertEqual(stale.status_code,409)
        self.assertEqual(self.p.store.get(self.project.id,edit,1).revision,1)
        page=self.client.get(f'/mcp-editing/{self.project.id}/edits/{edit}/preview/2/index.html?preview=1');self.assertEqual(page.status_code,200);self.assertIn('connect-src \'none\'',page.headers['content-security-policy']);self.assertIn('&lt;script&gt;',page.text);self.assertNotIn('<script>악성',page.text)
        bad=self.client.get(f'/mcp-editing/{self.project.id}/edits/{edit}/preview/2/assets%2F..%2F..%2Fcurrent.json');self.assertIn(bad.status_code,{404,422})
        for suffix,text in [('.srt','1\n00:00:00,100 --> 00:00:01,000\n안녕하세요\n'),('.vtt','WEBVTT\n\n00:00.100 --> 00:01.000\n안녕하세요'),('.json',json.dumps({'segments':[{'start':.1,'end':1,'text':'안녕하세요'}]}))]:self.assertEqual(subtitle_captions(text,suffix)[0].text,'안녕하세요')
        badplan={**plan,'revision':3,'clips':[{**plan['clips'][0],'asset_id':'file:///C:/Windows/win.ini'}]}
        with self.assertRaises(ValueError):EditPlan.model_validate(badplan)
        with self.assertRaises(McpError):self.call('genesis_edit',{'action':'get','project_id':self.foreign.id,'edit_id':edit})
    def test_distinct_color_sources_prove_scene_order_and_boundary(self):
        from PIL import Image
        refs=[]
        for name,color in [('red',(220,20,20)),('blue',(20,20,220))]:
            file=self.root/(name+'.png');Image.new('RGB',(128,128),color).save(file)
            copied=self.app.state.projects.import_input(self.project.id,file);refs.append('input:'+str(self.app.state.projects.get(self.project.id).inputs.index(copied)))
        value=self.call('genesis_edit',{'action':'create','request_key':'color-create','asset_ids':list(reversed(refs)),'name':'색상 경계 확인'})
        plan=value['plan'];plan['revision']=2;plan['viewport']={'width':128,'height':128};plan['clips'][0]['out']=1;plan['clips'][1]['out']=1;plan['clips'][1]['timeline_start']=1
        self.call('genesis_edit',{'action':'update','request_key':'color-update','edit_id':value['edit_id'],'expected_revision':1,'plan':plan})
        accepted=self.call('genesis_edit',{'action':'render','request_key':'color-render','edit_id':value['edit_id'],'revision':2})
        job=self.wait(accepted['job_id']);self.assertEqual(job['state'],'completed',self.app.state.jobs.get(job['job_id']).error)
        row=self.p.store.results(self.project.id)[0]
        import av
        with av.open(row['path']) as container:frames=list(container.decode(video=0))
        first=frames[12].to_image().getpixel((64,64));second=frames[36].to_image().getpixel((64,64))
        self.assertGreater(first[2],first[0]+150);self.assertGreater(second[0],second[2]+150)
        self.assertFalse(row['metadata']['has_audio'])
    def test_actual_cli_check_preview_render_audio_frames_cancel_and_reconnect(self):
        value=self.create();edit=value['edit_id'];plan=value['plan'];plan['revision']=2;plan['viewport']={'width':320,'height':180}
        plan['clips']=[{**plan['clips'][1],'in':.5,'out':1.5,'timeline_start':0,'volume':.5},{**plan['clips'][0],'in':.25,'out':1.25,'timeline_start':1,'volume':.7}]
        plan['captions']=[{'id':'caption-ko','start':.1,'end':1.8,'text':'안녕하세요. 편집 검증입니다.'}]
        # Real owned music input, synthesized test tone only; no music model inference.
        tone=self.root/'tone.wav';subprocess.run([TOOLS['ffmpeg'],'-v','error','-f','lavfi','-i','sine=frequency=440:duration=3','-y',str(tone)],check=True,creationflags=subprocess.CREATE_NO_WINDOW)
        response=self.client.post(f'/mcp-editing/{self.project.id}/attachments',json={'name':'tone.wav','kind':'audio','data':base64.b64encode(tone.read_bytes()).decode()});self.assertEqual(response.status_code,200,response.text)
        plan['music']=[{'asset_id':response.json()['asset_id'],'timeline_start':0,'in':.25,'out':2.25,'volume':.1}]
        self.call('genesis_edit',{'action':'update','request_key':'update','edit_id':edit,'expected_revision':1,'plan':plan})
        # CLI preview lifecycle uses only our own composition and profile.
        folder=stage(self.p.store,self.p.store.get(self.project.id,edit),self.root/'preview',edit)
        tools=self.p.engine.tools();env=self.p.engine.environment(tools)
        command=[tools['node'],tools['cli'],'preview',str(folder),'--no-open','--no-proxy','--json','--background']
        preview=subprocess.run(command,cwd=folder,env=env,capture_output=True,text=True,encoding='utf-8',timeout=90,creationflags=subprocess.CREATE_NO_WINDOW)
        (OUT/'cli-preview.log').write_text(preview.stdout+preview.stderr,encoding='utf-8');self.assertEqual(preview.returncode,0,preview.stderr+preview.stdout)
        status=subprocess.run([tools['node'],tools['cli'],'preview',str(folder),'--status','--json'],cwd=folder,env=env,capture_output=True,text=True,encoding='utf-8',timeout=30,creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(status.returncode,0);self.assertIn('127.0.0.1',status.stdout)
        subprocess.run([tools['node'],tools['cli'],'preview',str(folder),'--stop','--json'],cwd=folder,env=env,capture_output=True,timeout=30,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
        first=self.call('genesis_edit',{'action':'render','request_key':'cancel-first','edit_id':edit,'revision':2})
        duplicate=self.call('genesis_edit',{'action':'render','request_key':'cancel-first','edit_id':edit,'revision':2});self.assertEqual(first['job_id'],duplicate['job_id'])
        self.call('genesis_job',{'action':'cancel','request_key':'cancel-job','kind':'editing','job_id':first['job_id']});self.assertEqual(self.wait(first['job_id'])['state'],'cancelled')
        self.assertEqual(self.p.store.get(self.project.id,edit).revision,2)
        accepted=self.call('genesis_edit',{'action':'render','request_key':'render-second','edit_id':edit,'revision':2})
        job=self.wait(accepted['job_id']);self.assertEqual(job['state'],'completed',self.app.state.jobs.get(job['job_id']).error)
        self.assertEqual(self.app.state.jobs.__class__.__name__,'CacheAwareJobs');self.assertFalse(self.app.state.projects.get(self.project.id).results)
        results=self.call('genesis_results',{'action':'list','kind':'editing','limit':24,'offset':0});self.assertEqual(results['total'],1)
        row=self.p.store.result(self.project.id,results['items'][0]['result_id']);file=Path(row['path']);probe=json.loads(subprocess.check_output([TOOLS['ffprobe'],'-v','error','-show_streams','-show_format','-of','json',str(file)],encoding='utf-8'))
        self.assertTrue(any(s['codec_type']=='audio' for s in probe['streams']));self.assertAlmostEqual(float(probe['format']['duration']),2,delta=.15)
        video=next(s for s in probe['streams'] if s['codec_type']=='video');self.assertEqual((video['width'],video['height']),(320,180));self.assertEqual(int(video['nb_frames']),48)
        # Decode both sides of the cut to prove frames are readable after trim/order composition.
        import av
        with av.open(str(file)) as container:frames=list(container.decode(video=0));self.assertEqual(len(frames),48)
        self.assertNotEqual(hashlib.sha256(frames[10].to_ndarray().tobytes()).hexdigest(),hashlib.sha256(frames[35].to_ndarray().tobytes()).hexdigest())
        from PIL import Image,ImageOps
        import numpy as np
        def expected_frame(source,seconds):
            with av.open(str(source)) as container:
                candidates=list(container.decode(video=0));fps=float(container.streams.video[0].average_rate)
                image=candidates[round(seconds*fps)].to_image().convert('RGB')
            fit=ImageOps.contain(image,(320,180));canvas=Image.new('RGB',(320,180));canvas.paste(fit,((320-fit.width)//2,(180-fit.height)//2));return np.asarray(canvas).astype(float)
        # Upper frame avoids captions. Compare source positions on both sides of the cut.
        errors=[]
        for index,source,seconds in [(6,self.originals[1],.75),(36,self.originals[0],.75)]:
            actual=np.asarray(frames[index].to_image().convert('RGB')).astype(float)
            expected=expected_frame(source,seconds);errors.append(float(np.abs(actual[:125]-expected[:125]).mean()))
        self.assertLess(max(errors),15,'Rendered source order/trim differs from the saved edit plan')
        frames[18].to_image().save(OUT/'korean-caption-frame.png')
        with av.open(str(file)) as container:
            audio=np.concatenate([frame.to_ndarray().astype(float).reshape(-1) for frame in container.decode(audio=0)])
        self.assertGreater(float(np.sqrt(np.mean(audio*audio))),.001,'Output audio is silent')
        recreated=self.call('genesis_edit',{'action':'create','request_key':'reuse-edit-result','asset_ids':['edit-result:'+row['id']],'name':'출력 결과 재사용'})
        self.assertAlmostEqual(recreated['plan']['clips'][0]['out'],2,delta=.15)
        replay=self.call('genesis_edit',{'action':'render','request_key':'render-second','edit_id':edit,'revision':2});self.assertEqual(replay['job_id'],job['job_id']);self.assertEqual(replay['state'],'completed')
        # Fresh provider/store object re-reads persisted revision/result/job identity.
        from genesis.mcp_editing.store import EditStore
        fresh=EditStore(self.app,self.data);self.assertEqual(fresh.get(self.project.id,edit).revision,2);self.assertEqual(fresh.job(job['job_id'])['revision'],2);self.assertEqual(len(fresh.results(self.project.id)),1)
        destination=OUT/'two-existing-h3-clips-edited.mp4';shutil.copyfile(file,destination)
        (OUT/'render-evidence.json').write_text(json.dumps({'hyperframes':'0.10.46','source_sha256':self.original_hashes,'source_files':2,'unique_source_content':len(set(self.original_hashes)),'distinct_source_order_verified_by_separate_color_fixture':True,'actual_job_manager':'CacheAwareJobs','duration':probe['format']['duration'],'frames':48,'dimensions':[320,180],'audio':True,'source_frame_mean_errors':errors,'cancelled_first_job':first['job_id'],'completed_job':job['job_id'],'source_unchanged':True,'asr_ready':False},indent=2),encoding='utf-8')

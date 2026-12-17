"""Behavioral contracts: ownership, full scripts, analysis receipts, stale edits."""
import hashlib
import time
import threading
import unittest
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

import av
import numpy as np
from fastapi.testclient import TestClient
from genesis.api.app import create_app


class CutContractTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.app=create_app(self.root/'data','cut-test')
        self.client=TestClient(self.app,headers={'X-Genesis-Token':'cut-test'})
        self.pid=self.app.state.projects.create('컷').id
        self.prefix=f'/projects/{self.pid}/cut'
        self.video=self.root/'original.mp4'
        with av.open(str(self.video),'w') as container:
            stream=container.add_stream('mpeg4',rate=1)
            stream.width=32;stream.height=32;stream.pix_fmt='yuv420p'
            for index in range(12):
                frame=av.VideoFrame.from_ndarray(np.full((32,32,3),index*15,dtype=np.uint8),format='rgb24')
                frame.pts=index;frame.time_base=Fraction(1,1)
                for packet in stream.encode(frame):container.mux(packet)
            for packet in stream.encode():container.mux(packet)
        self.original_hash=hashlib.sha256(self.video.read_bytes()).hexdigest()

    def tearDown(self):
        self.app.state.queue.shutdown();self.app.state.jobs.shutdown();self.temp.cleanup()

    def imported(self):
        response=self.client.post(self.prefix+'/sources',json={'path':str(self.video)})
        self.assertEqual(response.status_code,200,response.text)
        return response.json()

    def test_cut_has_own_source_and_draft_without_generation_duration_cap(self):
        source=self.imported()
        self.assertGreater(source['duration'],8)
        self.assertEqual(source['sha256'],self.original_hash)
        self.assertEqual(source['tracks'][0]['type'],'video')
        body={'project_id':self.pid,'source_id':source['id'],'preset':'longform','operation':'analyze'}
        self.assertEqual(self.client.put(f'/projects/{self.pid}/draft/cut',json=body).status_code,200)
        self.assertEqual(self.app.state.projects.get(self.pid).requests['cut']['source_id'],source['id'])
        self.assertEqual(self.app.state.projects.get(self.pid).results,[])
        self.assertEqual(hashlib.sha256(self.video.read_bytes()).hexdigest(),self.original_hash)

    def test_other_project_source_rejected_before_reservation(self):
        source=self.imported()
        other=self.app.state.projects.create('다른 프로젝트').id
        response=self.client.post('/jobs/cut',json={'project_id':other,'source_id':source['id']})
        self.assertEqual(response.status_code,422,response.text)
        self.assertIsNone(self.app.state.jobs.active_id)
        self.assertEqual(self.client.get(f'/projects/{other}/cut/sources/{source["id"]}/file').status_code,404)

    def test_script_keeps_full_cp949_original_and_pages_after_24000_chars(self):
        content='첫 문장입니다.\n'*4000+'마지막 대본 문장'
        raw=content.encode('cp949');path=self.root/'script.txt';path.write_bytes(raw)
        response=self.client.post(self.prefix+'/scripts',json={'path':str(path)})
        self.assertEqual(response.status_code,200,response.text)
        script=response.json()
        self.assertEqual(script['sha256'],hashlib.sha256(raw).hexdigest())
        self.assertEqual(script['encoding'],'cp949')
        gathered=[];start=0
        while True:
            page=self.client.get(self.prefix+f'/scripts/{script["id"]}/text',params={'start':start,'limit':24000}).json()
            gathered.append(page['text'])
            if page['next'] is None:break
            self.assertGreater(page['next'],start);start=page['next']
        self.assertEqual(''.join(gathered),content)
        self.assertEqual(path.read_bytes(),raw)

    def prepare_analysis(self,source):
        store=self.app.state.cut_edit.store
        analysis=store.begin_analysis(self.pid,source['id'],None,{'engine':'contract-test'})
        store.write_chunk(self.pid,analysis['id'],0,{'start':0,'end':12,'words':[{'start':.5,'end':1.0,'text':'안녕','probability':1,'language':'ko','speaker':'speaker-1'}],'speech':[{'start':.4,'end':1.1}]})
        edit=store.finish_analysis(self.pid,analysis['id'],{'languages':['ko'],'speakers':['speaker-1']},[{'start':2,'end':3,'reason':'silence','evidence':'contract fixture','enabled':True,'uncertain':False}])
        return analysis,edit

    def test_analysis_job_completes_without_fake_media_and_restores_after_restart(self):
        source=self.imported()
        def analyze(request,emit,cancelled,workspace):
            from genesis.cut_edit.jobs import AnalysisCompletion
            analysis,edit=self.prepare_analysis(source)
            return AnalysisCompletion(self.pid,analysis['id'],edit['id'],edit['version'])
        self.app.state.jobs.services['cut']=analyze
        response=self.client.post('/jobs/cut',json={'project_id':self.pid,'source_id':source['id'],'operation':'analyze'})
        self.assertEqual(response.status_code,200,response.text)
        identity=response.json()['id'];deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            job=self.client.get('/jobs/'+identity).json()
            if job['state'] in {'completed','failed','cancelled'}:break
            time.sleep(.01)
        self.assertEqual(job['state'],'completed',job)
        self.assertTrue(job['analysis_id']);self.assertEqual(job['output_ids'],[])
        self.assertEqual(self.app.state.projects.get(self.pid).results,[])
        page=self.client.get(self.prefix+f'/analyses/{job["analysis_id"]}/words',params={'start':0,'end':12}).json()
        self.assertEqual(page['words'][0]['text'],'안녕')
        from genesis.storage.cut_edit import CutStore
        restored=CutStore(self.app.state.projects).get_analysis(self.pid,job['analysis_id'])
        self.assertEqual(restored['state'],'completed')
        self.assertEqual(restored['job_id'],identity)

    def test_invalid_and_stale_edit_rejected_and_user_restoration_persists(self):
        source=self.imported();analysis,edit=self.prepare_analysis(source)
        self.app.state.cut_edit.store.publish_analysis(self.pid,'contract-job',analysis['id'],edit['id'],edit['version'])
        endpoint=self.prefix+f'/edits/{edit["id"]}'
        for intervals in ([{'start':-1,'end':2}], [{'start':2,'end':99}], [{'start':2,'end':4},{'start':3,'end':5}]):
            response=self.client.put(endpoint,json={'version':edit['version'],'removals':intervals})
            self.assertEqual(response.status_code,422,response.text)
        restored=self.client.put(endpoint,json={'version':edit['version'],'removals':[{'start':2,'end':3,'enabled':False,'reason':'silence','evidence':'user restored','uncertain':False}]})
        self.assertEqual(restored.status_code,200,restored.text)
        self.assertEqual(restored.json()['version'],edit['version']+1)
        stale=self.client.post('/jobs/cut',json={'project_id':self.pid,'source_id':source['id'],'operation':'render','analysis_id':analysis['id'],'edit_id':edit['id'],'edit_version':edit['version']})
        self.assertEqual(stale.status_code,422,stale.text)
        self.assertIsNone(self.app.state.jobs.active_id)

    def test_cut_queue_preserves_analysis_receipt_and_marks_running_interrupted(self):
        source=self.imported()
        response=self.client.post(f'/projects/{self.pid}/queue/items',json={'kind':'cut','title':'분석','request':{'project_id':self.pid,'source_id':source['id'],'operation':'analyze'}})
        self.assertEqual(response.status_code,200,response.text)
        from genesis.storage.queue import QueueStore
        value=self.app.state.queue.store.get(self.pid)
        value.items[0].state='running';value.state='running';self.app.state.queue.store.save(value)
        restored=QueueStore(self.app.state.projects).get(self.pid)
        self.assertEqual(restored.items[0].state,'interrupted')
        self.assertEqual(restored.items[0].request.source_id,source['id'])

    def test_cancelled_analysis_never_publishes_and_releases_shared_slot(self):
        source=self.imported();entered=threading.Event()
        def wait_for_cancel(request,emit,cancelled,workspace):
            entered.set()
            while not cancelled():time.sleep(.005)
            from genesis.cut_edit.jobs import AnalysisCompletion
            analysis,edit=self.prepare_analysis(source)
            return AnalysisCompletion(self.pid,analysis['id'],edit['id'],edit['version'])
        self.app.state.jobs.services['cut']=wait_for_cancel
        job=self.client.post('/jobs/cut',json={'project_id':self.pid,'source_id':source['id']}).json()
        self.assertTrue(entered.wait(1))
        self.client.post('/jobs/'+job['id']+'/cancel')
        final=self.app.state.jobs.wait_terminal(job['id'])
        self.assertEqual(final.state,'cancelled');self.assertIsNone(final.analysis_id)
        self.assertEqual(self.app.state.projects.get(self.pid).results,[])
        self.assertIsNone(self.app.state.jobs.active_id)

    def test_incomplete_analysis_is_recovered_as_interrupted_without_losing_words(self):
        source=self.imported();analysis,edit=self.prepare_analysis(source)
        self.app.state.cut_edit.store.recover_interrupted()
        restored=self.app.state.cut_edit.store.get_analysis(self.pid,analysis['id'])
        self.assertEqual(restored['state'],'interrupted')
        self.assertEqual(self.app.state.cut_edit.store.words(self.pid,analysis['id'])['words'][0]['text'],'안녕')

    def test_analysis_publish_failure_cannot_look_completed_or_block_next_job(self):
        source=self.imported()
        def analyze(request,emit,cancelled,workspace):
            from genesis.cut_edit.jobs import AnalysisCompletion
            analysis,edit=self.prepare_analysis(source)
            return AnalysisCompletion(self.pid,analysis['id'],edit['id'],edit['version'])
        self.app.state.jobs.services['cut']=analyze
        def fail(*args):raise OSError('analysis disk failure')
        self.app.state.jobs.analysis_publisher=fail
        job=self.client.post('/jobs/cut',json={'project_id':self.pid,'source_id':source['id']}).json()
        final=self.app.state.jobs.wait_terminal(job['id'])
        self.assertEqual(final.state,'failed');self.assertIn('disk failure',final.error)
        self.assertIsNone(final.analysis_id);self.assertEqual(final.output_ids,[])
        self.assertIsNone(self.app.state.jobs.active_id)

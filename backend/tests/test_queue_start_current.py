import hashlib
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from genesis.api.routes_queue import router
from genesis.contracts.queue import QueueEntryInput
from genesis.jobs.manager import JobManager
from genesis.jobs.queue import QueueManager
from genesis.storage.projects import ProjectStore
from genesis.storage.queue import QueueStore
from genesis.video.providers import VideoProviders

class StartWithCurrentTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.projects=ProjectStore(self.root)
        self.pid=self.projects.create('current and waiting').id
        self.calls=[];self.captured=[];self.entered=threading.Event()
        def generate(req,emit,cancelled,workspace):
            self.calls.append(req.prompt)
            self.captured.append(req.model_dump(mode='json'))
            self.entered.set()
            if req.prompt=='FAIL':raise ValueError('fixture generation failed')
            if req.prompt=='WAIT':
                while not cancelled():time.sleep(.005)
            return ['artifact']
        self.jobs=JobManager(self.root/'temp',{'video':generate,'image':generate},lambda *a:['saved'])
        self.store=QueueStore(self.projects)
        self.queue=QueueManager(self.store,self.jobs)
        self.photo=self.root/'2.png';Image.new('RGB',(32,32),'blue').save(self.photo)
        self.photo_hash=hashlib.sha256(self.photo.read_bytes()).hexdigest()
        self.saved=self.projects.import_input(self.pid,self.photo)
        app=FastAPI();app.include_router(router)
        app.state.queue=self.queue
        app.state.video_providers=VideoProviders()
        self.client=TestClient(app,raise_server_exceptions=False)
        self.client.__enter__()

    def tearDown(self):
        self.queue.shutdown();self.jobs.shutdown()
        self.client.__exit__(None,None,None);self.tmp.cleanup()

    def entry(self,prompt,project=None,**extra):
        return {'kind':'video','title':'untouched snapshot','request':{
            'project_id':project or self.pid,'prompt':prompt,'negative_prompt':' no cuts\nkeep exact  ',
            'duration_seconds':8,'seed':902,'start_image_path':self.saved,
            'resolution':{'preset':'720p','ratio':'9:16','target_mp':.306176,'ratio_basis':'video'},
            **extra}}

    def add(self,prompt):
        self.queue.add(self.pid,QueueEntryInput.model_validate(self.entry(prompt)))

    def post(self,body=None):
        return self.client.post(f'/projects/{self.pid}/queue/start',json=body) if body is not None else self.client.post(f'/projects/{self.pid}/queue/start')

    def wait(self):
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            value=self.queue.get(self.pid)
            if value.state not in {'running','stopping'} and self.queue.active_project is None:return value
            time.sleep(.005)
        self.fail('sequence did not settle')

    def test_current_is_first_with_verbatim_settings_and_existing_order(self):
        self.add('THIRD');self.add('FOURTH')
        current=self.entry(' [SHOT] current\n\n[ACTION] exact  ')
        waiting=self.queue.get(self.pid)
        response=self.post({'current':current})
        self.assertEqual(response.status_code,200,response.text)
        value=self.wait()
        self.assertEqual(self.calls,[current['request']['prompt'],'THIRD','FOURTH'])
        self.assertEqual([i.id for i in value.items[1:]],[i.id for i in waiting.items])
        first=self.captured[0]
        for field in ('prompt','negative_prompt','duration_seconds','seed','start_image_path'):
            self.assertEqual(first[field],current['request'][field])
        self.assertEqual(first['resolution']['target_mp'],.306176)
        self.assertTrue(all(i.state=='completed' for i in value.items))
        self.assertEqual(hashlib.sha256(self.photo.read_bytes()).hexdigest(),self.photo_hash)
        restored=QueueStore(self.projects).get(self.pid)
        self.assertEqual([i.request.prompt for i in restored.items],self.calls)
        self.post();self.wait()
        self.assertEqual(len(self.calls),3,'Completed entries must not replay')

    def test_legacy_empty_body_starts_only_saved_waiting_items(self):
        self.add('THIRD');self.add('FOURTH')
        self.assertEqual(self.post().status_code,200)
        self.wait();self.assertEqual(self.calls,['THIRD','FOURTH'])

    def test_other_project_current_does_not_admit_or_change_queue(self):
        self.add('THIRD');before=self.queue.get(self.pid).model_dump()
        other=self.projects.create('other').id
        response=self.post({'current':self.entry('WRONG',project=other)})
        self.assertEqual(response.status_code,422,response.text)
        self.assertEqual(self.queue.get(self.pid).model_dump(),before)
        self.assertEqual(self.calls,[])

    def test_unknown_current_model_is_rejected_before_waiting_mutation(self):
        self.add('THIRD');before=self.queue.get(self.pid).model_dump()
        response=self.post({'current':self.entry('INVALID MODEL',model_id='not-installed')})
        self.assertEqual(response.status_code,422,response.text)
        self.assertEqual(self.queue.get(self.pid).model_dump(),before)
        self.assertEqual(self.calls,[])

    def test_invalid_photo_or_prompt_does_not_start_waiting_items(self):
        self.add('THIRD');before=self.queue.get(self.pid).model_dump()
        for current in [self.entry('BAD PHOTO',start_image_path=str(self.photo)),self.entry('  ')]:
            response=self.post({'current':current})
            self.assertEqual(response.status_code,422,response.text)
            self.assertEqual(self.queue.get(self.pid).model_dump(),before)
        self.assertEqual(self.calls,[])

    def test_busy_and_duplicate_start_never_insert_another_current(self):
        self.add('THIRD');self.jobs.reserve_sequence('other')
        response=self.post({'current':self.entry('WAIT')})
        self.assertEqual(response.status_code,409,response.text)
        self.assertEqual(len(self.queue.get(self.pid).items),1)
        self.jobs.release_sequence('other')
        self.assertEqual(self.post({'current':self.entry('WAIT')}).status_code,200)
        self.assertTrue(self.entered.wait(2))
        self.assertEqual(self.post({'current':self.entry('WAIT')}).status_code,409)
        self.queue.stop(self.pid);value=self.wait()
        self.assertEqual(self.calls,['WAIT'])
        self.assertEqual([i.request.prompt for i in value.items],['WAIT','THIRD'])
        self.assertEqual([i.state for i in value.items],['cancelled','pending'])

    def test_current_failure_keeps_future_items_and_original_request(self):
        self.add('THIRD');self.add('FOURTH')
        self.assertEqual(self.post({'current':self.entry('FAIL')}).status_code,200)
        value=self.wait()
        self.assertEqual(self.calls,['FAIL'])
        self.assertEqual([i.state for i in value.items],['failed','pending','pending'])
        self.assertEqual(value.items[0].request.negative_prompt,' no cuts\nkeep exact  ')
        self.assertIsNone(self.jobs.sequence_id)

    def test_thread_admission_failure_rolls_back_current_and_states(self):
        self.add('THIRD');before=self.queue.get(self.pid)
        broken=SimpleNamespace(start=lambda:(_ for _ in ()).throw(RuntimeError('NO_THREAD')))
        with patch('genesis.jobs.queue.threading.Thread',return_value=broken):
            response=self.post({'current':self.entry('CURRENT')})
        self.assertEqual(response.status_code,500,response.text)
        after=self.queue.get(self.pid)
        self.assertEqual([(i.id,i.request,i.state) for i in after.items],[(i.id,i.request,i.state) for i in before.items])
        self.assertEqual(after.state,before.state)
        self.assertIsNone(self.jobs.sequence_id)
        self.assertIsNone(self.queue.active_project)
        self.assertEqual(self.calls,[])

    def test_current_can_run_when_all_stored_entries_already_completed(self):
        self.add('OLD');self.post();self.wait();self.calls.clear()
        self.assertEqual(self.post({'current':self.entry('CURRENT')}).status_code,200)
        value=self.wait()
        self.assertEqual(self.calls,['CURRENT'])
        self.assertEqual([i.request.prompt for i in value.items],['CURRENT','OLD'])

    def test_admission_save_failure_restores_queue_and_releases_reservation(self):
        self.add('THIRD');before=self.queue.get(self.pid)
        save=self.store.save;attempts=[]
        def fail_after_write(value):
            save(value);attempts.append(value.state)
            if len(attempts)==1:raise OSError('OWNED_SAVE_FAILURE')
        with patch.object(self.store,'save',side_effect=fail_after_write):
            response=self.post({'current':self.entry('CURRENT')})
        self.assertEqual(response.status_code,500,response.text)
        restored=self.queue.get(self.pid)
        self.assertEqual(restored.items,before.items)
        self.assertEqual(restored.state,before.state)
        self.assertIsNone(self.jobs.sequence_id)
        self.assertIsNone(self.queue.active_project)
        self.assertEqual(self.calls,[])
        self.assertEqual(self.post({'current':self.entry('CURRENT')}).status_code,200)
        self.wait();self.assertEqual(self.calls,['CURRENT','THIRD'])


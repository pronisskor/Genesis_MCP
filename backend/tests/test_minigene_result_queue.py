import json, os, sys, time, unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE=Path(__file__).resolve().parents[2]
(HERE/'build/result-queue-tests').mkdir(parents=True,exist_ok=True)
sys.path.insert(0,os.environ.get('MINIGENE_TEST_BACKEND',str(HERE/'backend')))
from fastapi.testclient import TestClient
from PIL import Image
from genesis.api.app import create_app
from genesis.runtime.generation import legacy_context
from genesis.contracts.requests import GeneratedArtifact, VideoRequest, ImageRequest
from genesis.contracts.jobs import JobSnapshot
from genesis.contracts.queue import QueueEntryInput
from genesis.workflows.job_ledger import JobLedger

class ResultQueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory(dir=HERE/'build/result-queue-tests');self.root=Path(self.tmp.name)
        with patch.dict(os.environ,GENESIS_RELEASE_TRACK='minimax-h3-16gb'):
            self.app=create_app(self.root,'test-only',runtime=legacy_context())
        self.jobs=self.app.state.jobs;self.jobs.attach_ledger(JobLedger(self.root))
        self.projects=self.app.state.projects;self.project=self.projects.create('작업')
        self.client=TestClient(self.app,headers={'X-Genesis-Token':'test-only'})
        self.executed=[]
        def generate(request,emit,cancelled,workspace):
            self.executed.append(request.model_dump(mode='json'))
            dest=workspace/'new.mp4';dest.write_bytes(b'new CPU output')
            return [GeneratedArtifact(path=dest,media_type='video/mp4',metadata={'model_id':request.model_id})]
        self.jobs.services['video']=generate
    def tearDown(self):
        self.app.state.queue.shutdown();self.jobs.shutdown();self.client.close();self.tmp.cleanup()
    def original(self,request=None,model='minimax-h3'):
        request=request or VideoRequest(project_id=self.project.id,model_id=model,prompt='원래 프롬프트',
            seed=77,duration_seconds=16,sampler='lcm',h3_first_pass_steps=5,**({'h3_refine_steps':1} if 'h3_refine_steps' in VideoRequest.model_fields else {}),
            resolution={'preset':'720p','ratio':'9:16','target_mp':0.18})
        image=isinstance(request,ImageRequest)
        file=self.root/('original.png' if image else 'original.mp4');file.write_bytes(b'original output')
        job_id='a'*32
        result=self.app.state.results.publish(self.project.id,job_id,[GeneratedArtifact(path=file,
            media_type='image/png' if image else 'video/mp4',metadata={'model_id':request.model_id,'registered_result_title':'장면 01'})])[0]
        job=JobSnapshot(id=job_id,project_id=self.project.id,kind='image' if image else 'video',state='completed',output_ids=[result.id])
        self.jobs.ledger.admit(job,submission_key=None,digest='fixture',owner=None,request=request.model_dump(mode='json'),output_directory=None)
        return result,request
    def add(self,result,project_id=None):
        return self.client.post(f'/projects/{project_id or self.project.id}/minigene/results/{result.id}/queue')
    def test_confirmed_add_preserves_settings_without_starting_and_explicit_start_uses_real_manager(self):
        result,request=self.original()
        self.assertEqual(type(self.jobs).__name__,'CacheAwareJobs')
        self.projects.save_request(self.project.id,'video',{**request.model_dump(mode='json'),'prompt':'다른 현재 입력','seed':999})
        response=self.add(result);self.assertEqual(response.status_code,200,response.text)
        queue=response.json();self.assertEqual(queue['state'],'idle');self.assertEqual(len(queue['items']),1)
        item=queue['items'][0];self.assertEqual(item['state'],'pending');self.assertIsNone(item['job_id'])
        self.assertEqual(item['request'],request.model_dump(mode='json'));self.assertEqual(item['title'],'장면 01')
        self.assertEqual(self.executed,[]);self.assertIsNone(self.jobs.active_id)
        self.assertEqual(Path(result.path).read_bytes(),b'original output')
        self.assertEqual(self.projects.get(self.project.id).requests['video']['prompt'],'다른 현재 입력')
        started=self.client.post(f'/projects/{self.project.id}/queue/start',json={})
        self.assertEqual(started.status_code,200,started.text)
        deadline=time.monotonic()+5
        while self.app.state.queue.get(self.project.id).state in ('running','stopping') and time.monotonic()<deadline:time.sleep(.01)
        self.assertEqual(self.app.state.queue.get(self.project.id).state,'completed')
        self.assertEqual(self.executed,[request.model_dump(mode='json')])
    def test_original_queue_entry_survives_when_ledger_is_missing(self):
        result,request=self.original()
        queue=self.app.state.queue
        entry=queue.add(self.project.id,QueueEntryInput(kind='video',title='원래 항목',request=request))
        entry.items[0].state='completed';entry.items[0].output_ids=[result.id];entry.items[0].job_id=result.job_id
        queue.store.save(entry)
        with patch.object(self.jobs.ledger,'get',side_effect=KeyError(result.job_id)):
            response=self.add(result)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual([i['state'] for i in response.json()['items']],['completed','pending'])
        self.assertEqual(response.json()['items'][1]['request'],request.model_dump(mode='json'))
        self.assertEqual(response.json()['items'][1]['title'],'원래 항목')
    def test_retired_image_result_is_visible_but_cannot_be_queued_again(self):
        result,_=self.original(ImageRequest(project_id=self.project.id,prompt='보관된 이미지'))
        project=self.projects.get(self.project.id)
        project.results[0].metadata['model_id']='qwen-image-2.1'
        self.projects.save(project)
        self.assertEqual(self.add(result).status_code,404)
        self.assertTrue(Path(result.path).is_file())
        self.assertEqual(self.app.state.queue.get(self.project.id).items,[])
    def test_missing_or_foreign_record_does_not_use_current_draft(self):
        result,request=self.original()
        with patch.object(self.jobs.ledger,'get',side_effect=KeyError(result.job_id)):
            self.assertEqual(self.add(result).status_code,422)
        other=self.projects.create('다른 프로젝트')
        self.assertEqual(self.add(result,other.id).status_code,404)
        raw=self.jobs.ledger.get(result.job_id);raw['request']['project_id']=other.id
        with patch.object(self.jobs.ledger,'get',return_value=raw):self.assertEqual(self.add(result).status_code,422)
        self.assertEqual(self.app.state.queue.get(self.project.id).items,[])
    def test_deleted_reference_and_active_queue_are_rejected_without_new_items(self):
        photo=self.root/'photo.png';Image.new('RGB',(64,64)).save(photo)
        photos=self.projects.import_inputs(self.project.id,[photo])
        result,_=self.original(VideoRequest(project_id=self.project.id,model_id='minimax-h3',prompt='사진',reference_image_paths=photos))
        Path(photos[0]).unlink()
        self.assertEqual(self.add(result).status_code,422)
        self.app.state.queue.active_project=self.project.id
        try:self.assertEqual(self.add(result).status_code,409)
        finally:self.app.state.queue.active_project=None
        self.assertEqual(self.app.state.queue.get(self.project.id).items,[])
    def test_protected_models_and_unauthed_request_are_rejected(self):
        result,_=self.original(ImageRequest(project_id=self.project.id,prompt='protected',model_id='z-image-turbo'))
        self.assertEqual(self.add(result).status_code,404)
        self.client.headers.clear();self.assertEqual(self.add(result).status_code,401)

if __name__=='__main__':unittest.main(verbosity=2)

import json,os,sys,tempfile,threading,time,unittest,wave
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from genesis.api.app import create_app
from genesis.music.contracts import MusicRequest
from genesis.music.runtime import MusicCancelled
from genesis.music.service import MusicService
from genesis.jobs.manager import BusyError

class FakeRunner:
    calls=[]
    def __init__(self,config,workspace):self.workspace=workspace
    def run(self,request,cancelled,emit):
        self.workspace.mkdir(parents=True);self.calls.append(request['caption']);emit('generating',.5)
        if request['caption']=='fail':raise RuntimeError('expected failure')
        if request['caption']=='wait':
            while not cancelled():time.sleep(.01)
            raise MusicCancelled()
        if cancelled():raise MusicCancelled()
        output=self.workspace/'song.wav'
        with wave.open(str(output),'wb') as out:out.setnchannels(1);out.setsampwidth(2);out.setframerate(48000);out.writeframes(b'\0\0'*480)
        mp3=self.workspace/'song.mp3';mp3.write_bytes(b'fake CPU fixture')
        return {'wav':str(output),'mp3':str(mp3),'runtime':{'python':sys.executable},'elapsed_seconds':.01}

class MusicTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        with patch.dict(os.environ,GENESIS_RELEASE_TRACK='base'):self.app=create_app(self.root,'music-test')
        self.app.state.music.runner_factory=FakeRunner
        self.ready=patch('genesis.music.service.health',return_value={'ready':True,'missing':[],'reason':''});self.ready.start()
        self.client=TestClient(self.app,headers={'X-Genesis-Token':'music-test'});self.client.__enter__()
        self.project=self.app.state.projects.create('Music');self.other=self.app.state.projects.create('Other');FakeRunner.calls=[]
    def tearDown(self):self.client.__exit__(None,None,None);self.ready.stop();self.temp.cleanup()
    def request(self,caption='a'):return {'project_id':self.project.id,'caption':caption,'duration_seconds':10}
    def terminal(self,identity):
        end=time.monotonic()+3
        while time.monotonic()<end:
            row=self.client.get('/music/jobs/'+identity).json()
            if row['state'] not in {'running','cancelling'} and self.app.state.music.active is None:return row
            time.sleep(.01)
        self.fail('Music did not finish')
    def test_actual_create_app_gpu_gate_cancel_and_failure_release(self):
        self.assertEqual(type(self.app.state.jobs).__name__,'CacheAwareJobs')
        current=self.client.post('/music/generate',json=self.request('wait'));self.assertEqual(current.status_code,200,current.text)
        identity=current.json()['id']
        self.assertEqual(self.client.post('/music/generate',json=self.request()).status_code,409)
        with self.assertRaises(BusyError):self.app.state.jobs.reserve_sequence('h3-check')
        with self.assertRaises(BusyError):self.app.state.tts.jobs.reserve_sequence('tts-check')
        self.client.post('/music/jobs/'+identity+'/cancel');self.assertEqual(self.terminal(identity)['state'],'cancelled')
        self.assertIsNone(self.app.state.jobs.busy_id())
        failure=self.client.post('/music/generate',json=self.request('fail')).json();self.assertEqual(self.terminal(failure['id'])['state'],'failed')
        self.app.state.jobs.reserve_sequence('after');self.app.state.jobs.release_sequence('after')
    def test_result_ownership_and_request_roundtrip(self):
        start=self.client.post('/music/generate',json=self.request('한글 발라드'));self.assertEqual(start.status_code,200,start.text)
        job=self.terminal(start.json()['id']);self.assertEqual(job['state'],'completed')
        self.assertIsInstance(job['request']['seed'],int)
        rows=self.client.get(f'/projects/{self.project.id}/music/results').json();self.assertEqual(rows[0]['request'],job['request'])
        identity=rows[0]['id'];self.assertEqual(self.client.get(f'/projects/{self.project.id}/music/results/{identity}/wav').status_code,200)
        self.assertEqual(self.client.get(f'/projects/{self.other.id}/music/results/{identity}/wav').status_code,404)
        self.assertEqual(self.client.get(f'/projects/{self.project.id}/music/results/{identity}/exe').status_code,422)
        self.assertEqual(self.client.get('/music/jobs/missing').status_code,404)
    def test_queue_order_cancellation_and_restart_do_not_replay(self):
        pid=self.project.id
        for caption in ['a','b','c']:self.assertEqual(self.client.post(f'/projects/{pid}/music/queue',json=self.request(caption)).status_code,200)
        self.assertEqual(self.client.post(f'/projects/{pid}/music/queue/start').status_code,200)
        end=time.monotonic()+3
        while self.app.state.music.queue.active and time.monotonic()<end:time.sleep(.01)
        value=self.client.get(f'/projects/{pid}/music/queue').json();self.assertTrue(all(r['state']=='completed' for r in value['items']),value)
        self.assertEqual(FakeRunner.calls,['a','b','c'])
        self.assertEqual(self.client.post(f'/projects/{pid}/music/queue/start').status_code,422)
        restarted=MusicService(self.root,self.app.state.projects,self.app.state.jobs)
        self.assertTrue(all(r['state']=='completed' for r in restarted.queue.snapshot(pid)['items']));restarted.shutdown()
        with self.assertRaises(ValueError):self.app.state.music.queue.add(self.other.id,MusicRequest(**self.request()))
    def test_stored_running_job_is_interrupted_not_replayed(self):
        row={'id':'stored','project_id':self.project.id,'state':'running','phase':'generating','request':self.request()}
        self.app.state.music.store.save_job(row)
        response=self.client.get('/music/jobs/stored');self.assertEqual(response.json()['state'],'interrupted');self.assertEqual(FakeRunner.calls,[])
    def test_invalid_inputs_and_lightweight_health(self):
        before=set(sys.modules)
        self.client.get('/music/health');self.assertNotIn('torch',set(sys.modules)-before)
        for patch_value in [{'caption':' '},{'duration_seconds':float('inf')},{'bpm':0},{'seed':-1},{'keyscale':'../../x'},{'model_root':'outside'}]:
            if 'duration_seconds' in patch_value:
                with self.assertRaises(ValueError):MusicRequest(**{**self.request(),**patch_value})
            else:self.assertEqual(self.client.post('/music/generate',json={**self.request(),**patch_value}).status_code,422)

if __name__=='__main__':unittest.main()

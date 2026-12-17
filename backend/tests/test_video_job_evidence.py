"""Regression boundaries for durable facts, original failures and cleanup."""
import hashlib,json,time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from genesis.contracts.requests import VideoRequest
from genesis.video.service import VideoService
from genesis.jobs.manager import JobManager
from genesis.api.app import create_app
from ltx_py_engine.contracts.engine_adapter_types import EngineCancelled

PRIVATE='DO_NOT_LOG_PRIVATE_PROMPT_OR_CREDENTIAL'

class Engine:
    def __init__(self,errors):self.errors=errors;self.calls=[]
    def step(self,name):
        self.calls.append(name)
        if name in self.errors:raise self.errors[name]
    def bind_request(self,request):self.step('bind');return request
    def prepare(self,*args):self.step('prepare');return SimpleNamespace(execution_metadata=lambda:{})
    def run(self,prepared,emit,cancel):emit({'stage':'stage2'});self.step('run');return object()
    def collect(self,*args):self.step('collect');return [SimpleNamespace(path=Path('result.mp4'),media_type='video/mp4')]
    def cleanup(self,*args):self.step('cleanup')
    def shutdown(self):self.step('release')

class VideoJobEvidence(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory();self.root=Path(self.temp.name)
        self.workspace=self.root/'temp'/('b'*32);self.workspace.mkdir(parents=True)
        self.request=VideoRequest(project_id='p',prompt=PRIVATE,negative_prompt=PRIVATE)
    def tearDown(self):self.temp.cleanup()
    def record(self):
        path=self.root/'logs/video-failures'/('b'*32+'.json')
        self.assertTrue(path.is_file(),'original failure facts must survive outside temp')
        text=path.read_text(encoding='utf-8');self.assertNotIn(PRIVATE,text)
        return json.loads(text)
    def invoke(self,errors,*,api=False,build_error=None):
        engine=Engine(errors)
        with patch('genesis.video.service.probe_video_models',return_value=SimpleNamespace(ready=True)),patch('genesis.video.service.build_video_engine',side_effect=build_error,return_value=engine):
            if api:
                app=create_app(self.root,'test-session',model_root=self.root/'models')
                try:app.state.jobs.services['video'](self.request,lambda e:None,lambda:False,self.workspace)
                finally:app.state.queue.shutdown();app.state.jobs.shutdown()
            else:
                VideoService(model_root=self.root/'models',workspace=self.workspace).generate(self.request,lambda e:None,lambda:False)
        return engine
    def test_build_and_bind_failures_are_recorded(self):
        for phase in ('build','bind'):
            with self.subTest(phase=phase):
                error=RuntimeError(PRIVATE)
                with self.assertRaises(RuntimeError) as caught:self.invoke({} if phase=='build' else {'bind':error},build_error=error if phase=='build' else None)
                self.assertIs(caught.exception,error);self.assertEqual(self.record()['phase'],phase)
    def test_memory_query_failure_still_saves_original_error(self):
        error=RuntimeError(PRIVATE)
        with patch('genesis.video.diagnostics.memory_snapshot',side_effect=RuntimeError(PRIVATE)):
            with self.assertRaises(RuntimeError) as caught:self.invoke({'run':error})
        self.assertIs(caught.exception,error);self.assertTrue(self.record()['memory']['unavailable'])
    def test_cleanup_and_release_alone_are_recorded_and_propagated(self):
        for phase in ('cleanup','release'):
            with self.subTest(phase=phase):
                error=RuntimeError(PRIVATE)
                with self.assertRaises(RuntimeError) as caught:self.invoke({phase:error},api=True)
                self.assertIs(caught.exception,error);self.assertEqual(self.record()['phase'],phase)
    def test_primary_error_survives_both_cleanup_failures(self):
        primary=ValueError(PRIVATE)
        with self.assertRaises(ValueError) as caught:self.invoke({'run':primary,'cleanup':RuntimeError(PRIVATE),'release':OSError(PRIVATE)},api=True)
        self.assertIs(caught.exception,primary)
        row=self.record();self.assertEqual(row['phase'],'stage2')
        self.assertEqual(row['exceptions'][0]['type'],'ValueError')
        self.assertEqual([r['phase'] for r in row['secondary_errors']],['cleanup','release'])
    def test_cancellation_survives_cleanup_failure(self):
        primary=EngineCancelled(PRIVATE)
        with self.assertRaises(EngineCancelled) as caught:self.invoke({'run':primary,'cleanup':OSError(PRIVATE)},api=True)
        self.assertIs(caught.exception,primary);self.assertEqual(self.record()['exceptions'][0]['type'],'EngineCancelled')
    def test_failure_writer_cannot_replace_original_error(self):
        primary=ValueError(PRIVATE)
        with patch('pathlib.Path.write_text',side_effect=OSError(PRIVATE)):
            with self.assertRaises(ValueError) as caught:self.invoke({'run':primary})
        self.assertIs(caught.exception,primary)
    def test_job_request_time_and_result_survive_and_remain_private(self):
        image=self.root/'input.png';image.write_bytes(b'original input')
        self.request.start_image_path=str(image)
        def generate(request,emit,cancel,workspace):
            request.prompt='changed-after-start'
            return ['artifact']
        manager=JobManager(self.root/'temp',{'video':generate},lambda *a:['result-id'])
        try:
            job=manager.submit('video','p',self.request)
            terminal=manager.wait_terminal(job.id)
            path=self.root/'logs/video-jobs'/(job.id+'.json')
            self.assertTrue(path.is_file());text=path.read_text(encoding='utf-8');row=json.loads(text)
            self.assertNotIn(PRIVATE,text);self.assertNotIn(str(image),text)
            self.assertEqual(row['request']['prompt_sha256'],hashlib.sha256(PRIVATE.encode()).hexdigest())
            self.assertEqual(row['request']['start_image_sha256'],hashlib.sha256(b'original input').hexdigest())
            self.assertEqual(row['job']['state'],'completed');self.assertEqual(row['job']['output_ids'],['result-id'])
            self.assertEqual(row['job']['started_at'],terminal.started_at)
            self.assertEqual(row['job']['finished_at'],terminal.finished_at)
            self.assertTrue(row['execution']['source_sha256'])
            self.assertFalse((self.root/'temp'/job.id).exists())
        finally:manager.shutdown()
    def test_job_record_failure_does_not_change_generation_result(self):
        manager=JobManager(self.root/'temp',{'video':lambda *a:['artifact']},lambda *a:['result-id'])
        try:
            with patch('pathlib.Path.write_text',side_effect=OSError(PRIVATE)):
                job=manager.submit('video','p',self.request)
                self.assertEqual(manager.wait_terminal(job.id).state,'completed')
        finally:manager.shutdown()

    def test_failed_job_and_arbitrary_exception_code_never_copy_error_text(self):
        error=RuntimeError(PRIVATE);error.code=PRIVATE
        with self.assertRaises(RuntimeError):self.invoke({'run':error})
        self.record()
        def fail(*a):raise error
        manager=JobManager(self.root/'temp',{'video':fail},lambda *a:[])
        try:
            job=manager.submit('video','p',self.request)
            self.assertEqual(manager.wait_terminal(job.id).state,'failed')
            text=(self.root/'logs/video-jobs'/(job.id+'.json')).read_text(encoding='utf-8')
            self.assertNotIn(PRIVATE,text)
            self.assertIsNone(json.loads(text)['job']['error_code'])
        finally:manager.shutdown()

    def test_first_write_failure_keeps_original_request_fingerprint(self):
        from genesis.video import diagnostics
        save=diagnostics._save;calls=[]
        def transient(path,record):
            calls.append(path)
            if len(calls)==1:raise OSError('temporary IO failure')
            return save(path,record)
        def generate(request,*a):request.prompt='changed-after-start';return ['artifact']
        manager=JobManager(self.root/'temp',{'video':generate},lambda *a:['result-id'])
        try:
            with patch.object(diagnostics,'_save',side_effect=transient):
                job=manager.submit('video','p',self.request)
                self.assertEqual(manager.wait_terminal(job.id).state,'completed')
            row=json.loads((self.root/'logs/video-jobs'/(job.id+'.json')).read_text(encoding='utf-8'))
            self.assertEqual(row['request']['prompt_sha256'],hashlib.sha256(PRIVATE.encode()).hexdigest())
        finally:manager.shutdown()

if __name__=='__main__':unittest.main()

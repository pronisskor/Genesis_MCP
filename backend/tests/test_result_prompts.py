import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient
from genesis.api.app import create_app
from genesis.contracts.jobs import JobSnapshot
from genesis.contracts.projects import ResultRecord


class ResultPromptTests(unittest.TestCase):
    def setUp(self):
        folder=Path.cwd()/'workspace/verification/result-prompt-window/cpu-temp'
        folder.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=folder)
        self.root=Path(self.temp.name)
        self.app=create_app(self.root,'owned-test-session')
        self.client=TestClient(self.app);self.client.__enter__()
        self.headers={'X-Genesis-Token':'owned-test-session'}
        self.project=self.app.state.projects.create('Prompt ownership')
        self.result=self.add_result('a',metadata={'negativePrompt':'  effective negative\r\n'})

    def tearDown(self):
        self.client.__exit__(None,None,None);self.temp.cleanup()

    def add_result(self,letter,metadata=None,project=None):
        project=project or self.project
        result=ResultRecord(id=letter*32,job_id=(letter.upper())*32,path=str(self.app.state.projects.directory(project.id)/'results'/f'{letter}.mp4'),
            media_type='video/mp4',size_bytes=1,sha256='fixture',created_at='2026-10-25T00:00:00Z',metadata=metadata or {})
        saved=self.app.state.projects.get(project.id);saved.results.append(result);self.app.state.projects.save(saved)
        return result

    def admit(self,result,prompt,project_id=None,output_ids=None,negative='submitted negative'):
        job=JobSnapshot(id=result.job_id,kind='video',project_id=project_id or self.project.id,state='completed',output_ids=output_ids if output_ids is not None else [result.id])
        self.app.state.jobs.ledger.admit(job,submission_key=None,digest='fixture',owner=None,
            request={'project_id':job.project_id,'prompt':prompt,'negative_prompt':negative})

    def get(self,result=None,project_id=None):
        return self.client.get(f'/projects/{project_id or self.project.id}/results/{(result or self.result).id}/prompt',headers=self.headers)

    def test_exact_job_prompt_survives_changed_draft_and_other_result(self):
        original='  Exact <script> & 한글\r\nSecond line\n'
        self.admit(self.result,original)
        other=self.add_result('b');self.admit(other,'Different video')
        project=self.app.state.projects.get(self.project.id);project.requests={'video':{'prompt':'Latest unrelated draft'}};self.app.state.projects.save(project)
        response=self.get();self.assertEqual(response.status_code,200,response.text)
        body=response.json();self.assertEqual(body['prompt'],original)
        self.assertEqual(body['negative_prompt'],'  effective negative\r\n')
        self.assertEqual(body['prompt_source'],'job');self.assertEqual(body['result_id'],self.result.id)
        self.assertEqual(self.get(other).json()['prompt'],'Different video')

    def test_legacy_metadata_and_missing_record_never_use_latest_draft(self):
        legacy=self.add_result('c',{'prompt':' legacy\npositive ','negative_prompt':''})
        self.assertEqual(self.get(legacy).json()['prompt'],' legacy\npositive ')
        self.assertEqual(self.get(legacy).json()['negative_prompt'],'')
        body=self.get().json();self.assertEqual(self.get().status_code,200)
        self.assertIsNone(body['prompt']);self.assertEqual(body['prompt_source'],'missing')
        self.assertEqual(body['negative_prompt'],'  effective negative\r\n')

    def test_foreign_project_and_unrelated_job_output_cannot_leak_prompt(self):
        foreign=self.app.state.projects.create('Foreign')
        self.admit(self.result,'DO NOT LEAK',project_id=foreign.id)
        self.assertIsNone(self.get().json()['prompt'])
        self.assertEqual(self.get(project_id=foreign.id).status_code,404)
        unrelated=self.add_result('d');self.admit(unrelated,'Wrong output',output_ids=['e'*32])
        self.assertIsNone(self.get(unrelated).json()['prompt'])

    def test_continuation_is_identified_and_long_prompt_is_not_truncated(self):
        extended=self.add_result('f',{'operation':'continue','continuation':{'source_result_id':self.result.id}})
        prompt='Long line 한글\n'*6000;self.admit(extended,prompt)
        body=self.get(extended).json();self.assertEqual(body['prompt'],prompt);self.assertTrue(body['continued'])
        self.assertEqual(body['filename'],'f.mp4')

    def test_read_is_authenticated_and_does_not_rewrite_project_or_database(self):
        self.admit(self.result,'Persisted')
        paths=[self.app.state.projects.directory(self.project.id)/'project.json',self.app.state.jobs.ledger.path]
        before=[hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]
        response=self.get();self.assertEqual(response.status_code,200)
        self.assertEqual(before,[hashlib.sha256(p.read_bytes()).hexdigest() for p in paths])
        response=self.client.get(f'/projects/{self.project.id}/results/{self.result.id}/prompt')
        self.assertIn(response.status_code,[401,403])


if __name__=='__main__':unittest.main()

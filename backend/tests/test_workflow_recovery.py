"""Fresh-process recovery: a crash never silently repeats an uncertain effect."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

EVIDENCE=Path(__file__).resolve().parents[2]/'build/mcp-tests/neutral-actions/workflow-recovery'
BACKEND=Path(__file__).resolve().parents[1]
SCRIPT=r'''
import json,os,sys,time
from pathlib import Path
sys.path.insert(0,sys.argv.pop(1))
from genesis.jobs.manager import JobManager
from genesis.contracts.requests import ImageRequest
from genesis.workflows.job_ledger import JobLedger
from genesis.workflows.store import WorkflowStore
from genesis.workflows.manager import WorkflowService
root=Path(sys.argv[1]);mode=sys.argv[2]
def generate(req,emit,cancelled,folder):
    with (root/'effects.txt').open('a') as h:h.write('job\n')
    if mode=='crash-job':os._exit(0)
    return ['artifact']
jobs=JobManager(root/'temp',{'image':generate},lambda *a:['result-one'],ledger=JobLedger(root))
if mode in ('job','crash-job','recover-job'):
    job=jobs.submit('image','owned',ImageRequest(project_id='owned',prompt='one'),submission_key='stable-key')
    final=jobs.wait_terminal(job.id)
    print(json.dumps(final.model_dump(mode='json')),flush=True)
else:
    def execute(pid,op,args,*,context):
        with (root/'effects.txt').open('a') as h:h.write('operation\n')
        if mode=='crash-workflow':os._exit(0)
        if mode=='crash-after-job':
            job=jobs.submit('image',pid,ImageRequest(project_id=pid,prompt='owned step'))
            jobs.wait_terminal(job.id)
            os._exit(0)
        return {'state':'completed','outputs':{'value':1}}
    workflows=WorkflowService(WorkflowStore(root),jobs,execute)
    if mode in ('crash-workflow','crash-after-job'):
        steps=[{'id':'a','operation':'effect','arguments':{}}]
        if mode=='crash-after-job':steps.append({'id':'b','operation':'inspect','arguments':{}})
        row=workflows.submit('owned',{'steps':steps},request_id='stable-request',authorization={'source':'owned-test'})
        time.sleep(5)
    else:
        workflows.start()
        row=workflows.list('owned')[0]
        row=workflows.resume('owned',row['id'])
        if mode=='recover-after-job':
            deadline=time.monotonic()+5
            while row['state'] not in ('completed','failed','interrupted','cancelled') and time.monotonic()<deadline:
                time.sleep(.005);row=workflows.get('owned',row['id'])
        print(json.dumps(row),flush=True)
        workflows.shutdown()
jobs.shutdown()
'''

PUBLISH_SCRIPT=r'''
import json,os,sys
from pathlib import Path
sys.path.insert(0,sys.argv.pop(1))
from genesis.jobs.manager import JobManager
from genesis.contracts.requests import ImageRequest,GeneratedArtifact
from genesis.storage.projects import ProjectStore
from genesis.storage.results import ResultStore
from genesis.workflows.job_ledger import JobLedger
root=Path(sys.argv[1]);mode=sys.argv[2];projects=ProjectStore(root);results=ResultStore(projects)
if mode=='publish-crash':
    pid=projects.create('owned crash publication').id
    (root/'pid.txt').write_text(pid)
    def publish(*args,**kwargs):
        results.publish(*args,**kwargs)
        os._exit(0)
else:
    pid=(root/'pid.txt').read_text();publish=results.publish
def generate(req,emit,cancelled,workspace):
    with (root/'effects.txt').open('a') as h:h.write('job\n')
    path=workspace/'owned.png';path.write_bytes(b'owned source bytes')
    return [GeneratedArtifact(path=path,media_type='image/png')]
jobs=JobManager(root/'temp',{'image':generate},publish,results.remove_job_results,ledger=JobLedger(root))
job=jobs.submit('image',pid,ImageRequest(project_id=pid,prompt='owned'),submission_key='publish-key')
final=jobs.wait_terminal(job.id)
print(json.dumps({'job':final.model_dump(mode='json'),'results':[r.model_dump(mode='json') for r in projects.get(pid).results]}),flush=True)
jobs.shutdown()
'''


class WorkflowRecoveryTests(unittest.TestCase):
    def run_process(self,root,mode):
        env={**os.environ,'PYTHONPATH':str(BACKEND),'PYTHONDONTWRITEBYTECODE':'1'}
        script=PUBLISH_SCRIPT if mode.startswith('publish-') else SCRIPT
        result=subprocess.run([sys.executable,'-B','-c',script,str(BACKEND),str(root),mode],capture_output=True,text=True,env=env,timeout=15)
        self.assertEqual(result.returncode,0,result.stderr)
        return json.loads(result.stdout.strip()) if result.stdout.strip() else None

    def test_completed_single_job_reopens_and_same_submission_does_not_recompute(self):
        EVIDENCE.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=EVIDENCE) as tmp:
            root=Path(tmp)
            first=self.run_process(root,'job');second=self.run_process(root,'job')
            self.assertEqual(first['state'],'completed')
            self.assertEqual(second['id'],first['id'])
            self.assertEqual(second['output_ids'],['result-one'])
            self.assertEqual((root/'effects.txt').read_text().splitlines(),['job'])

    def test_killed_job_is_interrupted_in_ledger_without_changing_public_enum_or_replaying(self):
        EVIDENCE.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=EVIDENCE) as tmp:
            root=Path(tmp)
            self.run_process(root,'crash-job')
            recovered=self.run_process(root,'recover-job')
            self.assertEqual(recovered['state'],'failed')
            self.assertEqual(recovered['phase'],'interrupted')
            self.assertEqual((root/'effects.txt').read_text().splitlines(),['job'])

    def test_process_exit_after_unknown_operation_effect_is_not_repeated_on_resume(self):
        EVIDENCE.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=EVIDENCE) as tmp:
            root=Path(tmp)
            self.run_process(root,'crash-workflow')
            recovered=self.run_process(root,'recover-workflow')
            self.assertEqual(recovered['state'],'interrupted')
            self.assertEqual((root/'effects.txt').read_text().splitlines(),['operation'])

    def test_publish_commit_before_process_exit_recovers_owned_outputs_without_claiming_cleanup_success(self):
        EVIDENCE.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=EVIDENCE) as tmp:
            root=Path(tmp)
            self.run_process(root,'publish-crash')
            recovered=self.run_process(root,'publish-recover')
            self.assertEqual(recovered['job']['state'],'failed')
            self.assertEqual(recovered['job']['phase'],'interrupted')
            self.assertEqual(recovered['job']['output_ids'],[recovered['results'][0]['id']])
            self.assertEqual(Path(recovered['results'][0]['path']).read_bytes(),b'owned source bytes')
            self.assertEqual((root/'effects.txt').read_text().splitlines(),['job'])

    def test_completed_job_before_workflow_receipt_is_reconciled_and_only_successor_runs(self):
        EVIDENCE.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=EVIDENCE) as tmp:
            root=Path(tmp)
            self.run_process(root,'crash-after-job')
            recovered=self.run_process(root,'recover-after-job')
            self.assertEqual(recovered['state'],'completed',recovered)
            self.assertEqual([s['state'] for s in recovered['steps']],['completed','completed'])
            self.assertEqual((root/'effects.txt').read_text().splitlines(),['operation','job','operation'])


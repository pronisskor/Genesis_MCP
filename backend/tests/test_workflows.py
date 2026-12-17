"""Behavioral CPU checks for the durable, event-driven orchestration boundary."""
import base64
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest

from genesis.contracts.requests import GeneratedArtifact, ImageRequest
from genesis.contracts.queue import QueueEntryInput
from genesis.jobs.manager import JobManager, BusyError
from genesis.jobs.queue import QueueManager
from genesis.storage.projects import ProjectStore
from genesis.storage.queue import QueueStore
from genesis.storage.results import ResultStore

try:
    from genesis.workflows.manager import WorkflowService
    from genesis.workflows.store import WorkflowStore
    from genesis.workflows.job_ledger import JobLedger
except ModuleNotFoundError:
    WorkflowService = WorkflowStore = JobLedger = None

EVIDENCE = Path(__file__).resolve().parents[2] / 'build/mcp-tests/neutral-actions/workflows'
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a/3sAAAAASUVORK5CYII=')


def eventually(call, predicate, seconds=5):
    deadline = time.monotonic() + seconds
    value = None
    while time.monotonic() < deadline:
        value = call()
        if predicate(value):
            return value
        time.sleep(.005)
    raise AssertionError('state did not settle: ' + repr(value))


class DesktopBridge:
    def __init__(self):
        self.records, self.listeners = {}, []

    def subscribe_terminal(self, callback):
        self.listeners.append(callback)
        return lambda: self.listeners.remove(callback)

    def get(self, identity):
        return dict(self.records[identity])

    def ack(self, identity, state, result=None):
        value = self.records[identity] = {'command_id': identity, 'state': state, 'result': result or {}}
        for callback in list(self.listeners):
            callback(value)

    def cancel(self, identity):
        self.ack(identity,'cancelled')
        return self.get(identity)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(WorkflowService, 'WorkflowService must implement the approved v1 contract')
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=EVIDENCE)
        self.root = Path(self.tmp.name)
        self.projects = ProjectStore(self.root)
        self.pid = self.projects.create('workflow owned fixture').id
        self.results = ResultStore(self.projects)
        self.gate = threading.Event(); self.gate.set()
        self.entered = threading.Event()
        self.generated, self.effects = [], []
        def generate(request, emit, cancelled, workspace):
            self.entered.set()
            while not self.gate.wait(.005):
                if cancelled():
                    from ltx_py_engine.contracts.engine_adapter_types import EngineCancelled
                    raise EngineCancelled()
            self.generated.append(request.prompt)
            if request.prompt == 'fail':
                raise ValueError('owned generation failed')
            path = workspace / 'fixture.png'; path.write_bytes(PNG)
            return [GeneratedArtifact(path=path, media_type='image/png')]
        self.jobs = JobManager(self.root/'temp', {'image': generate}, self.results.publish,
            self.results.remove_job_results, ledger=JobLedger(self.root))
        self.queue = QueueManager(QueueStore(self.projects), self.jobs)
        self.bridge = DesktopBridge()
        def execute(project_id, operation, arguments, *, context):
            self.effects.append((operation, dict(arguments), context['effect_key']))
            if operation == 'generate':
                job = self.jobs.submit('image', project_id,
                    ImageRequest(project_id=project_id, prompt=arguments.get('prompt', 'image')))
                return {'state':'accepted', 'submitted_job':job.id, 'kind':'image'}
            if operation == 'queue':
                value = self.queue.start(project_id)
                return {'state':'running', 'queue_run_id':value.queue_run_id}
            if operation == 'desktop':
                identity = context['effect_key']
                self.bridge.records[identity] = {'command_id':identity, 'state':'waiting_user'}
                return {'state':'waiting_user', 'desktop_command_id':identity}
            if operation == 'fail':
                return {'state':'failed', 'ok':False, 'error':'owned operation failed'}
            return {'state':'completed', 'outputs':{'value':arguments.get('value'), 'source':arguments.get('source_result_id')}}
        self.execute = execute
        execute.describe=lambda:[{'operation_id':name,'effects':effects} for name,effects in
            [('generate',['generate']),('queue',['generate']),('inspect',['read']),('desktop',['write']),('fail',['write'])]]
        self.store = WorkflowStore(self.root)
        self.workflows = WorkflowService(self.store, self.jobs, execute, queue=self.queue, desktop_bridge=self.bridge)

    def tearDown(self):
        if hasattr(self, 'workflows'):
            self.gate.set()
            self.workflows.shutdown(); self.queue.shutdown(); self.jobs.shutdown()
            self.tmp.cleanup()

    def submit(self, steps, request_id='request'):
        return self.workflows.submit(self.pid, {'steps':steps}, request_id=request_id,
            authorization={'source':'owned-test', 'operations':[s['operation'] for s in steps]})

    def done(self, identity):
        return eventually(lambda:self.workflows.get(self.pid, identity),
            lambda row:row['state'] in {'completed','failed','cancelled','interrupted'})

    def test_lazy_start_fast_completion_result_reference_and_distinct_repeats(self):
        row = self.submit([
            {'id':'a','operation':'generate','arguments':{'prompt':'one'}},
            {'id':'b','operation':'inspect','arguments':{'source_result_id':{'from_step':'a','output':'results','index':0}}},
            {'id':'c','operation':'inspect','arguments':{'value':8}},
            {'id':'d','operation':'inspect','arguments':{'value':8}},
        ])
        final = self.done(row['id'])
        self.assertEqual(final['state'], 'completed', final)
        result = self.projects.get(self.pid).results[0]
        self.assertEqual(self.effects[1][1]['source_result_id'], result.id)
        self.assertEqual(self.generated, ['one'])
        self.assertEqual(len(self.effects), 4)
        self.assertNotEqual(self.effects[2][2], self.effects[3][2])
        self.assertTrue(Path(result.path).is_file())
        same = self.submit([{'id':s['id'],'operation':s['operation'],'arguments':s['arguments']} for s in row['steps']])
        self.assertEqual(same['id'], row['id'])
        self.assertEqual(len(self.effects), 4)

    def test_waits_for_final_cleanup_and_duplicate_events_do_not_repeat_effects(self):
        self.gate.clear()
        cleanup_entered, cleanup_release = threading.Event(), threading.Event()
        clean = self.jobs._cleanup_workspace
        def cleanup(folder):
            cleanup_entered.set(); cleanup_release.wait(3); clean(folder)
        self.jobs._cleanup_workspace = cleanup
        received=[]
        self.jobs.subscribe_terminal(lambda e:received.append((e, self.jobs.active_id, self.jobs.lock._is_owned())))
        row=self.submit([{'id':'a','operation':'generate','arguments':{}}, {'id':'b','operation':'inspect','arguments':{}}])
        try:
            self.assertTrue(self.entered.wait(2)); self.gate.set()
            self.assertTrue(cleanup_entered.wait(2))
            self.assertEqual(len(self.effects),1)
            self.assertEqual(received,[])
            cleanup_release.set(); final=self.done(row['id'])
            self.assertEqual(final['state'],'completed',final)
            self.assertEqual(received[0][1:],(None,False))
            for callback in list(self.jobs._terminal_listeners):
                callback(received[0][0]); callback(received[0][0])
            self.assertEqual(self.workflows.get(self.pid,row['id'])['state'],'completed')
            self.assertEqual(len(self.effects),2)
        finally:cleanup_release.set()

    def test_cancel_waiting_job_keeps_future_steps_and_does_not_cancel_another_owner(self):
        self.gate.clear()
        row=self.submit([{'id':'a','operation':'generate','arguments':{}},{'id':'b','operation':'inspect','arguments':{}}])
        self.assertTrue(self.entered.wait(2))
        self.workflows.cancel(self.pid,row['id'])
        eventually(lambda:self.jobs.busy_id(),lambda value:value is None)
        self.assertEqual(self.done(row['id'])['state'],'cancelled')
        self.assertEqual(len(self.effects),1)
        self.jobs.reserve_sequence('foreign')
        self.workflows.cancel(self.pid,row['id'])
        self.assertEqual(self.jobs.sequence_id,'foreign')
        self.jobs.release_sequence('foreign')

    def test_failed_generation_and_failed_operation_never_run_successors(self):
        for op,args in [('generate',{'prompt':'fail'}),('fail',{})]:
            row=self.submit([{'id':'a','operation':op,'arguments':args},{'id':'b','operation':'inspect','arguments':{}}],request_id=op)
            final=self.done(row['id'])
            self.assertEqual(final['state'],'failed',final)
            self.assertEqual(final['steps'][1]['state'],'queued')
        self.assertEqual([e[0] for e in self.effects],['generate','fail'])

    def test_desktop_ack_drives_resume_and_failed_ack_stops(self):
        row=self.submit([{'id':'a','operation':'desktop','arguments':{}},{'id':'b','operation':'inspect','arguments':{}}])
        waiting=eventually(lambda:self.workflows.get(self.pid,row['id']),lambda r:r['state']=='awaiting_desktop')
        self.assertEqual(len(self.effects),1)
        identity=waiting['steps'][0]['desktop_command_id']
        self.bridge.ack(identity,'completed',{'chosen':True})
        self.assertEqual(self.done(row['id'])['state'],'completed')
        self.assertEqual(len(self.effects),2)
        second=self.submit([{'id':'a','operation':'desktop','arguments':{}},{'id':'b','operation':'inspect','arguments':{}}],request_id='cancel-dialog')
        waiting=eventually(lambda:self.workflows.get(self.pid,second['id']),lambda r:r['state']=='awaiting_desktop')
        self.bridge.ack(waiting['steps'][0]['desktop_command_id'],'cancelled')
        self.assertEqual(self.done(second['id'])['state'],'cancelled')
        self.assertEqual(len(self.effects),3)

    def test_nested_queue_borrows_owner_and_waits_for_whole_run(self):
        for prompt in ('first','second'):
            self.queue.add(self.pid,QueueEntryInput(kind='image',request={'project_id':self.pid,'prompt':prompt}))
        row=self.submit([{'id':'a','operation':'queue','arguments':{}},{'id':'b','operation':'inspect','arguments':{}}])
        final=self.done(row['id'])
        self.assertEqual(final['state'],'completed',final)
        self.assertEqual(self.generated,['first','second'])
        run=self.queue.get_run(final['steps'][0]['queue_run_id'])
        self.assertEqual(run['state'],'completed')
        self.assertEqual(len(run['outputs']['results']),2)
        self.assertIsNone(self.jobs.sequence_id)

    def test_direct_jobs_and_foreign_queue_reservation_block_workflow_until_release_event(self):
        self.jobs.reserve_sequence('foreign')
        row=self.submit([{'id':'a','operation':'generate','arguments':{}}])
        self.assertEqual(self.effects,[])
        self.jobs.release_sequence('foreign')
        self.assertEqual(self.done(row['id'])['state'],'completed')
        self.assertEqual(self.generated,['image'])

    def test_forward_cycle_bad_index_and_conflicting_request_do_not_execute(self):
        with self.assertRaises(ValueError):
            self.submit([{'id':'a','operation':'inspect','arguments':{'value':{'from_step':'b','output':'value'}}},{'id':'b','operation':'inspect','arguments':{}}])
        with self.assertRaises(ValueError):
            self.submit([{'id':'a','operation':'inspect','arguments':{}},{'id':'b','operation':'inspect','arguments':{'value':{'from_step':'a','output':'value','index':-1}}}])
        self.assertEqual(self.effects,[])
        row=self.submit([{'id':'a','operation':'inspect','arguments':{'value':'first'}}])
        self.done(row['id'])
        with self.assertRaises(ValueError):self.submit([{'id':'a','operation':'inspect','arguments':{'value':'changed'}}])
        self.assertEqual(len(self.effects),1)

    def test_submission_context_is_host_scoped_and_duplicate_job_key_returns_original(self):
        request=ImageRequest(project_id=self.pid,prompt='once')
        self.jobs.reserve_sequence('workflow:owned')
        with self.jobs.submission_context(owner='workflow:owned',submission_key='owned-key'):
            self.assertIsNone(self.jobs.busy_id())
            first=self.jobs.submit('image',self.pid,request)
        self.jobs.wait_terminal(first.id)
        with self.jobs.submission_context(owner='workflow:owned',submission_key='owned-key'):
            same=self.jobs.submit('image',self.pid,request)
            with self.assertRaises(ValueError):self.jobs.submit('image',self.pid,request.model_copy(update={'prompt':'changed'}))
        self.assertEqual(same.id,first.id)
        self.assertEqual(self.generated,['once'])
        with self.assertRaises(BusyError):self.jobs.submit('image',self.pid,request)
        self.jobs.release_sequence('workflow:owned')

    def test_cleanup_failure_keeps_published_result_but_never_starts_successor(self):
        def fail_cleanup(folder):
            raise PermissionError('owned cleanup failure')
        self.jobs._cleanup_workspace=fail_cleanup
        row=self.submit([{'id':'a','operation':'generate','arguments':{}},{'id':'b','operation':'inspect','arguments':{}}])
        final=self.done(row['id'])
        self.assertEqual(final['state'],'failed',final)
        self.assertEqual(len(self.effects),1)
        result=self.projects.get(self.pid).results[0]
        self.assertEqual(Path(result.path).read_bytes(),PNG)
        self.assertEqual(final['steps'][0]['outputs']['results'][0]['id'],result.id)

    def test_queue_run_outputs_exclude_results_from_earlier_runs(self):
        def add(prompt):
            self.queue.add(self.pid,QueueEntryInput(kind='image',request={'project_id':self.pid,'prompt':prompt}))
        add('old'); first=self.queue.start(self.pid)
        eventually(lambda:self.queue.get_run(first.queue_run_id),lambda r:r['state']=='completed')
        add('new'); second=self.queue.start(self.pid)
        run=eventually(lambda:self.queue.get_run(second.queue_run_id),lambda r:r['state']=='completed')
        self.assertEqual(len(run['outputs']['results']),1)
        new_result=self.projects.get(self.pid).results[-1]
        self.assertEqual(run['result_ids'],[new_result.id])

    def test_workflow_context_cannot_stop_another_queue_owner(self):
        self.gate.clear()
        self.queue.add(self.pid,QueueEntryInput(kind='image',request={'project_id':self.pid,'prompt':'waiting'}))
        self.queue.start(self.pid)
        self.assertTrue(self.entered.wait(2))
        try:
            with self.jobs.submission_context(owner='workflow:another'):
                with self.assertRaises(BusyError):self.queue.stop(self.pid)
            self.assertEqual(self.queue.get(self.pid).state,'running')
        finally:
            self.queue.stop(self.pid)

    def test_non_gpu_workflow_bypasses_earlier_gpu_wait_and_can_cancel_active_job(self):
        self.gate.clear()
        direct=self.jobs.submit('image',self.pid,ImageRequest(project_id=self.pid,prompt='direct'))
        self.assertTrue(self.entered.wait(2))
        waiting=self.submit([{'id':'a','operation':'generate','arguments':{'prompt':'future'}}])
        observed=[]
        original=self.workflows.execute_operation
        def execute(pid,op,args,*,context):
            if op=='cancel-direct':
                observed.append('cancel')
                self.jobs.cancel(direct.id)
                return {'state':'completed','outputs':{}}
            return original(pid,op,args,context=context)
        execute.describe=lambda:[*original.describe(),{'operation_id':'cancel-direct','effects':['write']}]
        self.workflows.execute_operation=execute
        row=self.submit([{'id':'a','operation':'cancel-direct','arguments':{}},{'id':'b','operation':'inspect','arguments':{}}],request_id='cancel-active')
        try:
            final=self.done(row['id'])
            self.assertEqual(final['state'],'completed',final)
            self.assertEqual(observed,['cancel'])
            self.assertEqual(self.jobs.get(direct.id).state,'cancelled')
        finally:
            self.gate.set()
        self.assertEqual(self.done(waiting['id'])['state'],'completed')

    def test_cancel_desktop_wait_prevents_later_execution(self):
        row=self.submit([{'id':'a','operation':'desktop','arguments':{}},{'id':'b','operation':'inspect','arguments':{}}])
        waiting=eventually(lambda:self.workflows.get(self.pid,row['id']),lambda r:r['state']=='awaiting_desktop')
        identity=waiting['steps'][0]['desktop_command_id']
        self.workflows.cancel(self.pid,row['id'])
        self.assertEqual(self.bridge.get(identity)['state'],'cancelled')
        self.assertEqual(len(self.effects),1)

    def test_cancel_interrupts_real_turn_token_provider_wait_without_running_successor(self):
        from genesis.automation.cancellation import interruptible, current_token, owned_resource
        entered,release,provider_done=threading.Event(),threading.Event(),threading.Event()
        original=self.workflows.execute_operation
        def execute(pid,op,args,*,context):
            if op!='write-prompt':return original(pid,op,args,context=context)
            self.assertIsNotNone(current_token.get())
            def provider():
                with owned_resource():
                    entered.set()
                    try:
                        while not release.wait(.005):
                            if current_token.get().cancelled.is_set():return 'cancelled'
                    finally:provider_done.set()
                return 'done'
            interruptible(provider)
            return {'state':'completed','outputs':{}}
        execute.describe=lambda:[*original.describe(),{'operation_id':'write-prompt','effects':['write']}]
        self.workflows.execute_operation=execute
        row=self.submit([{'id':'a','operation':'write-prompt','arguments':{}},{'id':'b','operation':'inspect','arguments':{}}])
        try:
            self.assertTrue(entered.wait(2))
            self.workflows.cancel(self.pid,row['id'])
            self.assertTrue(provider_done.wait(2))
            eventually(lambda:self.workflows.get(self.pid,row['id']),lambda r:r['steps'][0]['state']=='cancelled')
            self.assertEqual(self.effects,[])
        finally:release.set()

    def test_step_target_can_reference_created_project_while_workflow_scope_stays_original(self):
        targets=[]
        original=self.workflows.execute_operation
        def execute(pid,op,args,*,context):
            targets.append(pid)
            if op=='create-project':
                project=self.projects.create('new owned project')
                return {'state':'completed','outputs':{'id':project.id}}
            return original(pid,op,args,context=context)
        execute.describe=lambda:[*original.describe(),{'operation_id':'create-project','effects':['write']}]
        self.workflows.execute_operation=execute
        row=self.submit([
            {'id':'a','operation':'create-project','arguments':{}},
            {'id':'b','project_id':{'from_step':'a','output':'id'},'operation':'generate','arguments':{'prompt':'new project image'}},
        ])
        final=self.done(row['id'])
        self.assertEqual(final['state'],'completed',final)
        new_id=final['steps'][0]['outputs']['id']
        self.assertEqual(targets,[self.pid,new_id])
        self.assertEqual(final['project_id'],self.pid)
        self.assertEqual(self.projects.get(self.pid).results,[])
        self.assertEqual(len(self.projects.get(new_id).results),1)
        self.assertEqual(final['steps'][1]['outputs']['results'][0]['project_id'],new_id)
        with self.assertRaises(KeyError):self.workflows.get(new_id,row['id'])

    def test_real_operation_service_uses_same_durable_job_key_and_recovers_actual_outputs(self):
        from fastapi import FastAPI
        from genesis.api.routes_jobs import router as job_routes
        from genesis.api.routes_workflows import router as workflow_routes
        from genesis.operations.service import OperationService
        self.workflows.shutdown()
        app=FastAPI();app.state.projects=self.projects;app.state.jobs=self.jobs;app.state.queue=self.queue
        app.include_router(job_routes);app.include_router(workflow_routes)
        operations=OperationService(app,self.root)
        self.workflows=WorkflowService(self.store,self.jobs,operations.execute,queue=self.queue,desktop_bridge=operations.desktop)
        app.state.workflows=self.workflows;operations.attach_workflows(self.workflows)
        row=self.workflows.submit(self.pid,{'steps':[{'id':'a','operation':'image.generate','arguments':{'prompt':'registry'}}]},
            request_id='real-registry',authorization={'message':'사진 한 장 생성해.','operations':['image.generate']})
        final=self.done(row['id'])
        self.assertEqual(final['state'],'completed',final)
        step=final['steps'][0]
        record=self.jobs.ledger.find(step['effect_key'])
        self.assertIsNotNone(record,'operation and workflow must share the durable admission key')
        self.assertEqual(record['job']['id'],step['job_id'])
        receipt=operations.get_receipt(self.pid,step['invocation_id'])
        self.assertEqual(receipt['result_ids'],[self.projects.get(self.pid).results[0].id])
        self.assertEqual(self.generated,['registry'])

    def test_http_submit_is_lazy_owned_and_cannot_accept_client_authorization(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from genesis.api.routes_workflows import router
        app=FastAPI();app.state.projects=self.projects;app.state.workflows=self.workflows;app.include_router(router)
        client=TestClient(app)
        path='/projects/'+self.pid+'/workflows'
        body={'request_id':'http','plan':{'steps':[{'id':'a','operation':'inspect','arguments':{'value':3}}]}}
        response=client.post(path,json=body)
        self.assertEqual(response.status_code,200,response.text)
        identity=response.json()['id']
        self.assertEqual(self.done(identity)['state'],'completed')
        self.assertEqual(client.post(path,json=body).json()['id'],identity)
        self.assertEqual(client.post(path,json={**body,'authorization':{'effects':['generate']}}).status_code,422)
        self.assertEqual(client.get('/projects/other/workflows/'+identity).status_code,404)
        self.assertEqual(len(self.effects),1)

    def test_invalid_project_target_is_rejected_without_reserving_gpu(self):
        with self.assertRaises(ValueError):
            self.submit([{'id':'a','project_id':{'arbitrary':'object'},'operation':'generate','arguments':{}}])
        self.assertEqual(self.effects,[])
        self.assertIsNone(self.jobs.sequence_id)

    def test_resume_during_provider_wait_keeps_the_live_cancel_signal(self):
        from genesis.automation.cancellation import current_token, interruptible
        entered,done,release=threading.Event(),threading.Event(),threading.Event()
        def execute(pid,op,args,*,context):
            def provider():
                entered.set()
                while not release.wait(.005):
                    if current_token.get().cancelled.is_set():
                        done.set();return None
                return None
            interruptible(provider)
            return {'state':'completed','outputs':{}}
        self.workflows.execute_operation=execute
        row=self.submit([{'id':'a','operation':'provider','arguments':{}}])
        try:
            self.assertTrue(entered.wait(2))
            self.workflows.resume(self.pid,row['id'])
            self.workflows.cancel(self.pid,row['id'])
            self.assertTrue(done.wait(1))
        finally:release.set()

    def test_lazy_ledger_attachment_restores_the_general_jobs_event_baseline(self):
        job=self.jobs.submit('image',self.pid,ImageRequest(project_id=self.pid,prompt='before restart'))
        self.jobs.wait_terminal(job.id)
        services=self.jobs.services
        self.workflows.shutdown();self.queue.shutdown();self.jobs.shutdown()
        self.jobs=JobManager(self.root/'temp',services,self.results.publish,self.results.remove_job_results)
        self.queue=QueueManager(QueueStore(self.projects),self.jobs)
        self.workflows=WorkflowService(WorkflowStore(self.root),self.jobs,self.execute,queue=self.queue,desktop_bridge=self.bridge)
        self.workflows.start()
        events=self.jobs.events()['events']
        self.assertEqual([(e['id'],e['state']) for e in events],[(job.id,'completed')])

    def test_cancel_owner_finds_the_actual_target_project_of_an_app_scope_workflow(self):
        target=self.projects.create('actual target').id
        self.gate.clear()
        row=self.submit([{'id':'a','project_id':target,'operation':'generate','arguments':{}},
            {'id':'b','project_id':target,'operation':'inspect','arguments':{}}])
        self.assertTrue(self.entered.wait(2))
        try:
            cancelled=self.workflows.cancel_owner(target)
            self.assertIsNotNone(cancelled)
            self.assertEqual(cancelled['id'],row['id'])
            self.assertEqual(cancelled['project_id'],self.pid)
            eventually(lambda:self.jobs.busy_id(),lambda value:value is None)
            job_id=self.workflows.get(self.pid,row['id'])['steps'][0]['job_id']
            self.assertEqual(self.jobs.get(job_id).state,'cancelled')
            self.assertEqual(len(self.effects),1)
        finally:self.gate.set()

    def test_real_cancel_operation_does_not_cancel_the_control_workflow_successor(self):
        from fastapi import FastAPI
        from genesis.api.routes_jobs import router as job_routes
        from genesis.operations.service import OperationService
        self.workflows.shutdown()
        app=FastAPI();app.state.projects=self.projects;app.state.jobs=self.jobs;app.state.queue=self.queue
        app.include_router(job_routes)
        operations=OperationService(app,self.root)
        self.workflows=WorkflowService(self.store,self.jobs,operations.execute,queue=self.queue,desktop_bridge=operations.desktop)
        app.state.workflows=self.workflows;operations.attach_workflows(self.workflows)
        self.gate.clear()
        direct=self.jobs.submit('image',self.pid,ImageRequest(project_id=self.pid,prompt='active'))
        self.assertTrue(self.entered.wait(2))
        row=self.workflows.submit(self.pid,{'steps':[
            {'id':'cancel','operation':'jobs.cancel','arguments':{'job_id':direct.id}},
            {'id':'settings','operation':'preferences.set','arguments':{'patch':{'theme':'dark'}}},
        ]},request_id='actual-cancel-control',authorization={'message':'현재 작업을 취소하고 테마를 바꿔.',
            'operations':['jobs.cancel','preferences.set']})
        try:
            final=eventually(lambda:self.workflows.get(self.pid,row['id']),
                lambda v:v['state'] in {'awaiting_desktop','failed','cancelled'})
            self.assertEqual(final['state'],'awaiting_desktop',final)
            self.assertEqual(final['steps'][0]['state'],'completed')
            self.assertEqual(self.jobs.get(direct.id).state,'cancelled')
        finally:self.gate.set()

    def test_nested_output_paths_connect_analysis_edit_request_and_array_results(self):
        original={'analysis':{'type':'analysis','project_id':self.pid,'id':'analysis-one'},
            'edit':{'type':'edit','project_id':self.pid,'id':'edit-one','version':3},
            'request':{'resolution':{'preset':'720p','ratio':'16:9'},'prompt':' [SHOT]\n exact original  '},
            'results':[{'type':'result','project_id':self.pid,'id':'result-one'}],
            'batches':[{'results':[{'id':'first'},{'id':'second'}]}]}
        untouched=deepcopy(original);observed=[]
        def execute(pid,op,args,*,context):
            observed.append((op,deepcopy(args)))
            if op=='analysis':return {'state':'completed','outputs':original}
            args['resolution']['preset']='changed by consumer'
            return {'state':'completed','outputs':{}}
        self.workflows.execute_operation=execute
        def ref(path,**extra):return {'from_step':'a','output':path,**extra}
        row=self.submit([
            {'id':'a','operation':'analysis','arguments':{}},
            {'id':'b','operation':'edit-and-export','arguments':{
                'analysis_id':ref('analysis.id'),'edit_id':ref('edit.id'),
                'resolution':ref('request.resolution'),'source_id':ref('results.0.id'),
                'source_result_id':ref('results',index=0),'selected':ref('batches.0.results',index=1),
                'prompt':ref('request.prompt')}}])
        final=self.done(row['id'])
        self.assertEqual(final['state'],'completed',final)
        self.assertEqual(observed[1][1],{'analysis_id':'analysis-one','edit_id':'edit-one',
            'resolution':{'preset':'720p','ratio':'16:9'},'source_id':'result-one',
            'source_result_id':'result-one','selected':{'id':'second'},'prompt':' [SHOT]\n exact original  '})
        self.assertEqual(original,untouched)
        self.assertEqual(final['steps'][0]['outputs'],untouched)

    def test_literal_top_level_dotted_key_and_legacy_index_keep_precedence(self):
        observed=[]
        def execute(pid,op,args,*,context):
            observed.append(deepcopy(args))
            if op=='produce':return {'state':'completed','outputs':{
                'analysis.id':'literal-key-value','analysis':{'id':'nested-value'},'items':['first','second']}}
            return {'state':'completed','outputs':{}}
        self.workflows.execute_operation=execute
        row=self.submit([{'id':'a','operation':'produce','arguments':{}},
            {'id':'b','operation':'consume','arguments':{
                'literal':{'from_step':'a','output':'analysis.id'},
                'indexed':{'from_step':'a','output':'items','index':1},
                'all_items':{'from_step':'a','output':'items'}}}])
        self.assertEqual(self.done(row['id'])['state'],'completed')
        self.assertEqual(observed[1],{'literal':'literal-key-value','indexed':'second','all_items':['first','second']})

    def test_invalid_nested_paths_fail_before_the_consumer_effect(self):
        calls=[]
        outputs={'analysis':{'id':'analysis-one'},'results':[{'id':'result-one'}],
                 'request':{'resolution':{'preset':'720p'}}}
        def execute(pid,op,args,*,context):
            calls.append(op)
            return {'state':'completed','outputs':outputs}
        self.workflows.execute_operation=execute
        paths=['analysis.missing','results.nope.id','results.-1.id','results.5.id',
               'request.resolution.preset.id','analysis..id','.analysis.id','results.0.__class__','results.0.id()']
        for index,path in enumerate(paths):
            with self.subTest(path=path):
                before=len(calls)
                row=self.submit([{'id':'a','operation':'produce','arguments':{}},
                    {'id':'b','operation':'must-not-run','arguments':{'analysis_id':{'from_step':'a','output':path}}}],
                    request_id='invalid-path-'+str(index))
                final=self.done(row['id'])
                self.assertEqual(final['state'],'failed',final)
                self.assertEqual(final['steps'][1]['state'],'failed')
                self.assertTrue(final['steps'][1]['error'])
                self.assertEqual(calls[before:],['produce'])

    def test_resolver_reports_unknown_unfinished_and_invalid_index_as_value_errors(self):
        from genesis.workflows.contracts import resolve_arguments,validate_plan
        steps=[{'id':'done','state':'completed','outputs':{'items':[{'id':'first'},{'id':'second'}]}},
               {'id':'unfinished','state':'running','outputs':{'id':'unpublished'}}]
        for ref in ({'from_step':'missing','output':'id'},
                    {'from_step':'unfinished','output':'id'},
                    {'from_step':'done','output':'items','index':-1},
                    {'from_step':'done','output':'items','index':True},
                    {'from_step':'done','output':'items.3.id'}):
            with self.subTest(reference=ref),self.assertRaises(ValueError):
                resolve_arguments({'id':ref},steps)
        with self.assertRaises(ValueError):
            validate_plan({'steps':[{'id':'a','operation':'consume','arguments':{
                'id':{'from_step':'b','output':'analysis.id'}}},
                {'id':'b','operation':'produce','arguments':{}}]})

    def test_restart_resume_refreshes_only_future_ui_context_after_saved_revision_nine(self):
        self.jobs.reserve_sequence('owned-restart-gate')
        seen=[]
        def execute(pid,op,args,*,context):
            if op=='desktop':seen.append(deepcopy(context['ui_context']))
            return self.execute(pid,op,args,context=context)
        execute.describe=self.execute.describe
        self.workflows.execute_operation=execute
        row=self.workflows.submit(self.pid,{'steps':[
            {'id':'read','operation':'inspect','arguments':{'value':7}},
            {'id':'media','operation':'generate','arguments':{'prompt':'after restart'}},
            {'id':'scroll','operation':'desktop','arguments':{}}]},request_id='ui-restart',
            authorization={'message':'완료 후 대화를 아래로 이동해.','operations':['inspect','generate','desktop']},
            ui_context={'revision':9,'project_id':self.pid,'tab':'video'})
        before=eventually(lambda:self.workflows.get(self.pid,row['id']),
            lambda v:v['steps'][0]['state']=='completed' and v['steps'][1]['state']=='queued')
        completed=deepcopy(before['steps'][0]);authorization=deepcopy(self.store.get(self.pid,row['id'])['_authorization'])
        services=self.jobs.services
        self.workflows.shutdown();self.queue.shutdown();self.jobs.shutdown()
        self.jobs=JobManager(self.root/'temp',services,self.results.publish,self.results.remove_job_results,ledger=JobLedger(self.root))
        self.queue=QueueManager(QueueStore(self.projects),self.jobs)
        self.workflows=WorkflowService(WorkflowStore(self.root),self.jobs,execute,queue=self.queue,desktop_bridge=self.bridge)
        fresh={'revision':11,'project_id':self.pid,'tab':'video','selection':{'reference_ids':['current']}}
        self.workflows.resume(self.pid,row['id'],ui_context=fresh)
        fresh['selection']['reference_ids'].append('later caller mutation')
        waiting=eventually(lambda:self.workflows.get(self.pid,row['id']),lambda v:v['state']=='awaiting_desktop')
        self.assertEqual(waiting['steps'][0],completed)
        self.assertEqual(self.generated,['after restart'])
        self.assertEqual(seen[0]['revision'],11)
        self.assertEqual(seen[0]['selection']['reference_ids'],['current'])
        self.assertEqual(self.store.get(self.pid,row['id'])['_authorization'],authorization)
        self.assertEqual(waiting['steps'][1]['job_id'],self.projects.get(self.pid).results[0].job_id)

    def test_resume_refresh_during_media_wait_keeps_job_and_pending_claimed_commands(self):
        self.gate.clear()
        row=self.workflows.submit(self.pid,{'steps':[{'id':'media','operation':'generate','arguments':{}},
            {'id':'ui','operation':'desktop','arguments':{}}]},request_id='active-ui-refresh',
            authorization={'source':'owned-test'},ui_context={'revision':9,'project_id':self.pid,'tab':'video'})
        waiting=eventually(lambda:self.workflows.get(self.pid,row['id']),lambda v:v['state']=='awaiting_job')
        job_id=waiting['steps'][0]['job_id']
        self.workflows.resume(self.pid,row['id'],ui_context={'revision':11,'project_id':self.pid,'tab':'video'})
        self.assertEqual(self.workflows.get(self.pid,row['id'])['steps'][0],waiting['steps'][0])
        self.assertEqual(self.store.get(self.pid,row['id'])['_ui_context']['revision'],11)
        self.gate.set()
        waiting=eventually(lambda:self.workflows.get(self.pid,row['id']),lambda v:v['state']=='awaiting_desktop')
        self.assertEqual(waiting['steps'][0]['job_id'],job_id)
        identity=waiting['steps'][1]['desktop_command_id']
        for state in ('pending','claimed'):
            self.bridge.records[identity].update(state=state,expected_ui_revision=11,consumer_id='owned-consumer')
            command=deepcopy(self.bridge.get(identity));steps=deepcopy(waiting['steps'])
            self.workflows.resume(self.pid,row['id'],ui_context={'revision':13,'project_id':self.pid,'tab':'video'})
            self.assertEqual(self.bridge.get(identity),command)
            self.assertEqual(self.workflows.get(self.pid,row['id'])['steps'],steps)
        self.assertEqual(len([e for e in self.effects if e[0]=='desktop']),1)

    def test_resume_ui_refresh_preserves_completed_and_unknown_effect_records(self):
        from genesis.workflows.contracts import validate_plan
        for state in ('completed','interrupted'):
            plan=validate_plan({'steps':[{'id':'a','operation':'inspect','arguments':{'value':1}}]})
            row,_=self.store.create(self.pid,plan,request_id='preserve-'+state,
                authorization={'source':'owned-test'},ui_context={'revision':9,'project_id':self.pid,'tab':'video'})
            row['state']=state;row['steps'][0].update(state=state,job_id='original-job',
                effect_key='original-effect',invocation_id='original-invocation',reconciliation_required=state=='interrupted')
            self.store.save(row)
            before=self.store.get(self.pid,row['id'])
            result=self.workflows.resume(self.pid,row['id'],ui_context={'revision':11,'project_id':self.pid,'tab':'video'})
            after=self.store.get(self.pid,row['id'])
            self.assertEqual(result['state'],state)
            self.assertEqual(after['steps'],before['steps'])
            self.assertEqual(after['_authorization'],before['_authorization'])
            if state=='completed':self.assertEqual(after,before)
            else:self.assertEqual(after['_ui_context']['revision'],11)
        self.assertEqual(self.effects,[])

    def test_resume_http_accepts_optional_ui_context_and_host_context_has_precedence(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from genesis.api.routes_workflows import router
        row=self.workflows.submit(self.pid,{'steps':[{'id':'a','operation':'desktop','arguments':{}}]},
            request_id='resume-http',authorization={'source':'owned-test'},
            ui_context={'revision':9,'project_id':self.pid,'tab':'video'})
        eventually(lambda:self.workflows.get(self.pid,row['id']),lambda v:v['state']=='awaiting_desktop')
        host={}
        app=FastAPI();app.state.projects=self.projects;app.state.workflows=self.workflows;app.include_router(router)
        @app.middleware('http')
        async def host_context(request,call_next):
            if 'value' in host:request.state.operation_ui_context=host['value']
            return await call_next(request)
        client=TestClient(app);path='/projects/'+self.pid+'/workflows/'+row['id']+'/resume'
        self.assertEqual(client.post(path).status_code,200)
        self.assertEqual(client.post(path,json={}).status_code,200)
        self.assertEqual(self.store.get(self.pid,row['id'])['_ui_context']['revision'],9)
        fresh={'revision':11,'project_id':self.pid,'tab':'video'}
        response=client.post(path,json={'ui_context':fresh})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(self.store.get(self.pid,row['id'])['_ui_context']['revision'],11)
        host['value']={'revision':12,'project_id':self.pid,'tab':'video'}
        self.assertEqual(client.post(path,json={'ui_context':fresh}).status_code,200)
        self.assertEqual(self.store.get(self.pid,row['id'])['_ui_context']['revision'],12)
        self.assertEqual(client.post(path,json={'ui_context':{**fresh,'revision':-1}}).status_code,422)
        self.assertEqual(client.post(path,json={'authorization':{'operations':['*']}}).status_code,422)
        host['value']={}
        self.assertEqual(client.post(path,json={'ui_context':fresh}).status_code,422)
        self.assertEqual(self.store.get(self.pid,row['id'])['_ui_context']['revision'],12)


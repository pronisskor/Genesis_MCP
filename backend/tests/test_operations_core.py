import importlib.util
import tempfile
import unittest
from pathlib import Path



from types import SimpleNamespace
from pydantic import BaseModel, ConfigDict

class FixtureSettings(BaseModel):
    model_config=ConfigDict(extra='forbid')
    mode:str='agent'
    provider:str='codex'
    model:str

class FixtureConnection(BaseModel):
    provider:str
    model:str

def install_operation_fixture(app):
    """A test-only settings endpoint exercises generic deferred effects, not an LLM."""
    fixture=SimpleNamespace(lock=app.state.automation.transaction_lock,
        configure=lambda body:FixtureConnection(provider=body.provider,model=body.model))
    app.state.operation_fixture=fixture
    @app.put('/prompt/connection',openapi_extra={'defer_during_transaction':True})
    def fixture_configure(body:FixtureSettings):
        return fixture.configure(body)
    return fixture


class OperationsCoreTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec('genesis.operations'),
                             'The shared operation package is not implemented')
        from genesis.operations.service import OperationService
        from genesis.operations.projects import AgentProjectStore
        from genesis.api.app import create_app
        from unittest.mock import patch
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        with patch('genesis.api.app.ProjectStore', AgentProjectStore):
            self.app = create_app(self.root, 'owned-operation-test')
        self.operations = getattr(self.app.state,'operations',None) or OperationService(self.app, self.root)
        self.app.state.operations = self.operations
        self.app.state.automation.actions.operations = self.operations
        self.fixture=install_operation_fixture(self.app)
        from genesis.workflows.job_ledger import JobLedger
        if self.app.state.jobs.ledger is None:
            self.app.state.jobs.ledger=JobLedger(self.root)
        self.pid = self.app.state.projects.create('실제 프로젝트').id

    def tearDown(self):
        if hasattr(self, 'app'):
            self.app.state.workflows.shutdown()
            self.app.state.queue.shutdown()
            self.app.state.jobs.shutdown()
        if hasattr(self, 'temp'):
            self.temp.cleanup()

    def context(self, key='one', **updates):
        value = {'request_id': 'human-request', 'effect_key': key,
                 'authorization': {'message': '요청한 앱 작업을 실행해',
                                   'operations': ['*'],
                                   'effects': ['write', 'delete', 'generate', 'settings', 'storage', 'ui', 'import']}}
        value.update(updates)
        return value

    def test_registry_discovers_actual_routes_and_late_routes(self):
        @self.app.get('/owned-new-feature')
        def new_feature(count: int = 2):
            return {'count': count}
        specs = self.operations.describe()
        matching = [s for s in specs if s.get('api', {}).get('path') == '/owned-new-feature']
        self.assertEqual(len(matching), 1)
        spec = matching[0]
        self.assertTrue(spec['connected'])
        result = self.operations.execute(self.pid, spec['operation_id'], {'count': 3}, context=self.context())
        self.assertEqual(result['result'], {'count': 3})
        self.assertIn('input_schema', spec)

    def context_probe_operation(self):
        from fastapi import Request
        from pydantic import BaseModel,ConfigDict
        from copy import deepcopy
        class ResumeProbe(BaseModel):
            model_config=ConfigDict(extra='forbid')
            ui_context: dict | None = None
            note: str = ''
        reached=[]
        @self.app.post('/projects/{project_id}/owned-host-context')
        def probe(request:Request,project_id:str,body:ResumeProbe|None=None):
            actual=getattr(request.state,'operation_ui_context',None)
            reached.append(deepcopy(actual))
            if actual is not None:actual['revision']=-1
            return {'project_id':project_id,'received':reached[-1],'note':body.note if body else ''}
        spec=next(s for s in self.operations.describe() if s.get('api',{}).get('path')=='/projects/{project_id}/owned-host-context')
        return spec,reached

    def test_route_discovery_hides_host_ui_context_from_model_input_schema(self):
        import json
        spec,_=self.context_probe_operation()
        self.assertNotIn('"ui_context"',json.dumps(spec['input_schema']))

    def test_model_cannot_supply_ui_context_inside_operation_arguments(self):
        spec,reached=self.context_probe_operation()
        with self.assertRaises(ValueError):
            self.operations.execute(self.pid,spec['operation_id'],{'body':{'ui_context':{'revision':999,'project_id':'other','tab':'home'}}},
                context=self.context('forged-ui',ui_context={'revision':11,'project_id':self.pid,'tab':'video'}))
        self.assertEqual(reached,[])

    def test_actual_host_ui_context_reaches_request_state_without_mutating_origin(self):
        spec,reached=self.context_probe_operation()
        host={'revision':11,'project_id':self.pid,'tab':'video','selection':{}}
        receipt=self.operations.execute(self.pid,spec['operation_id'],{'body':{'note':'keep-body'}},
            context=self.context('actual-host-ui',ui_context=host))
        self.assertEqual(receipt['result']['received'],host)
        self.assertEqual(receipt['result']['note'],'keep-body')
        self.assertEqual(host['revision'],11)
        legacy=self.operations.execute(self.pid,spec['operation_id'],{},context=self.context('without-host-ui'))
        self.assertEqual(legacy['result']['received'],None)

    def test_generic_resume_uses_actual_host_context_and_keeps_empty_call_compatible(self):
        from copy import deepcopy
        workflows=self.app.state.workflows
        original_authority={'message':'설정 창을 열어','operations':['ui.panel']}
        row=workflows.submit(self.pid,{'steps':[{'id':'panel','operation':'ui.panel','arguments':{'panel':'settings','open':True}}]},
            request_id='generic-resume-context',authorization=original_authority,
            ui_context={'revision':9,'project_id':self.pid,'tab':'video'})
        try:
            pending=self.wait_workflow(workflows,row['id'],{'awaiting_desktop'})
            command_id=pending['steps'][0]['desktop_command_id']
            operation=next(s['operation_id'] for s in self.operations.describe()
                if s.get('api',{}).get('path')=='/projects/{project_id}/workflows/{workflow_id}/resume')
            no_ui=self.operations.execute(self.pid,operation,{'workflow_id':row['id']},context=self.context('resume-no-ui'))
            self.assertEqual(no_ui['state'],'completed')
            self.assertEqual(workflows.store.get(self.pid,row['id'])['_ui_context']['revision'],9)
            with self.assertRaises(ValueError):
                self.operations.execute(self.pid,operation,{'workflow_id':row['id'],'body':{'ui_context':{'revision':999}}},context=self.context('resume-forged-ui'))
            actual={'revision':11,'project_id':self.pid,'tab':'video','selection':{}}
            self.operations.execute(self.pid,operation,{'workflow_id':row['id']},context=self.context('resume-actual-ui',ui_context=actual))
            stored=workflows.store.get(self.pid,row['id'])
            self.assertEqual(stored['_ui_context']['revision'],11)
            self.assertEqual(stored['_authorization'],original_authority)
            self.assertEqual(self.operations.desktop.get(command_id)['expected_ui_revision'],9)
            self.assertEqual(actual,{'revision':11,'project_id':self.pid,'tab':'video','selection':{}})
        finally:workflows.cancel(self.pid,row['id'])

    def test_generic_video_generation_inherits_existing_draft_settings(self):
        from PIL import Image
        from types import SimpleNamespace
        from genesis.contracts.requests import VideoRequest
        source=self.root/'start.png';Image.new('RGB',(64,64),'blue').save(source)
        saved=self.app.state.projects.import_input(self.pid,source)
        draft=VideoRequest(project_id=self.pid,prompt='old',negative_prompt='keep negative',duration_seconds=7,
            fps=30,seed=777,sampler='heun',resolution={'preset':'720p','ratio':'3:4','target_mp':1.23})
        self.app.state.projects.save_request(self.pid,'video',draft.model_dump(mode='json'))
        seen=[]
        def video(request,emit,cancelled,workspace):
            seen.append(request);path=workspace/'fixture.png';Image.new('RGB',(32,32),'red').save(path)
            return [SimpleNamespace(path=path,media_type='image/png',metadata={})]
        self.app.state.jobs.services['video']=video
        receipt=self.operations.execute(self.pid,'video.generate',{'prompt':'Exact new prompt','duration_seconds':8,'start_image_path':'input:0'},context=self.context('inherit-video'))
        self.assertEqual(self.app.state.jobs.wait_terminal(receipt['submitted_job']).state,'completed')
        actual=seen[0]
        self.assertEqual(actual.resolution,draft.resolution)
        self.assertEqual((actual.fps,actual.seed,actual.sampler,actual.upscale_factor),(30,777,'heun',2))
        self.assertEqual(actual.duration_seconds,8);self.assertEqual(actual.start_image_path,saved)
        self.assertEqual(actual.negative_prompt,'keep negative')

    def test_actual_import_reference_and_path_feed_generic_generation_with_current_defaults(self):
        from PIL import Image
        from types import SimpleNamespace
        from genesis.contracts.requests import VideoRequest
        source=self.root/'actual-import.png';Image.new('RGB',(32,32),'blue').save(source)
        imported_context=self.context('actual-import');imported_context['authorization']['message']=str(source)+' 사진을 가져와줘'
        imported=self.operations.execute(self.pid,'inputs.import',{'path':str(source)},context=imported_context)
        self.assertEqual(imported['outputs']['reference'],'input:0')
        self.assertEqual(imported['outputs']['path'],self.app.state.projects.get(self.pid).inputs[0])
        draft=VideoRequest(project_id=self.pid,prompt='old',seed=991,fps=30,sampler='heun',
            resolution={'preset':'720p','ratio':'3:4','target_mp':1.24})
        self.app.state.projects.save_request(self.pid,'video',draft.model_dump(mode='json'))
        captured=[]
        def video(request,emit,cancelled,workspace):
            captured.append(request);path=workspace/'fixture.png';Image.new('RGB',(32,32),'red').save(path)
            return [SimpleNamespace(path=path,media_type='image/png',metadata={})]
        self.app.state.jobs.services['video']=video
        for key in ['reference','path']:
            receipt=self.operations.execute(self.pid,'video.generate',{'prompt':'Exact imported source','duration_seconds':8,
                'start_image_path':imported['outputs'][key]},context=self.context('import-to-video-'+key))
            self.assertEqual(self.app.state.jobs.wait_terminal(receipt['submitted_job']).state,'completed')
            self.assertEqual(captured[-1].start_image_path,imported['outputs']['path'])
            self.assertEqual(captured[-1].resolution,draft.resolution)
            self.assertEqual((captured[-1].seed,captured[-1].fps,captured[-1].sampler),(991,30,'heun'))

    def test_real_native_media_import_outputs_remain_usable_for_preview_and_upscale(self):
        from PIL import Image
        from genesis.upscale.media import MediaStore
        from types import SimpleNamespace
        import av,numpy as np
        image_path=self.root/'native-image.png';Image.new('RGB',(32,32),'green').save(image_path)
        video_path=self.root/'native-video.mp4'
        with av.open(str(video_path),'w') as container:
            stream=container.add_stream('mpeg4',rate=24);stream.width=32;stream.height=32;stream.pix_fmt='yuv420p'
            pixels=np.zeros((32,32,3),dtype=np.uint8)
            for _ in range(24):
                for packet in stream.encode(av.VideoFrame.from_ndarray(pixels,format='rgb24')):container.mux(packet)
            for packet in stream.encode():container.mux(packet)
        source_ids={}
        for kind,operation,path in [('upscale','files.import_upscale',image_path),('cut_source','files.import_cut_source',video_path)]:
            context=self.context('native-import-'+kind);context['authorization']['message']=str(path)+' 가져와줘'
            waiting=self.operations.execute(self.pid,operation,{'project_id':self.pid,'path':str(path)},context=context)
            command=self.operations.desktop.claim('native-window')[0]
            value=(MediaStore(self.app.state.projects).import_file(self.pid,path).model_dump() if kind=='upscale'
                   else self.app.state.cut_edit.store.import_source(self.pid,path=str(path)))
            payload={**value,'outputs':{'source_id':value['id'],'sources':[{'type':kind,'id':value['id'],'project_id':self.pid}]}}
            self.operations.desktop.ack(command['command_id'],consumer_id='native-window',state='completed',result=payload)
            imported=self.operations.get_receipt(self.pid,waiting['invocation_id'])
            self.assertEqual(imported['outputs']['source_id'],value['id'])
            self.assertEqual(imported['outputs']['sources'],payload['outputs']['sources'])
            self.assertEqual(imported['outputs']['id'],value['id']);self.assertEqual(imported['outputs']['width'],32)
            self.assertNotIn('results',imported['outputs'])
            source_ids[kind]=imported['outputs']['source_id']
            self.operations.execute(self.pid,'ui.preview_asset',{'kind':kind,'asset_id':imported['outputs']['source_id']},context=self.context('preview-'+kind))
            preview=self.operations.desktop.claim('native-window')[0]
            self.assertEqual(preview['arguments']['asset_id'],value['id'])
            self.operations.desktop.ack(preview['command_id'],consumer_id='native-window',state='completed',result={'previewed':value['id']})
        captured=[]
        def upscale(request,emit,cancelled,workspace):
            captured.append(request);path=workspace/'scaled.png';Image.new('RGB',(64,64),'green').save(path)
            return [SimpleNamespace(path=path,media_type='image/png',metadata={})]
        self.app.state.jobs.services['upscale']=upscale
        operation=next(s['operation_id'] for s in self.operations.describe() if s.get('api',{}).get('path')=='/jobs/upscale')
        submitted=self.operations.execute(self.pid,operation,{'source_id':source_ids['upscale'],'operation':'image','scale':2,'quality':'low'},context=self.context('upscale-import-output'))
        self.assertEqual(self.app.state.jobs.wait_terminal(submitted['submitted_job']).state,'completed')
        self.assertEqual(captured[0].source_id,source_ids['upscale'])

    def test_imported_media_controls_and_preview_close_have_frozen_schema_extensions(self):
        from genesis.operations.catalog import DESKTOP
        self.assertEqual(DESKTOP['ui.panel'].model_validate({'panel':'preview','open':False}).panel,'preview')
        for kind in ['upscale','cut_source']:
            self.assertEqual(DESKTOP['ui.preview_asset'].model_validate({'kind':kind,'asset_id':'owned'}).kind,kind)
            self.assertEqual(DESKTOP['ui.media_control'].model_validate({'kind':kind,'asset_id':'owned','action':'play'}).asset_id,'owned')
        self.assertEqual(DESKTOP['ui.media_control'].model_validate({'result_id':'owned','action':'pause'}).result_id,'owned')
        with self.assertRaises(ValueError):DESKTOP['ui.media_control'].model_validate({'action':'play'})
        with self.assertRaises(ValueError):DESKTOP['ui.media_control'].model_validate({'kind':'cut_source','result_id':'wrong-role','action':'play'})

    def test_string_path_body_is_not_a_path_parameter_envelope(self):
        from PIL import Image
        source=self.root/'owned.png';Image.new('RGB',(32,32),'green').save(source)
        context=self.context('import-path');context['authorization']['message']=str(source)+' 사진을 가져와줘'
        receipt=self.operations.execute(self.pid,'inputs.import',{'path':str(source)},context=context)
        self.assertEqual(receipt['state'],'completed')
        self.assertIn(receipt['result']['path'],self.app.state.projects.get(self.pid).inputs)

    def test_real_service_schema_and_step_idempotency_preserve_intended_repeat(self):
        first = self.operations.execute(self.pid, 'projects.create', {'name': '새 프로젝트'}, context=self.context())
        replay = self.operations.execute(self.pid, 'projects.create', {'name': '새 프로젝트'}, context=self.context())
        second = self.operations.execute(self.pid, 'projects.create', {'name': '새 프로젝트'}, context=self.context('two'))
        self.assertEqual(first['result']['id'], replay['result']['id'])
        self.assertNotEqual(first['result']['id'], second['result']['id'])
        with self.assertRaises(ValueError):
            self.operations.execute(self.pid, 'projects.create', {'name': '다른 내용'}, context=self.context())
        with self.assertRaises(ValueError):
            self.operations.execute(self.pid, 'projects.create', {'name': ''}, context=self.context('invalid'))
        self.assertEqual(len(self.app.state.projects.list()), 3)

    def test_ungranted_mutation_and_transport_recursion_are_rejected(self):
        with self.assertRaises(ValueError):
            self.operations.execute(self.pid, 'projects.create', {'name': '권한 없음'},
                                    context={'request_id': 'r', 'effect_key': 'no', 'authorization': {'message': '기능을 설명해'}})
        specs = self.operations.describe()
        recursive = next(s for s in specs if s.get('api', {}).get('path') == '/projects/{project_id}/workflows' and s['api']['method'] == 'POST')
        with self.assertRaises(ValueError):
            self.operations.execute(self.pid, recursive['operation_id'], {'message': '호출'}, context=self.context())

    def test_home_workspace_is_lazy_hidden_and_protected(self):
        from genesis.operations.projects import APP_AGENT_PROJECT_ID
        self.assertFalse((self.root / 'agent-workspace').exists())
        record = self.app.state.projects.get(APP_AGENT_PROJECT_ID)
        self.assertEqual(record.id, APP_AGENT_PROJECT_ID)
        self.assertEqual(self.app.state.projects.directory(record.id), self.root / 'agent-workspace')
        self.assertEqual([p.id for p in self.app.state.projects.list()], [self.pid])
        with self.assertRaises(ValueError):
            self.app.state.projects.delete(APP_AGENT_PROJECT_ID)
        with self.assertRaises(ValueError):
            self.app.state.projects.rename(APP_AGENT_PROJECT_ID, '숨은 공간')

    def test_desktop_claim_ack_revision_and_replay_are_persistent(self):
        from genesis.operations.desktop import DesktopCommandQueue
        queue = self.operations.desktop
        command = queue.enqueue(self.pid, 'ui.tab', {'tab': 'video'}, invocation_id='ui-one', expected_ui_revision=4)
        self.assertEqual(queue.enqueue(self.pid, 'ui.tab', {'tab': 'video'}, invocation_id='ui-one', expected_ui_revision=4)['command_id'], command['command_id'])
        seen = []
        unsubscribe = queue.subscribe_terminal(seen.append)
        self.assertEqual(queue.claim('window-one')[0]['command_id'], command['command_id'])
        with self.assertRaises(ValueError):
            queue.ack(command['command_id'], consumer_id='other', state='completed', result={}, ui_revision=4)
        with self.assertRaises(ValueError):
            queue.ack(command['command_id'], consumer_id='window-one', state='completed', result={}, ui_revision=3)
        receipt = queue.ack(command['command_id'], consumer_id='window-one', state='completed', result={'tab': 'video'}, ui_revision=4)
        queue.ack(command['command_id'], consumer_id='window-one', state='completed', result={'tab': 'video'}, ui_revision=4)
        self.assertEqual(len(seen), 1)
        self.assertEqual(DesktopCommandQueue(self.root).get(command['command_id'])['state'], 'completed')
        self.assertEqual(receipt['result'], {'tab': 'video'})
        unsubscribe()

    def test_lost_claim_response_is_redelivered_to_same_consumer_until_one_completion(self):
        queue=self.operations.desktop
        original=queue.enqueue(self.pid,'ui.tab',{'tab':'video'},invocation_id='lost-claim')
        queue.claim('same-window')  # Response is lost before the client sees IDs.
        self.assertEqual(queue.claim('other-window'),[])
        retry=queue.claim('same-window')
        self.assertEqual([c['command_id'] for c in retry],[original['command_id']])
        effects=[];terminal=[];queue.subscribe_terminal(terminal.append)
        for command in retry:
            effects.append(command['arguments']['tab'])
            queue.ack(command['command_id'],consumer_id='same-window',state='completed',result={'tab':'video'})
        self.assertEqual(effects,['video']);self.assertEqual(len(terminal),1)
        self.assertEqual(queue.claim('same-window'),[])
        self.assertEqual(queue.claim('other-window'),[])

    def test_waiting_native_command_redelivers_only_to_owner_and_never_exposes_host_commands(self):
        queue=self.operations.desktop
        command=queue.enqueue(self.pid,'output.choose_folder',{},invocation_id='lost-dialog')
        queue.claim('dialog-window')
        queue.ack(command['command_id'],consumer_id='dialog-window',state='waiting_user',result={'dialog_open':True})
        host=queue.enqueue_host(self.pid,'agent.configure',{},invocation_id='host-only')
        queue.begin_host(host['command_id'])
        self.assertEqual(queue.claim('other-window'),[])
        self.assertEqual(queue.claim('genesis-backend'),[])
        retry=queue.claim('dialog-window')
        self.assertEqual([c['command_id'] for c in retry],[command['command_id']])
        self.assertEqual(retry[0]['state'],'waiting_user')
        self.assertEqual(retry[0]['result'],{'dialog_open':True})

    def test_redelivered_and_pending_commands_share_the_twenty_command_bound(self):
        queue=self.operations.desktop
        for index in range(22):queue.enqueue(self.pid,'ui.tab',{'tab':'video'},invocation_id=f'batch-{index}')
        first=queue.claim('batch-owner');retry=queue.claim('batch-owner')
        self.assertEqual(len(first),20);self.assertEqual(len(retry),20)
        self.assertEqual([c['command_id'] for c in first],[c['command_id'] for c in retry])
        other=queue.claim('another-owner')
        self.assertEqual(len(other),2)
        self.assertFalse({c['command_id'] for c in first}&{c['command_id'] for c in other})

    def test_restart_interrupts_an_unacknowledged_native_dialog(self):
        from genesis.operations.desktop import DesktopCommandQueue
        command=self.operations.desktop.enqueue(self.pid,'output.choose_folder',{},invocation_id='native-dialog')
        self.operations.desktop.claim('old-window')
        self.operations.desktop.ack(command['command_id'],consumer_id='old-window',state='waiting_user',result={'dialog_open':True})
        restored=DesktopCommandQueue(self.root)
        self.assertEqual(restored.get(command['command_id'])['state'],'interrupted')
        self.assertEqual(restored.claim('new-window'),[])

    def test_bound_operation_receipt_survives_service_restart(self):
        from genesis.operations.service import OperationService
        result = self.operations.execute(self.pid, 'projects.create', {'name': '보존'}, context=self.context())
        restored = OperationService(self.app, self.root)
        self.assertEqual(restored.get_receipt(self.pid, result['invocation_id'])['result']['id'], result['result']['id'])

    def test_ui_registry_uses_frozen_identifiers_and_validates_arguments(self):
        ids = {s['operation_id'] for s in self.operations.describe()}
        self.assertTrue({'ui.home', 'projects.open', 'ui.media_control', 'files.import_image_folder', 'preferences.set', 'clipboard.copy_prompt'} <= ids)
        with self.assertRaises(ValueError):
            self.operations.execute(self.pid, 'ui.tab', {'tab': 'invented'}, context=self.context())
        waiting = self.operations.execute(self.pid, 'ui.tab', {'tab': 'video'}, context=self.context('ui'))
        self.assertEqual(waiting['state'], 'waiting_user')
        self.assertIn('desktop_command_id', waiting)

    def test_pending_desktop_cancel_never_delivers_but_claimed_cancel_keeps_actual_result_unknown(self):
        queue = self.operations.desktop
        pending = queue.enqueue(self.pid, 'ui.tab', {'tab':'video'}, invocation_id='cancel-pending')
        events = []; queue.subscribe_terminal(events.append)
        self.assertEqual(queue.cancel(pending['command_id'])['state'], 'cancelled')
        self.assertEqual(queue.claim('window'), [])
        self.assertEqual(len(events), 1)
        running = queue.enqueue(self.pid, 'ui.tab', {'tab':'image'}, invocation_id='cancel-running')
        queue.claim('window')
        receipt = queue.cancel(running['command_id'])
        self.assertNotEqual(receipt['state'], 'cancelled')
        self.assertTrue(receipt['cancel_requested'])
        self.assertEqual(queue.ack(running['command_id'], consumer_id='window', state='completed', result={'tab':'image'})['state'], 'completed')

    def test_slow_handler_does_not_lock_receipts_or_repeat_same_effect(self):
        from threading import Event, Thread
        entered, release, returned = Event(), Event(), Event()
        calls = []
        @self.app.get('/owned-slow-feature')
        def slow_feature():
            calls.append(1); entered.set(); release.wait(3)
            return {'done':True}
        identity = next(s['operation_id'] for s in self.operations.describe() if s.get('api',{}).get('path')=='/owned-slow-feature')
        thread = Thread(target=lambda:self.operations.execute(self.pid,identity,{},context=self.context('slow')))
        thread.start(); self.assertTrue(entered.wait(2))
        replay = []
        other = Thread(target=lambda:(replay.append(self.operations.execute(self.pid,identity,{},context=self.context('slow'))),returned.set()))
        other.start()
        try:
            self.assertTrue(returned.wait(1),'Receipt reads must not wait for a slow service')
            self.assertEqual(replay[0]['state'],'executing')
            self.assertEqual(calls,[1])
        finally:
            release.set(); thread.join(3); other.join(3)

    def test_self_delete_is_deferred_and_never_recreates_conversation(self):
        self.fixture.lock.acquire()
        try:
            receipt = self.operations.execute(self.pid,'projects.delete',{},context=self.context('delete'))
            self.assertTrue(receipt['deferred'])
            self.assertTrue(self.app.state.projects.directory(self.pid).exists())
        finally:
            self.fixture.lock.release()
        self.operations.flush_deferred()
        self.assertFalse(self.app.state.projects.directory(self.pid).exists())
        self.assertEqual(self.operations.get_receipt(self.pid,receipt['invocation_id'])['state'],'completed')

    def test_deferred_backend_effect_exposes_a_real_terminal_wait_key(self):
        self.fixture.lock.acquire()
        try:
            receipt=self.operations.execute(self.pid,'projects.delete',{},context=self.context('deferred-step',workflow_id='owned-workflow',step_id='delete'))
            self.assertEqual(receipt['state'],'waiting_user')
            command_id=receipt['desktop_command_id']
            self.assertEqual(self.operations.desktop.claim('ui-window'),[])
        finally:
            self.fixture.lock.release()
        observed=[];self.operations.desktop.subscribe_terminal(observed.append)
        self.operations.flush_deferred()
        self.assertEqual(self.operations.desktop.get(command_id)['state'],'completed')
        self.assertEqual(len(observed),1)

    def wait_workflow(self,manager,workflow_id,states,timeout=4):
        import time
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            snapshot=manager.get(self.pid,workflow_id)
            if snapshot['state'] in states:return snapshot
            time.sleep(.01)
        self.fail('Workflow did not reach '+str(states)+': '+str(snapshot))

    def deferred_plan(self):
        return {'steps':[{'id':'configure','operation':'agent.configure','arguments':{'mode':'agent','provider':'codex','model':'owned-model'},'depends_on':[]},
                         {'id':'after','operation':'projects.rename','arguments':{'name':'after-deferred'},'depends_on':['configure']}]}

    def test_actual_workflow_deferred_backend_event_runs_next_step_after_turn_release(self):
        ConnectionPublic=FixtureConnection
        calls=[]
        def configure(body):
            self.assertFalse(self.fixture.lock.locked())
            calls.append(body.model);return ConnectionPublic(provider=body.provider,model=body.model)
        self.fixture.configure=configure
        workflows=self.app.state.workflows
        self.fixture.lock.acquire()
        try:
            snapshot=workflows.submit(self.pid,self.deferred_plan(),request_id='deferred-workflow',
                authorization={'message':'연결을 바꾼 뒤 프로젝트 이름을 바꿔줘','operations':['agent.configure','projects.rename']})
            waiting=self.wait_workflow(workflows,snapshot['id'],{'awaiting_desktop'})
            self.assertEqual(calls,[])
            self.assertEqual(self.operations.desktop.claim('frontend'),[])
        finally:self.fixture.lock.release()
        self.operations.flush_deferred()
        completed=self.wait_workflow(workflows,snapshot['id'],{'completed','failed','interrupted'})
        self.assertEqual(completed['state'],'completed',completed)
        self.assertEqual(calls,['owned-model'])
        self.assertEqual(self.app.state.projects.get(self.pid).name,'after-deferred')

    def test_actual_workflow_cancel_before_deferred_flush_prevents_backend_and_next_step(self):
        calls=[];self.fixture.configure=lambda body:calls.append(body.model)
        workflows=self.app.state.workflows
        self.fixture.lock.acquire()
        try:
            snapshot=workflows.submit(self.pid,self.deferred_plan(),request_id='cancel-deferred-workflow',
                authorization={'message':'연결을 바꾸고 이름을 바꿔줘','operations':['agent.configure','projects.rename']})
            self.wait_workflow(workflows,snapshot['id'],{'awaiting_desktop'})
            workflows.cancel(self.pid,snapshot['id'])
        finally:self.fixture.lock.release()
        self.operations.flush_deferred()
        self.assertEqual(workflows.get(self.pid,snapshot['id'])['state'],'cancelled')
        self.assertEqual(calls,[])
        self.assertEqual(self.app.state.projects.get(self.pid).name,'실제 프로젝트')

    def test_process_loss_during_deferred_workflow_does_not_replay_backend_effect(self):
        import json,subprocess,sys
        script='''import sys,os,json,time
from pathlib import Path
sys.path.insert(0,BACKEND)
from genesis.api.app import create_app
app=create_app(Path(ROOT),'owned-restart-test')
sys.path.insert(0,str(Path(BACKEND)/'tests'))
from test_operations_core import install_operation_fixture
install_operation_fixture(app)
app.state.operation_fixture.lock.acquire()
snapshot=app.state.workflows.submit(PID,PLAN,request_id='restart-deferred-workflow',authorization={'message':'연결을 바꾸고 이름을 바꿔줘','operations':['agent.configure','projects.rename']})
deadline=time.monotonic()+5
while time.monotonic()<deadline:
 snapshot=app.state.workflows.get(PID,snapshot['id'])
 if snapshot['state']=='awaiting_desktop':
  print(json.dumps({'workflow_id':snapshot['id']}),flush=True);os._exit(0)
 time.sleep(.01)
print(json.dumps(snapshot),flush=True);os._exit(2)
'''.replace('BACKEND',repr(str(Path(__file__).resolve().parents[1]))).replace('ROOT',repr(str(self.root))).replace('PID',repr(self.pid)).replace('PLAN',repr(self.deferred_plan()))
        child=subprocess.run([sys.executable,'-B','-c',script],capture_output=True,text=True,timeout=12)
        self.assertEqual(child.returncode,0,child.stdout+child.stderr)
        workflow_id=json.loads(child.stdout.splitlines()[-1])['workflow_id']
        from genesis.operations.service import OperationService
        from genesis.workflows.manager import WorkflowService
        from genesis.workflows.store import WorkflowStore
        restored=OperationService(self.app,self.root)
        calls=[];self.fixture.configure=lambda body:calls.append(body.model)
        manager=WorkflowService(WorkflowStore(self.root),self.app.state.jobs,restored.execute,
            queue=self.app.state.queue,desktop_bridge=restored.desktop)
        try:
            manager.start()
            final=self.wait_workflow(manager,workflow_id,{'interrupted','failed','cancelled'})
            self.assertEqual(final['state'],'interrupted',final)
            self.assertEqual(calls,[])
            self.assertEqual(self.app.state.projects.get(self.pid).name,'실제 프로젝트')
        finally:manager.shutdown()

    def test_registered_photo_sources_are_prepared_individually_without_a_model_limit(self):
        from PIL import Image
        import hashlib
        sources=[]
        for index in range(9):
            source=self.root/f'photo-{index}.png';Image.new('RGB',(32,32),(index*20,40,60)).save(source);sources.append(source)
        self.app.state.projects.import_inputs(self.pid,sources)
        for index in range(9):
            receipt=self.operations.execute(self.pid,'media.prepare',{'source_reference':f'input:{index}',
                'instruction':'앞으로 자연스럽게 이동','request':{'duration_seconds':8}},context=self.context('photo-'+str(index)))
            output=receipt['outputs']
            self.assertEqual(output['request']['duration_seconds'],8)
            self.assertEqual(output['source_images'][0]['sha256'],hashlib.sha256(sources[index].read_bytes()).hexdigest())
            self.assertEqual(output['source_images'][0]['width'],32)
            self.assertEqual(output['source_images'][0]['reference'],f'input:{index}')
            self.assertFalse(output['prompt_generated']);self.assertTrue(output['external_agent_required'])
            self.assertNotIn('prompt',output['request'])
            self.assertFalse(hasattr(self.app.state,'prompts'))

    def test_video_motion_descriptions_preserve_source_and_duration_for_external_writer(self):
        from PIL import Image
        from genesis.automation.motion import PRESETS
        import hashlib
        source=self.root/'preset-source.png';Image.new('RGB',(32,32),'blue').save(source)
        self.app.state.projects.import_input(self.pid,source)
        for number in ['1','2','3']:
            receipt=self.operations.execute(self.pid,'media.prepare',{'kind':'video','source_reference':'input:0',
                'instruction':number,'request':{'duration_seconds':8}},context=self.context('preset-source-'+number))
            self.assertEqual(receipt['outputs']['instruction'],PRESETS[number])
            self.assertEqual(receipt['outputs']['request']['duration_seconds'],8)
            self.assertEqual(receipt['outputs']['source_images'][0]['sha256'],hashlib.sha256(source.read_bytes()).hexdigest())
            self.assertFalse(receipt['outputs']['prompt_generated'])
        free='천천히 오른쪽으로 시선을 돌려줘'
        result=self.operations.execute(self.pid,'media.prepare',{'source_reference':'input:0','instruction':free},context=self.context('free-source'))
        self.assertEqual(result['outputs']['instruction'],free)
        result=self.operations.execute(self.pid,'media.prepare',{'kind':'image','source_reference':'input:0','instruction':'1'},context=self.context('image-number'))
        self.assertEqual(result['outputs']['instruction'],'1')

    def test_external_authored_prompt_is_exact_and_legacy_chat_source_is_rejected(self):
        original='  Exact positive\n\nDo not normalize this.  '
        self.operations.execute(self.pid,'legacy.set_draft',{'kind':'video',
            'request':{'prompt':original,'negative_prompt':'  negative\nverbatim  ','duration_seconds':8}},context=self.context('exact'))
        draft=self.app.state.projects.get(self.pid).requests['video']
        self.assertEqual(draft['prompt'],original)
        self.assertEqual(draft['negative_prompt'],'  negative\nverbatim  ')
        with self.assertRaises(ValueError):
            self.operations.execute(self.pid,'legacy.set_draft',{'kind':'video','prompt_source':{'message_id':'old-chat','block_index':0},
                'request':{'duration_seconds':8}},context=self.context('no-chat-source'))
        self.assertFalse(hasattr(self.app.state,'chat'))

    def test_workflow_owner_can_use_existing_generation_adapter(self):
        from PIL import Image
        from types import SimpleNamespace
        def image(request,emit,cancelled,workspace):
            path=workspace/'out.png'; Image.new('RGB',(256,256),'blue').save(path)
            return [SimpleNamespace(path=path,media_type='image/png',metadata={})]
        self.app.state.jobs.services['image']=image
        self.app.state.jobs.reserve_sequence('workflow:owned')
        try:
            receipt=self.operations.execute(self.pid,'legacy.generate',{'kind':'image','request':{'prompt':'cup','width':256,'height':256}},context=self.context('owner',sequence_owner='workflow:owned'))
            self.assertEqual(self.app.state.jobs.wait_terminal(receipt['submitted_job']).state,'completed')
            self.assertIsNotNone(self.app.state.jobs.ledger.find('owner'))
        finally:
            self.app.state.jobs.release_sequence('workflow:owned')

    def test_effects_keep_settings_storage_and_import_out_of_generation_preparation(self):
        specs={s['operation_id']:s for s in self.operations.describe()}
        for operation in ['image.generate','video.generate','video.continue','queue.start','legacy.run_cut']:
            self.assertTrue(self.operations.requires_gpu(operation),operation)
        for operation in ['jobs.get','jobs.cancel','preferences.set','agent.configure']:
            self.assertFalse(self.operations.requires_gpu(operation),operation)
        self.assertIn('settings',specs['preferences.set']['effects'])
        self.assertEqual(specs['files.import_images']['effects'],['import'])
        context=self.context('no-settings');context['authorization']={'message':'사진으로 영상을 생성해','effects':['generate','write','ui','import']}
        with self.assertRaises(ValueError):
            self.operations.execute(self.pid,'preferences.set',{'patch':{'language':'en'}},context=context)
        with self.assertRaises(ValueError):
            self.operations.execute(self.pid,'agent.configure',{},context=context)

    def test_job_read_and_cancel_are_completed_commands_not_generation_admissions(self):
        from threading import Event
        entered,release=Event(),Event()
        def image(*args):entered.set();release.wait(3);return []
        self.app.state.jobs.services['image']=image
        entry=self.app.state.automation.actions.entry(self.pid,{'kind':'image','request':{'prompt':'wait'}})
        job=self.app.state.jobs.submit('image',self.pid,entry.request)
        self.assertTrue(entered.wait(2))
        try:
            read=self.operations.execute(self.pid,'jobs.get',{'job_id':job.id},context=self.context('read-job'))
            self.assertEqual(read['state'],'completed');self.assertEqual(read['result']['id'],job.id)
            cancel=self.operations.execute(self.pid,'jobs.cancel',{'job_id':job.id},context=self.context('cancel-job'))
            self.assertEqual(cancel['state'],'completed');self.assertNotIn('submitted_job',cancel)
            self.assertEqual(cancel['result']['id'],job.id)
        finally:
            release.set();self.app.state.jobs.wait_terminal(job.id)

    def test_actual_directory_choice_and_current_default_are_bounded_path_authority(self):
        destination=self.root/'chosen-by-user';destination.mkdir()
        with self.assertRaises(ValueError):
            self.operations.execute(self.pid,'legacy.set_output_directory',{'directory':str(destination)},context=self.context('unapproved-dir'))
        waiting=self.operations.execute(self.pid,'output.choose_folder',{},context=self.context('choose-dir'))
        command=self.operations.desktop.claim('folder-window')[0]
        self.operations.desktop.ack(command['command_id'],consumer_id='folder-window',state='completed',result={'directory':str(destination)})
        receipt=self.operations.execute(self.pid,'legacy.set_output_directory',{'directory':str(destination)},context=self.context('use-choice'))
        self.assertEqual(receipt['state'],'completed')
        self.assertEqual(self.app.state.output_preferences.get().directory,str(destination))
        # A later request can name the actual current app setting without spelling its path.
        later=self.context('current-default');later['request_id']='later-human-request'
        self.assertEqual(self.operations.execute(self.pid,'legacy.set_output_directory',{'directory':str(destination)},context=later)['state'],'completed')

    def test_large_ui_selection_is_paged_without_truncating_actual_members(self):
        from genesis.operations.contracts import UIContext
        ids=['reference-'+str(n) for n in range(701)]
        ui=UIContext(revision=1,project_id=self.pid,tab='video',selection={'reference_ids':ids})
        self.assertEqual(len(ui.selection.reference_ids),701)
        context=self.context('selection-page',ui_context=ui.model_dump(mode='json'))
        page=self.operations.execute(self.pid,'ui.selection.read',{'offset':660,'limit':60},context=context)
        self.assertEqual(page['result']['ids'],ids[660:]);self.assertEqual(page['result']['total'],701)

    def test_provider_lease_is_reentrant_only_for_current_chat_and_serializes_other_turns(self):
        from threading import Event,Thread
        from genesis.operations.provider_lock import provider_call,provider_owner
        prompts=self.fixture
        prompts.lock.acquire();binding=provider_owner.set(prompts)
        try:
            self.assertEqual(provider_call(prompts,lambda:'current'),'current')
        finally:
            provider_owner.reset(binding)
        entered,done=Event(),Event()
        def worker():
            entered.set();provider_call(prompts,lambda:done.set())
        thread=Thread(target=worker);thread.start();self.assertTrue(entered.wait(1))
        self.assertFalse(done.wait(.1))
        prompts.lock.release();thread.join(2);self.assertTrue(done.is_set())

    def test_live_capability_inventory_and_existing_get_capabilities_agree(self):
        from genesis.automation.contracts import AppAction
        from genesis.automation.capabilities import catalog
        live=catalog(self.operations)
        self.assertTrue(all(row['connected'] for row in live),live)
        actual=self.app.state.automation.actions.execute(self.pid,AppAction(name='get_capabilities',arguments='{}'))
        self.assertEqual(actual['capabilities'],live)

    def test_desktop_terminal_receipt_ok_matches_cancelled_failed_and_completed(self):
        for state in ['cancelled','failed','interrupted','completed']:
            with self.subTest(state=state):
                receipt=self.operations.execute(self.pid,'ui.tab',{'tab':'video'},context=self.context('ack-'+state))
                command=self.operations.desktop.claim('ack-window')[0]
                self.operations.desktop.ack(command['command_id'],consumer_id='ack-window',state=state,result={})
                final=self.operations.get_receipt(self.pid,receipt['invocation_id'])
                self.assertEqual(final['state'],state);self.assertEqual(final['ok'],state=='completed')

    def test_queue_receipts_reconcile_complete_failure_stop_and_restart(self):
        from PIL import Image
        from types import SimpleNamespace
        from threading import Event
        from genesis.operations.service import OperationService
        for state in ['completed','failed','cancelled']:
            with self.subTest(state=state):
                pid=self.app.state.projects.create('queue-'+state).id
                entered,release=Event(),Event()
                def image(request,emit,cancelled,workspace):
                    entered.set()
                    if state=='cancelled':release.wait(3)
                    if state=='failed':raise RuntimeError('owned queue failure')
                    path=workspace/'out.png';Image.new('RGB',(256,256),'red').save(path)
                    return [SimpleNamespace(path=path,media_type='image/png',metadata={})]
                self.app.state.jobs.services['image']=image
                entry=self.app.state.automation.actions.entry(pid,{'kind':'image','request':{'prompt':'queue item'}})
                self.app.state.queue.add(pid,entry)
                receipt=self.operations.execute(pid,'queue.start',{},context=self.context('queue-'+state))
                self.assertTrue(entered.wait(2))
                if state=='cancelled':
                    stopped=self.operations.execute(pid,'queue.stop',{},context=self.context('stop-queue'))
                    self.assertEqual(stopped['state'],'completed');release.set()
                self.app.state.queue.thread.join(5)
                self.assertFalse(self.app.state.queue.thread.is_alive())
                final=self.operations.get_receipt(pid,receipt['invocation_id'])
                self.assertEqual(final['state'],state,final);self.assertEqual(final['ok'],state=='completed')
                restored=OperationService(self.app,self.root)
                self.assertEqual(restored.get_receipt(pid,receipt['invocation_id'])['state'],state)


if __name__ == '__main__':
    unittest.main()

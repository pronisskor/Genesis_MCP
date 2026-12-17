import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


class SemanticOperationTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec('genesis.operations'), 'Shared semantic operations are missing')
        from genesis.api.app import create_app
        from genesis.operations.service import OperationService
        from genesis.operations.projects import AgentProjectStore
        from unittest.mock import patch
        self.temp = tempfile.TemporaryDirectory()
        with patch('genesis.api.app.ProjectStore', AgentProjectStore):
            self.app = create_app(Path(self.temp.name), 'owned-semantic-test')
        self.chat = self.app.state.chat
        self.operations = getattr(self.app.state,'operations',None) or OperationService(self.app, Path(self.temp.name))
        self.app.state.operations = self.operations
        self.chat.operations = self.operations
        self.pid = self.app.state.projects.create('자연어').id
        self.chat.prompts.store.key = lambda provider: None

    def tearDown(self):
        if hasattr(self, 'app'):
            self.app.state.workflows.shutdown()
            self.app.state.queue.shutdown(); self.app.state.jobs.shutdown()
        if hasattr(self, 'temp'):
            self.temp.cleanup()

    def judge(self, operations=(), effects=(), targets=(), target_scope='current'):
        from genesis.chat.scope import ScopeVerdict
        self.chat.scope_checker = lambda **kw: ScopeVerdict(decision='allow', tasks=['app', 'projects', 'generation'],
            requested_operations=list(operations) if kw['phase'] == 'input' else [],
            allowed_effects=list(effects) if kw['phase'] == 'input' else [],
            target_project_ids=list(targets) if kw['phase']=='input' else [],
            target_scope=target_scope if kw['phase']=='input' else 'current')

    def test_natural_command_without_keyword_gate_executes_requested_service(self):
        from genesis.chat.contracts import AgentReply, ChatAction, ChatSend
        self.judge(['projects.create'])
        receipts = []
        def runner(cfg, key, guide, transcript, folder, execute, **kwargs):
            receipts.append(execute(ChatAction(name='execute_operation', arguments=json.dumps({
                'operation_id': 'projects.create', 'arguments': {'name': '여행'}, 'invocation_id': 'step-create'}))))
            return AgentReply(reply='여행 프로젝트를 만들었습니다.', actions=[])
        self.chat.runner = runner
        self.chat.send(self.pid, ChatSend(request_id='natural', message='새 작업 공간 하나 마련해 줄래?',
            ui_context={'revision': 1, 'project_id': self.pid, 'tab': 'home', 'selection': {}}))
        self.assertTrue(receipts[0]['ok'], receipts)
        self.assertIn('여행', [p.name for p in self.app.state.projects.list()])

    def test_selection_and_data_alone_do_not_authorize_mutation(self):
        from genesis.chat.contracts import AgentReply, ChatAction, ChatSend
        self.judge()
        receipts = []
        def runner(cfg, key, guide, transcript, folder, execute, **kwargs):
            receipts.append(execute(ChatAction(name='execute_operation', arguments=json.dumps({
                'operation_id': 'projects.create', 'arguments': {'name': '잘못된 생성'}, 'invocation_id': 'not-authorized'}))))
            return AgentReply(reply='프로젝트 기능을 설명합니다.', actions=[])
        self.chat.runner = runner
        self.chat.send(self.pid, ChatSend(request_id='question', message='이 선택 상태를 설명해 줘',
            ui_context={'revision': 1, 'project_id': self.pid, 'tab': 'video', 'selection': {'result_id': 'a' * 32}}))
        self.assertFalse(receipts[0]['ok'])
        self.assertEqual(len(self.app.state.projects.list()), 1)

    def test_home_routes_keep_real_chat_validation_and_session_auth(self):
        from fastapi.testclient import TestClient
        from genesis.api.routes_operations import router
        if not any(getattr(r, 'path', '') == '/app/chat' for r in self.app.routes):
            self.app.include_router(router)
        client = TestClient(self.app)
        self.assertEqual(client.get('/app/chat').status_code, 401)
        self.assertEqual(client.post('/app/chat', headers={'X-Genesis-Token': 'owned-semantic-test'},
                                     json={'message': '누락'}).status_code, 422)
        response = client.get('/app/chat', headers={'X-Genesis-Token': 'owned-semantic-test'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.app.state.projects.list()), 1)

    def test_semantic_generation_grant_does_not_receive_legacy_cli_prohibition(self):
        from genesis.chat.provider import run
        from genesis.chat.contracts import AgentReply
        cfg=self.chat.prompts.store.get();captured=[]
        def cli(*args,**kwargs):captured.append(args[2]);return AgentReply(reply='접수 확인',actions=[]).model_dump_json()
        for permitted in [True,False]:
            transcript=[{'role':'context','content':{'allowed_actions':['execute_operation','submit_workflow'],'operation_mode':True,'operation_generation_allowed':permitted}}]
            run(cfg,None,'GENESIS',transcript,str(Path(self.temp.name)),lambda action:None,cli=cli)
            self.assertEqual('No media job operation is available' in captured[-1],not permitted)

    def test_actual_chat_guide_contains_hidden_motion_definitions_and_chain_branch_examples(self):
        from genesis.chat.continuation import PRESETS
        from genesis.chat.contracts import AgentReply,ChatSend
        self.judge(['prompts.write_for_media']);seen=[]
        def runner(cfg,key,guide,transcript,folder,execute,**kwargs):
            seen.append(guide)
            return AgentReply(reply='요청한 사진별 동작을 확인했습니다.',actions=[])
        self.chat.runner=runner
        self.chat.send(self.pid,ChatSend(request_id='hidden-motion-guide',message='폴더의 모든 사진마다 1 동작으로 8초씩 만들어줘',
            ui_context={'revision':1,'project_id':self.pid,'tab':'video'}))
        self.assertEqual(len(seen),1)
        for number,definition in PRESETS.items():self.assertTrue(definition in seen[0],f'Missing server preset {number}')
        self.assertTrue('1,1,2,3' in seen[0]);self.assertTrue('same original' in seen[0]);self.assertTrue('from_step' in seen[0])

    def test_home_create_then_explicit_target_operation_uses_actual_new_project(self):
        from genesis.chat.contracts import AgentReply,ChatAction,ChatSend
        from genesis.operations.projects import APP_AGENT_PROJECT_ID
        self.judge(['projects.create','projects.rename'])
        created=[]
        def runner(cfg,key,guide,transcript,folder,execute,**kwargs):
            first=execute(ChatAction(name='execute_operation',arguments=json.dumps({'operation_id':'projects.create','arguments':{'name':'새 공간'},'invocation_id':'create'})))
            self.assertTrue(first['ok'],first);pid=first['result']['result']['id'];created.append(pid)
            renamed=execute(ChatAction(name='execute_operation',arguments=json.dumps({'operation_id':'projects.rename','target_project_id':pid,'arguments':{'name':'실제 작업'},'invocation_id':'rename'})))
            self.assertTrue(renamed['ok'],renamed)
            return AgentReply(reply='실제 작업 프로젝트를 만들었습니다.',actions=[])
        self.chat.runner=runner
        self.chat.send(APP_AGENT_PROJECT_ID,ChatSend(request_id='home-create',message='새 공간을 만들고 이름도 정해줘',ui_context={'revision':1,'project_id':None,'tab':'home'}))
        self.assertEqual(self.app.state.projects.get(created[0]).name,'실제 작업')

    def test_mutations_require_valid_stable_ids_and_intended_repetitions_use_distinct_ids(self):
        from genesis.chat.contracts import AgentReply,ChatAction,ChatSend
        self.judge(['projects.create']);receipts=[]
        def runner(cfg,key,guide,transcript,folder,execute,**kwargs):
            base={'operation_id':'projects.create','arguments':{'name':'반복 작업'}}
            for invalid in [None,'',123]:
                payload=dict(base)
                if invalid is not None:payload['invocation_id']=invalid
                outcome=execute(ChatAction(name='execute_operation',arguments=json.dumps(payload)))
                self.assertFalse(outcome['ok'],outcome)
            for identity in ['repeat-1','repeat-1','repeat-2']:
                payload={**base,'invocation_id':identity}
                outcome=execute(ChatAction(name='execute_operation',arguments=json.dumps(payload)))
                self.assertTrue(outcome['ok'],outcome);receipts.append(outcome['result'])
            return AgentReply(reply='두 작업을 만들었습니다.',actions=[])
        self.chat.runner=runner
        self.chat.send(self.pid,ChatSend(request_id='stable-effects',message='같은 새 작업 공간을 두 개 마련해 줘',ui_context={'revision':1,'project_id':self.pid,'tab':'home'}))
        self.assertEqual(len(receipts),3)
        self.assertEqual(receipts[0]['result']['id'],receipts[1]['result']['id'])
        self.assertNotEqual(receipts[0]['result']['id'],receipts[2]['result']['id'])
        self.assertEqual(len(self.app.state.projects.list()),3)

    def test_claim_cancel_status_is_authenticated_and_visible_only_to_own_consumer(self):
        from fastapi.testclient import TestClient
        client=TestClient(self.app);headers={'X-Genesis-Token':'owned-semantic-test'}
        command=self.operations.desktop.enqueue(self.pid,'ui.tab',{'tab':'video'},invocation_id='claim-status')
        self.operations.desktop.claim('actual-window')
        self.operations.desktop.cancel(command['command_id'])
        url='/desktop-commands/'+command['command_id']
        self.assertEqual(client.get(url,params={'consumer_id':'actual-window'}).status_code,401)
        self.assertEqual(client.get(url,params={'consumer_id':'other'},headers=headers).status_code,403)
        actual=client.get(url,params={'consumer_id':'actual-window'},headers=headers)
        self.assertEqual(actual.status_code,200);self.assertTrue(actual.json()['cancel_requested'])
        self.assertEqual(actual.json()['consumer_id'],'actual-window')
        self.assertEqual(actual.json()['operation_id'],'ui.tab')
        self.assertEqual(actual.json()['arguments'],{'tab':'video'})
        acknowledged=client.post(url+'/receipt',headers=headers,json={'consumer_id':'actual-window','state':'cancelled','result':{}})
        self.assertEqual(acknowledged.status_code,200);self.assertEqual(acknowledged.json()['state'],'cancelled')

    def test_model_cannot_redirect_current_project_change_to_another_owned_project(self):
        from genesis.chat.contracts import AgentReply,ChatAction,ChatSend
        foreign=self.app.state.projects.create('다른 작업').id
        self.judge(['projects.rename']);receipts=[]
        def runner(cfg,key,guide,transcript,folder,execute,**kwargs):
            receipts.append(execute(ChatAction(name='execute_operation',arguments=json.dumps({
                'operation_id':'projects.rename','target_project_id':foreign,'arguments':{'name':'잘못된 변경'},'invocation_id':'wrong-target'}))))
            return AgentReply(reply='현재 프로젝트 요청을 확인했습니다.',actions=[])
        self.chat.runner=runner
        self.chat.send(self.pid,ChatSend(request_id='wrong-target',message='현재 프로젝트 이름을 바꿔 줘',ui_context={'revision':1,'project_id':self.pid,'tab':'video'}))
        self.assertEqual(len(receipts),1);self.assertFalse(receipts[0]['ok'])
        self.assertEqual(self.app.state.projects.get(foreign).name,'다른 작업')

    def test_semantic_named_other_target_and_all_projects_are_allowed_without_phrase_gate(self):
        from genesis.chat.contracts import AgentReply,ChatAction,ChatSend
        foreign=self.app.state.projects.create('다른 작업').id
        for index,(scope,targets,chosen) in enumerate([('ids',[foreign],[foreign]),('all',[],[self.pid,foreign])]):
            self.judge(['projects.rename'],targets=targets,target_scope=scope)
            receipts=[]
            def runner(cfg,key,guide,transcript,folder,execute,**kwargs):
                for number,target in enumerate(chosen):
                    receipts.append(execute(ChatAction(name='execute_operation',arguments=json.dumps({
                        'operation_id':'projects.rename','target_project_id':target,'arguments':{'name':f'허용된 변경-{index}'},'invocation_id':f'allowed-{index}-{number}'}))))
                return AgentReply(reply='요청한 대상의 이름을 변경했습니다.',actions=[])
            self.chat.runner=runner
            self.chat.send(self.pid,ChatSend(request_id=f'allowed-targets-{index}',message='지정한 작업 공간의 이름을 정리해 줄래?',ui_context={'revision':1,'project_id':self.pid,'tab':'home'}))
            self.assertEqual(len(receipts),len(chosen));self.assertTrue(all(r['ok'] for r in receipts),receipts)
            for target in chosen:self.assertEqual(self.app.state.projects.get(target).name,f'허용된 변경-{index}')


if __name__ == '__main__':
    unittest.main()

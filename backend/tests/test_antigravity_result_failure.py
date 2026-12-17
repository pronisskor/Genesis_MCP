import json, tempfile, unittest
from pathlib import Path
from unittest.mock import Mock, patch
from genesis.chat.provider import run
from genesis.prompts.providers import ProviderError, parse_cli, invoke
from genesis.prompts.contracts import ConnectionInput
from scope_fixtures import create_app, allow_scope
from genesis.chat.contracts import ChatSend


def envelope(reply='', actions=None):
    return json.dumps({'reply':reply,'actions':actions or [],'prompt_kinds':[]})


class AntigravityResultFailureTests(unittest.TestCase):
    cfg=ConnectionInput(provider='antigravity',model='gemini-3.1-pro-high',reasoning_effort='high')

    def test_successful_submission_finishes_from_actual_result_without_another_cli_call(self):
        calls=[];operations=[]
        def cli(*args,**kwargs):
            calls.append(args)
            if len(calls)>1:raise ProviderError('Antigravity 응답에 실패했습니다.')
            return envelope('생성하겠습니다',[{'name':'generate','arguments':'{"kind":"image","request":{"prompt":"red cup"}}'}])
        def execute(action):
            operations.append(action.name)
            return {'ok':True,'result':{'submitted_job':'owned_job','kind':'image','state':'queued'}}
        reply=run(self.cfg,None,'rules',[],'.',execute,cli=cli)
        self.assertEqual(operations,['generate']);self.assertEqual(len(calls),1)
        self.assertIn('접수',reply.reply);self.assertNotIn('완료됐',reply.reply);self.assertEqual(reply.prompt_kinds,['image'])

    def test_submission_batch_keeps_preparation_and_reports_partial_failure(self):
        actions=[{'name':'remember_work','arguments':'{"content":"red cup"}'},
            {'name':'generate','arguments':'{"kind":"video","request":{"prompt":"cup"}}'},
            {'name':'add_item','arguments':'{"kind":"image","request":{"prompt":"cup"}}'}]
        called=[]
        def execute(action):
            called.append(action.name)
            if action.name=='generate':return {'ok':True,'result':{'submitted_job':'video_job','kind':'video','state':'running'}}
            if action.name=='add_item':return {'ok':False,'error':'이미 생성 중입니다.'}
            return {'ok':True,'result':{'work_saved':True}}
        cli=Mock(return_value=envelope('진행',actions))
        reply=run(self.cfg,None,'rules',[],'.',execute,cli=cli)
        self.assertEqual(called,['remember_work','generate','add_item']);self.assertEqual(cli.call_count,1)
        self.assertIn('이미 생성 중',reply.reply);self.assertEqual(reply.prompt_kinds,['video'])

    def test_queue_start_is_receipt_not_completion(self):
        cli=Mock(return_value=envelope('시작',[{'name':'start_queue','arguments':'{}'}]))
        reply=run(self.cfg,None,'rules',[],'.',lambda a:{'ok':True,'result':{'state':'running'}},cli=cli)
        self.assertEqual(cli.call_count,1);self.assertIn('순서',reply.reply);self.assertNotIn('완료됐',reply.reply)

    def test_failed_submission_still_returns_agent_explanation_without_false_receipt(self):
        cli=Mock(side_effect=[envelope('시작',[{'name':'generate','arguments':'{"kind":"image","request":{"prompt":"cup"}}'}]),envelope('이미 생성 중이어서 새 작업은 접수되지 않았습니다.')])
        reply=run(self.cfg,None,'rules',[],'.',lambda a:{'ok':False,'error':'이미 생성 중'},cli=cli)
        self.assertEqual(cli.call_count,2);self.assertIn('접수되지',reply.reply)

    def test_response_format_error_is_safe_and_retryable_auth_is_not(self):
        for error,expected,retry in [('Malformed function call: Function call is empty - no input to parse. secret-token','답변 형식',True),('authentication required secret-token','계정 인증',False),('quota exceeded secret-token','사용 한도',False),('unclassified secret-token','답변을 완성',False)]:
            with self.subTest(error=error):
                with self.assertRaises(ProviderError) as caught:parse_cli('antigravity',json.dumps({'event':'result','result':{'status':'ERROR','error':error}}))
                self.assertIn(expected,str(caught.exception));self.assertNotIn('secret-token',str(caught.exception))
                self.assertEqual(getattr(caught.exception,'retryable',False),retry)

    def test_format_retry_does_not_repeat_previously_queued_operation(self):
        add=envelope('추가',[{'name':'add_item','arguments':'{"kind":"image","request":{"prompt":"cup"}}'}])
        def format_error():
            try:parse_cli('antigravity',json.dumps({'event':'result','result':{'status':'ERROR','error':'Malformed function call: no input to parse'}}))
            except ProviderError as exc:return exc
        cli=Mock(side_effect=[add,format_error(),add,envelope('목록에 한 번 추가했습니다.')])
        executed=[]
        reply=run(self.cfg,None,'rules',[],'.',lambda a:executed.append(a.name) or {'ok':True,'result':{'added_id':'one'}},cli=cli)
        self.assertEqual(executed,['add_item']);self.assertIn('한 번',reply.reply)

    def test_format_retry_is_bounded_and_does_not_retry_login(self):
        def failure(error):
            try:parse_cli('antigravity',json.dumps({'event':'result','result':{'status':'ERROR','error':error}}))
            except ProviderError as exc:return exc
        for error,count in [('Malformed function call: no input to parse',2),('authentication required',1)]:
            cli=Mock(side_effect=failure(error))
            with self.assertRaises(ProviderError):run(self.cfg,None,'rules',[],'.',Mock(),cli=cli)
            self.assertEqual(cli.call_count,count)

    def test_nonzero_process_uses_terminal_format_error_without_exposing_raw_text(self):
        process=Mock(returncode=1)
        process.communicate.return_value=(json.dumps({'event':'result','result':{'status':'ERROR','error':'Malformed function call: no input to parse secret'}}).encode(),b'private-user secret')
        with tempfile.TemporaryDirectory() as folder,patch('genesis.prompts.providers.executable_command',return_value=['fixture']),patch('genesis.prompts.providers.subprocess.Popen',return_value=process):
            cfg=Mock(mode='agent',provider='antigravity',model='gemini-3.1-pro-high',reasoning_effort='high',detected_executable='fixture.exe')
            with self.assertRaises(ProviderError) as caught:invoke(cfg,None,'rules','request',folder)
        self.assertIn('답변 형식',str(caught.exception));self.assertTrue(getattr(caught.exception,'retryable',False));self.assertNotIn('secret',str(caught.exception))

    def test_actual_saved_operation_and_same_request_id_do_not_submit_again(self):
        with tempfile.TemporaryDirectory() as folder:
            app=create_app(Path(folder),'test-only')
            try:
                project=app.state.projects.create('receipt');app.state.prompts.store.put(self.cfg)
                app.state.jobs.services['image']=lambda *args:[]
                cli=Mock(side_effect=[envelope('이미지 생성',[{'name':'generate','arguments':'{"kind":"image","request":{"prompt":"cup","width":256,"height":256}}'}]),ProviderError('답변 실패')])
                app.state.chat.runner=lambda cfg,key,system,transcript,folder,execute:run(cfg,key,system,transcript,folder,execute,cli=cli)
                body=ChatSend(message='컵 이미지 생성',request_id='one')
                view=app.state.chat.send(project.id,body)
                self.assertEqual(view.conversation.messages[-1].role,'assistant')
                self.assertEqual(len(app.state.jobs.jobs),1)
                again=app.state.chat.send(project.id,body)
                self.assertEqual(again.conversation.messages,view.conversation.messages);self.assertEqual(len(app.state.jobs.jobs),1);self.assertEqual(cli.call_count,1)
                saved=json.loads((app.state.projects.directory(project.id)/'conversation.json').read_text(encoding='utf-8'))
                self.assertEqual(saved['messages'][-1]['generation_targets'][0]['kind'],'image')
            finally:app.state.queue.shutdown();app.state.jobs.shutdown()

if __name__=='__main__':unittest.main()

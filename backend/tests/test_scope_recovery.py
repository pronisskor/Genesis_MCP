import json
import tempfile
import unittest
from pathlib import Path
from genesis.chat.scope import check_scope
from genesis.prompts.providers import ProviderError
from genesis.api.app import create_app
from genesis.chat.contracts import ChatSend


class RecoveryTests(unittest.TestCase):
    def test_malformed_judgment_is_reported_as_format_after_two_checks(self):
        from genesis.chat.scope import failure_info
        calls=[]
        def provider(*args,**kwargs):calls.append(1);return 'not-json'
        with tempfile.TemporaryDirectory() as folder:
            try:check_scope(cfg=None,key='',phase='input',payload={},folder=folder,invoke_fn=provider)
            except Exception as exc:info=failure_info(exc,'input',1)
        self.assertEqual(len(calls),2);self.assertEqual(info['reason'],'format');self.assertEqual(info['attempts'],2)

    def test_only_read_only_scope_retries_transient_failure(self):
        calls=[]
        def provider(*args, **kwargs):
            calls.append(kwargs)
            if len(calls)==1:
                error=ProviderError('private fixture');error.kind='timeout';error.transient=True
                raise error
            return '{"decision":"allow","tasks":["generation"]}'
        with tempfile.TemporaryDirectory() as folder:
            try: verdict=check_scope(cfg=None,key='',phase='input',payload={},folder=folder,invoke_fn=provider)
            except ProviderError: self.fail('A transient read-only check must be retried once')
        self.assertEqual(verdict.decision,'allow');self.assertEqual(len(calls),2)
        self.assertEqual(calls[0]['timeout'],90)

    def test_authentication_failure_not_retried(self):
        calls=[]
        def provider(*args,**kwargs):
            calls.append(1);error=ProviderError('private fixture');error.kind='authentication';raise error
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ProviderError):check_scope(cfg=None,key='',phase='input',payload={},folder=folder,invoke_fn=provider)
        self.assertEqual(len(calls),1)

    def test_scope_failure_records_reason_and_elapsed_without_private_text_or_action(self):
        with tempfile.TemporaryDirectory() as folder:
            app=create_app(Path(folder),'recovery');pid=app.state.projects.create('test').id
            chat=app.state.chat
            def checker(**kwargs):
                self.assertEqual(getattr(chat.view(pid).conversation,'stage',None),'checking_input')
                error=ProviderError('private fixture token');error.kind='timeout';error.attempts=2
                raise error
            chat.scope_checker=checker
            try:
                body=ChatSend(request_id='retry-safe',message='선택한 원본을 2배 확대해줘',generation_kind='upscale')
                answer=chat.send(pid,body)
                audit=json.loads((app.state.projects.directory(pid)/'scope-audit.json').read_text(encoding='utf-8'))[-1]['reply']
                self.assertEqual(audit['reason'],'timeout');self.assertEqual(audit['attempts'],2)
                self.assertGreaterEqual(audit['elapsed_seconds'],0)
                self.assertIn('시간',answer.conversation.messages[-1].content)
                self.assertNotIn('private',json.dumps(audit)+answer.conversation.messages[-1].content)
                self.assertEqual(len(chat.send(pid,body).conversation.messages),len(answer.conversation.messages))
                self.assertFalse(any(m.role=='action' for m in answer.conversation.messages))
            finally:app.state.queue.shutdown();app.state.jobs.shutdown()

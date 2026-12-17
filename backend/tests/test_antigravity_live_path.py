import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch,Mock
from genesis.prompts.contracts import ConnectionInput
from genesis.prompts.settings import ConnectionStore
from genesis.prompts.service import PromptService
from genesis.prompts.providers import invoke,ProviderError,cli_failure
from genesis.chat.contracts import AgentReply


class AntigravityLivePathTests(unittest.TestCase):
    def test_schema_references_have_the_file_the_cli_resolves_in_a_spaced_folder(self):
        with TemporaryDirectory(prefix="user's spaced profile-") as folder:
            cfg=Mock(mode='agent',provider='antigravity',model='gemini-3.1-pro-high',reasoning_effort='high',detected_executable='agy.exe')
            reply={'reply':'완료','actions':[]}
            def transport(command,stdin,cwd,environment,timeout):
                referenced=Path(cwd)/'schema.json'
                self.assertTrue(referenced.is_file(),'Antigravity resolves local $refs from schema.json in the working folder')
                self.assertEqual(json.loads(referenced.read_text(encoding='utf-8')),AgentReply.model_json_schema())
                return json.dumps({'event':'result','result':{'status':'SUCCESS','structured_output':reply}}).encode(),b'',0
            # Native ownership/handles are verified with actual processes in
            # test_agent_process_cleanup; this test owns schema transport only.
            with patch('genesis.prompts.providers.executable_command',side_effect=lambda exe,args:args),patch('genesis.prompts.providers.communicate_owned',side_effect=transport):
                self.assertEqual(json.loads(invoke(cfg,None,'rules','request',folder,schema=AgentReply.model_json_schema())),reply)

    def test_antigravity_connection_checks_the_actual_chat_contract(self):
        seen=[]
        def call(*args,**kwargs):
            seen.append(kwargs.get('schema'))
            return json.dumps({'reply':'GENESIS_OK','actions':[]})
        with TemporaryDirectory() as folder:
            store=ConnectionStore(folder);store.put(ConnectionInput(provider='antigravity',model='gemini-3.1-pro-high',reasoning_effort='high'))
            service=PromptService(store,Path(folder)/'temp',invoke=call)
            self.assertEqual(service.test().status,'verified')
            self.assertEqual(seen,[AgentReply.model_json_schema()])

    def test_connection_rejects_plain_text_or_unrequested_app_actions(self):
        for raw in ['GENESIS_OK',json.dumps({'reply':'GENESIS_OK','actions':[{'name':'get_state','arguments':'{}'}]})]:
            with TemporaryDirectory() as folder:
                store=ConnectionStore(folder);store.put(ConnectionInput(provider='antigravity',model='gemini-3.1-pro-high',reasoning_effort='high'))
                service=PromptService(store,Path(folder)/'temp',invoke=lambda *a,**kw:raw)
                with self.assertRaises(ProviderError):service.test()
                self.assertEqual(store.get().status,'failed')

    def test_schema_preparation_error_is_not_a_login_instruction_and_hides_detail(self):
        message=cli_failure('antigravity',1,b'invalid --json-schema: failing loading file:///private-account/schema.json SECRET')
        self.assertIn('대화 응답 형식',message);self.assertNotIn('로그인',message);self.assertNotIn('SECRET',message);self.assertNotIn('private',message)

if __name__=='__main__': unittest.main()

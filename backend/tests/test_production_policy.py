import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from genesis.prompts.contracts import ConnectionPublic
from genesis.prompts.providers import cli_request
from genesis.chat.contracts import ChatAction


class ProductionPolicyTests(unittest.TestCase):
    def test_codex_has_no_shell_web_or_external_tools(self):
        args,_=cli_request(ConnectionPublic(provider='codex',model='test'),'hello')
        self.assertIn('shell_tool',args)
        self.assertIn('multi_agent',args)
        self.assertIn('web_search="disabled"',args)
        self.assertNotIn('--dangerously-bypass-approvals-and-sandbox',args)

    def test_unknown_action_is_rejected(self):
        for name in ['shell','edit_code','install','read_file','web','mcp','delete_project']:
            with self.assertRaises(ValueError):ChatAction(name=name,arguments='{}')

    def test_antigravity_hook_only_reads_exact_owned_photos(self):
        from genesis.prompts.agent_policy import photo_decision, stage_agent
        with TemporaryDirectory() as folder:
            photo=Path(folder)/'photo_01.png';photo.write_bytes(b'fixture')
            stage_agent(folder,[{'path':str(photo)}])
            policy=json.loads((Path(folder)/'.agents/production-policy.json').read_text())
            self.assertEqual(photo_decision({'toolCall':{'name':'finish','args':{'reply':'answer'}}},policy)['decision'],'allow')
            self.assertEqual(photo_decision({'toolCall':{'name':'view_file','args':{'AbsolutePath':str(photo)}}},policy)['decision'],'allow')
            for call in [{'name':'view_file','args':{'AbsolutePath':str(Path(folder)/'code.py')}},{'name':'run_command','args':{'CommandLine':'echo unsafe'}},{'name':'write_to_file','args':{'TargetFile':str(photo)}},{'name':'mcp_test','args':{}}]:
                self.assertEqual(photo_decision({'toolCall':call},policy)['decision'],'deny')
            photo.write_bytes(b'changed')
            self.assertEqual(photo_decision({'toolCall':{'name':'view_file','args':{'AbsolutePath':str(photo)}}},policy)['decision'],'deny')

    def test_api_only_exposes_app_functions(self):
        from genesis.chat.provider import tools
        for provider in ['openai','claude','gemini']:
            value=json.dumps(tools(provider))
            self.assertIn('genesis_action',value)
            self.assertNotIn('web_search',value)
            self.assertNotIn('code_interpreter',value)

import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from genesis.prompts.contracts import LoginRequest, ConnectionInput, ConnectionPublic
from genesis.prompts.login import LoginManager
from genesis.prompts.providers import ProviderError, invoke, agent_environment
from genesis.prompts.settings import ConnectionStore
from genesis.prompts.service import PromptService


class AgentLoginTests(unittest.TestCase):
    def test_antigravity_cold_and_expired_catalog_load_without_manual_refresh(self):
        from genesis.prompts.catalog import CatalogService
        from genesis.prompts.contracts import CatalogRequest
        proc=Mock(returncode=0,stdout=b'gemini-3.1-pro-high Gemini 3.1 Pro (High)\n')
        with TemporaryDirectory() as tmp,patch('genesis.prompts.catalog.find_executable',return_value=sys.executable),patch('genesis.prompts.catalog.subprocess.run',return_value=proc) as launch:
            service=CatalogService(tmp);body=CatalogRequest(provider='antigravity')
            self.assertEqual(service.get(body).models[0].id,'gemini-3.1-pro-high')
            service.get(body);self.assertEqual(launch.call_count,1)
            service.cache[('antigravity',sys.executable)]=(0,service.get(body))
            self.assertEqual(service.get(body).models[0].id,'gemini-3.1-pro-high');self.assertEqual(launch.call_count,2)
            self.assertEqual(CatalogService(tmp).get(body).models[0].id,'gemini-3.1-pro-high');self.assertEqual(launch.call_count,3)

    def test_official_antigravity_location_without_path(self):
        from genesis.prompts.discovery import find_executable
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'agy/bin/agy.exe';path.parent.mkdir(parents=True);path.touch()
            with patch.dict(os.environ,{'LOCALAPPDATA':tmp,'USERPROFILE':tmp},clear=True),patch('shutil.which',return_value=None):
                self.assertEqual(Path(find_executable('antigravity')),path)
                self.assertIsNone(find_executable('antigravity',str(Path(tmp)/'missing.exe')))

    def test_login_is_model_independent_official_command_and_not_duplicated(self):
        commands={'codex':['login'],'claude_agent':['auth','login'],'copilot':['login','--web-flow'],'antigravity':[]}
        manager=LoginManager()
        with patch('genesis.prompts.login.find_executable',return_value=sys.executable),patch('genesis.prompts.login.subprocess.Popen') as launch:
            launch.return_value.poll.return_value=None
            for provider,args in commands.items():
                body=LoginRequest(provider=provider)
                self.assertEqual(manager.start(body,'.').provider,provider)
                self.assertEqual(launch.call_args.args[0][1:],args)
                self.assertNotIn('stdout',launch.call_args.kwargs)
                manager.start(body,'.')
            self.assertEqual(launch.call_count,4)

    def test_service_states_are_separate_and_window_exit_is_not_model_verification(self):
        manager=LoginManager();process=Mock();process.poll.return_value=None
        with patch('genesis.prompts.login.find_executable',return_value=sys.executable),patch('genesis.prompts.login.subprocess.Popen',return_value=process):
            manager.start(LoginRequest(provider='antigravity'),'.')
            self.assertEqual(manager.state(LoginRequest(provider='antigravity')).state,'running')
            self.assertEqual(manager.state(LoginRequest(provider='copilot')).state,'idle')
            process.poll.return_value=0
            self.assertIsNone(manager.state(LoginRequest(provider='antigravity')).authenticated)
            process.poll.return_value=1
            state=manager.state(LoginRequest(provider='antigravity'))
            self.assertEqual(state.state,'failed');self.assertFalse(state.authenticated)

    def test_missing_program_does_not_launch_or_report_authentication(self):
        manager=LoginManager()
        with patch('genesis.prompts.login.find_executable',return_value=None),patch('genesis.prompts.login.subprocess.Popen') as launch:
            for provider in ('codex','claude_agent','copilot','antigravity'):
                body=LoginRequest(provider=provider)
                with self.assertRaises(ProviderError):manager.start(body,'.')
                self.assertFalse(manager.state(body).authenticated)
            launch.assert_not_called()

    def test_model_list_failure_keeps_discovered_program_for_login(self):
        from genesis.prompts.catalog import CatalogService
        from genesis.prompts.contracts import CatalogRequest
        with TemporaryDirectory() as tmp,patch('genesis.prompts.catalog.find_executable',return_value=sys.executable),patch('genesis.prompts.catalog.CodexRPC',side_effect=ProviderError('미인증 모델 목록')),patch('genesis.prompts.catalog.subprocess.run',return_value=Mock(returncode=1)):
            catalog=CatalogService(tmp)
            for provider in ('codex','antigravity'):
                with self.subTest(provider=provider):
                    result=catalog.get(CatalogRequest(provider=provider,refresh=True))
                    self.assertEqual(result.detected_executable,sys.executable)
                    self.assertEqual(result.models,[])
                    self.assertTrue(result.error)

    def test_claude_agent_uses_saved_account_and_keeps_tools_disabled(self):
        cfg=ConnectionPublic(provider='claude_agent',model='sonnet',detected_executable=sys.executable)
        response=(b'{"type":"result","result":"ok","is_error":false}',b'',0)
        with patch.dict(os.environ,{'ANTHROPIC_API_KEY':'fixture-api-key','CLAUDE_CODE_OAUTH_TOKEN':'fixture-token'}),patch('genesis.prompts.providers.communicate_owned',return_value=response) as launch:
            self.assertEqual(invoke(cfg,None,'rules','message','.'),'ok')
            args=launch.call_args.args[0];env=launch.call_args.args[3]
            self.assertIn('--safe-mode',args);self.assertNotIn('--bare',args)
            self.assertEqual(args[args.index('--tools')+1],'')
            self.assertIn('mcp__*',args)
            self.assertNotIn('ANTHROPIC_API_KEY',env);self.assertNotIn('CLAUDE_CODE_OAUTH_TOKEN',env)
            self.assertEqual(os.environ['ANTHROPIC_API_KEY'],'fixture-api-key')

    def test_authentication_status_filters_private_details_and_api_auth(self):
        manager=LoginManager()
        with patch('genesis.prompts.login.find_executable',return_value=sys.executable),patch('genesis.prompts.login.subprocess.run') as run:
            run.return_value=Mock(returncode=0,stdout=json.dumps({'authMethod':'claude.ai','email':'private-fixture','accessToken':'private-token'}).encode())
            state=manager.state(LoginRequest(provider='claude_agent'))
            self.assertTrue(state.authenticated);self.assertNotIn('private',state.model_dump_json())
            run.return_value.stdout=b'{"authMethod":"api_key"}'
            self.assertFalse(manager.state(LoginRequest(provider='claude_agent')).authenticated)

    def test_login_does_not_switch_provider_or_erase_selections_and_invalidates_only_target(self):
        with TemporaryDirectory() as tmp:
            store=ConnectionStore(tmp)
            store.put(ConnectionInput(provider='claude_agent',model='opus',reasoning_effort='high'))
            store.status(True)
            store.put(ConnectionInput(provider='codex',model='sample',reasoning_effort='medium'))
            service=PromptService(store,Path(tmp)/'temp')
            with patch.object(service.login_manager,'start',return_value=Mock()):
                service.login(LoginRequest(provider='claude_agent'))
            self.assertEqual(store.get().provider,'codex')
            cfg=store.get('claude_agent')
            self.assertEqual((cfg.model,cfg.reasoning_effort,cfg.status),('opus','high','unchecked'))

    def test_http_login_does_not_need_model_and_api_provider_is_rejected(self):
        from fastapi.testclient import TestClient
        from genesis.api.app import create_app
        from genesis.prompts.contracts import LoginState
        with TemporaryDirectory() as tmp:
            app=create_app(Path(tmp),'fixture-session')
            with TestClient(app) as client,patch.object(app.state.prompts,'login',return_value=LoginState(provider='antigravity',state='running',message='인증 창')) as login:
                headers={'X-Genesis-Token':'fixture-session'}
                result=client.post('/prompt/connection/login',headers=headers,json={'provider':'antigravity'})
                self.assertEqual(result.status_code,200)
                self.assertEqual(login.call_args.args[0].provider,'antigravity')
                self.assertEqual(client.post('/prompt/connection/login',headers=headers,json={'provider':'openai','api_key':'private'}).status_code,422)
                self.assertFalse((Path(tmp)/'prompt-connection.json').exists())


if __name__=='__main__':unittest.main()

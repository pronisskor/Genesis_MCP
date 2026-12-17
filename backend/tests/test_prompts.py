import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from genesis.prompts.contracts import ConnectionInput, PromptRequest
from genesis.prompts.settings import ConnectionStore
from genesis.prompts.crypto import protect, unprotect
from genesis.prompts.providers import api_payload, parse_api, cli_request, parse_cli, ProviderError
from genesis.prompts.service import PromptService


class PromptTests(unittest.TestCase):
    def test_dpapi_and_write_only_settings_preserved_on_switch(self):
        with TemporaryDirectory() as tmp:
            store = ConnectionStore(Path(tmp))
            sentinel = 'test-credential-unique-not-a-real-api-key'
            public = store.put(ConnectionInput(mode='api', provider='openai', model='model-test', api_key=sentinel))
            self.assertTrue(public.has_key)
            self.assertNotIn(sentinel, public.model_dump_json())
            self.assertNotIn(sentinel, (Path(tmp)/'prompt-connection.json').read_text())
            self.assertEqual(ConnectionStore(Path(tmp)).key('openai'), sentinel)
            store.put(ConnectionInput(mode='agent', provider='codex', model=''))
            self.assertEqual(store.key('openai'), sentinel)
            self.assertEqual(unprotect(protect(sentinel)), sentinel)
            store.put(ConnectionInput(mode='api', provider='openai', model='model-test', clear_key=True))
            self.assertFalse(store.get().has_key)

    def test_official_api_payload_and_outputs(self):
        fixtures = {
            'openai': {'output':[{'content':[{'type':'output_text','text':'scene'}]}]},
            'claude': {'content':[{'type':'text','text':'scene'}]},
            'gemini': {'candidates':[{'content':{'parts':[{'text':'scene'}]}}]},
        }
        for provider, response in fixtures.items():
            with self.subTest(provider=provider):
                cfg = ConnectionInput(mode='api', provider=provider, model='model-test')
                url, headers, body = api_payload(cfg, 'secret', 'rules', 'intent')
                self.assertNotIn('secret', url)
                self.assertNotIn('secret', json.dumps(body))
                self.assertEqual(parse_api(provider, response), 'scene')
                self.assertTrue(headers)
                with self.assertRaises(ProviderError): parse_api(provider, {})

    def test_official_cli_stdin_json_and_errors(self):
        outputs = {
            'codex': {'type':'item.completed','item':{'type':'agent_message','text':'scene'}},
            'claude_agent': {'type':'result','result':'scene','is_error':False},
            'antigravity': {'event':'result','result':{'status':'SUCCESS','response':'scene'}},
            'copilot': {'type':'assistant.message','data':{'content':'scene'}},
        }
        user_prompt = 'USER_PROMPT_ONLY_7f3b with " & % and 한국어'
        for provider, event in outputs.items():
            cfg = ConnectionInput(mode='agent', provider=provider, model='model-test')
            args, stdin = cli_request(cfg, user_prompt)
            self.assertNotIn('USER_PROMPT_ONLY_7f3b', ' '.join(args))
            self.assertNotIn('한국어', ' '.join(args))
            if provider == 'antigravity':
                self.assertEqual(json.loads(stdin)['message']['content'], user_prompt)
            else:
                self.assertEqual(stdin, user_prompt)
            if provider == 'copilot':
                self.assertIn('--available-tools=report_intent', args)
                self.assertIn('--deny-tool=shell,write,read,url,memory', args)
            self.assertEqual(parse_cli(provider, json.dumps(event)), 'scene')
            with self.assertRaises(ProviderError): parse_cli(provider, '{}')
        args, _ = cli_request(ConnectionInput(mode='agent', provider='codex', model=''), 'x')
        self.assertIn('read-only', args); self.assertIn('--ignore-user-config', args)
        with self.assertRaises(ValueError): ConnectionInput(mode='api', provider='codex', model='x')

    def test_only_selected_connection_and_intent_guide_roles(self):
        with TemporaryDirectory() as tmp:
            store = ConnectionStore(Path(tmp))
            store.put(ConnectionInput(mode='agent', provider='codex', model=''))
            seen = []
            def invoke(cfg, key, system, text, folder, **kwargs):
                seen.append((cfg.provider, system, text))
                return 'GENESIS_OK' if text.startswith('Connection test.') else json.dumps({'prompt':'[ACTION] She says "안녕하세요".', 'negative_prompt':'identity drift'}, ensure_ascii=False)
            service = PromptService(store, Path(tmp)/'temp', invoke=invoke)
            result = service.write(PromptRequest(kind='video', description='여성 인사 "안녕하세요"', style='필름', duration_seconds=5, has_start_image=True, has_end_image=True))
            self.assertEqual(len(seen), 1); self.assertEqual(seen[0][0], 'codex')
            self.assertIn('안녕하세요', seen[0][2]); self.assertIn('필름', seen[0][2])
            self.assertIn('start+end', seen[0][2]); self.assertIn('not seen', seen[0][1])
            self.assertIn('ltx.io', result.sources[0]); self.assertEqual(result.provider, 'codex')
            self.assertEqual(result.negative_prompt, 'identity drift')
            self.assertEqual(store.get().status, 'unchecked')
            service.test()
            self.assertEqual(store.get().status, 'verified')
            self.assertFalse(list((Path(tmp)/'temp').iterdir()))

    def test_http_failure_hides_server_body_and_invalid_key_request(self):
        from urllib.error import HTTPError
        from genesis.prompts.providers import invoke
        from fastapi.testclient import TestClient
        from genesis.api.app import create_app
        cfg = ConnectionInput(mode='api', provider='openai', model='test')
        with patch('genesis.prompts.providers.urlopen', side_effect=HTTPError('https://api.openai.com',401,'server secret',None,None)):
            with self.assertRaises(ProviderError) as caught: invoke(cfg, 'secret', 'system', 'text', '.')
            self.assertNotIn('secret', str(caught.exception)); self.assertIn('401', str(caught.exception))
        with TemporaryDirectory() as tmp:
            app = create_app(Path(tmp), 'test')
            with TestClient(app) as client:
                response = client.put('/prompt/connection', headers={'X-Genesis-Token':'test'}, json={'mode':'api','provider':'codex','api_key':'secret'})
                self.assertEqual(response.status_code,422)
                self.assertNotIn('secret',response.text)

    def test_cli_launch_receives_only_stdin_and_owned_workdir(self):
        from genesis.prompts.providers import invoke, executable_command
        from genesis.prompts.contracts import ConnectionPublic
        import sys
        cfg = ConnectionPublic(provider='codex', model='fixture-model', detected_executable=sys.executable)
        response = (b'{"type":"item.completed","item":{"type":"agent_message","text":"scene"}}', b'', 0)
        with patch('genesis.prompts.providers.communicate_owned', return_value=response) as launch:
            self.assertEqual(invoke(cfg, None, 'system', 'user & %', '.'), 'scene')
            self.assertNotIn('user & %', ' '.join(launch.call_args.args[0]))
            self.assertIn('user & %', launch.call_args.args[1])
            self.assertEqual(launch.call_args.args[2], '.')
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'bad%launcher.cmd'; path.write_text('')
            with self.assertRaises(ProviderError): executable_command(path, [])

    def test_provider_failure_never_exposes_key_or_ready_status(self):
        with TemporaryDirectory() as tmp:
            store = ConnectionStore(Path(tmp))
            store.put(ConnectionInput(mode='api', provider='openai', model='test', api_key='secret-test'))
            def invoke(*args): raise RuntimeError('provider body secret-test')
            service = PromptService(store, Path(tmp)/'temp', invoke=invoke)
            with self.assertRaises(ProviderError) as caught: service.test()
            self.assertNotIn('secret-test', str(caught.exception))
            self.assertEqual(store.get().status, 'failed')

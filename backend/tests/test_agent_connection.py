import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from genesis.prompts.contracts import ConnectionInput
from genesis.prompts.settings import ConnectionStore


class AgentConnectionTests(unittest.TestCase):
    def test_desktop_install_is_found_without_path_and_explicit_invalid_path_stays_invalid(self):
        from genesis.prompts.discovery import find_executable
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root/'OpenAI/Codex/bin/version/codex.exe'
            exe.parent.mkdir(parents=True); exe.write_bytes(b'fixture')
            with patch.dict(os.environ, {'LOCALAPPDATA':tmp,'USERPROFILE':tmp}, clear=True), patch('shutil.which', return_value=None):
                self.assertEqual(Path(find_executable('codex')), exe)
                self.assertIsNone(find_executable('codex', str(root/'missing.exe')))

    def test_provider_configuration_roundtrip_and_reasoning_in_actual_command(self):
        from genesis.prompts.providers import cli_request, api_payload
        with TemporaryDirectory() as tmp:
            store = ConnectionStore(tmp)
            body = ConnectionInput(provider='codex', model='gpt-6-luna', reasoning_effort='high')
            store.put(body)
            store.put(ConnectionInput(mode='api',provider='openai',model='gpt-5.2',reasoning_effort='medium'))
            restored = store.get('codex')
            self.assertEqual((restored.model,restored.reasoning_effort),('gpt-6-luna','high'))
            args,_=cli_request(restored,'private prompt')
            self.assertIn('model_reasoning_effort="high"',args)
            self.assertEqual(args[args.index('--model')+1],'gpt-6-luna')
            self.assertEqual(api_payload(store.get(), 'not-real', 'sys','x')[2]['reasoning'], {'effort':'medium'})
            self.assertNotIn('private prompt',' '.join(args))

    def test_codex_catalog_uses_model_specific_levels_and_no_account_private_data(self):
        from genesis.prompts.catalog import codex_catalog
        fixture={'data':[{'model':'sample','displayName':'Sample','isDefault':True,
            'defaultReasoningEffort':'medium','supportedReasoningEfforts':[{'reasoningEffort':'low'},{'reasoningEffort':'medium'}]}], 'nextCursor':None}
        def rpc(method,params):
            self.assertEqual(method,'model/list'); return fixture
        models=codex_catalog(rpc)
        self.assertEqual(models[0].efforts,['low','medium'])
        self.assertEqual(models[0].default_effort,'medium')

    def test_empty_or_unsupported_reasoning_never_silently_uses_default(self):
        from genesis.prompts.catalog import validate_selection
        from genesis.prompts.contracts import ModelOption
        from genesis.prompts.providers import ProviderError
        models=[ModelOption(id='m',label='M',efforts=['low','medium'],default_effort='low')]
        with self.assertRaises(ProviderError):validate_selection(ConnectionInput(provider='codex',model='m',reasoning_effort='ultra'),models)
        with self.assertRaises(ProviderError):validate_selection(ConnectionInput(provider='codex',model='m'),models)

    def test_nonmatching_connection_test_is_failure(self):
        from genesis.prompts.service import PromptService
        from genesis.prompts.providers import ProviderError
        with TemporaryDirectory() as tmp:
            store=ConnectionStore(tmp);store.put(ConnectionInput(provider='codex',model='sample'))
            service=PromptService(store,Path(tmp)/'temp',invoke=lambda *a:'a random answer')
            with self.assertRaises(ProviderError):service.test()
            self.assertEqual(store.get().status,'failed')


if __name__=='__main__':unittest.main()

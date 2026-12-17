import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from genesis.contracts.requests import ImageRequest
from genesis.prompts.catalog import CatalogService, validate_selection
from genesis.prompts.contracts import ConnectionInput, CatalogRequest
from genesis.prompts.providers import ProviderError, cli_request, cli_failure


class AntigravitySizesTests(unittest.TestCase):
    def test_public_model_variants_offer_only_their_pinned_effort(self):
        from subprocess import CompletedProcess
        public=b'gemini-3.1-pro-low Gemini 3.1 Pro (Low)\ngemini-3.1-pro-high Gemini 3.1 Pro (High)\ngemini-3.8-flash-medium Gemini 3.8 Flash (Medium)\n'
        with TemporaryDirectory() as tmp, patch('genesis.prompts.catalog.find_executable',return_value='agy.exe'), patch('genesis.prompts.catalog.executable_command',return_value=['agy.exe','models']), patch('genesis.prompts.catalog.subprocess.run',return_value=CompletedProcess([],0,public,b'')):
            models=CatalogService(tmp).get(CatalogRequest(provider='antigravity')).models
            self.assertEqual([(m.efforts,m.default_effort) for m in models],[(['low'],'low'),(['high'],'high'),(['medium'],'medium')])
            with self.assertRaises(ProviderError):
                validate_selection(ConnectionInput(provider='antigravity',model=models[0].id,reasoning_effort='high'),models)

    def test_old_saved_conflict_is_rejected_at_invocation_boundary(self):
        cfg=ConnectionInput(provider='antigravity',model='gemini-3.1-pro-low',reasoning_effort='high')
        with self.assertRaisesRegex(ProviderError,'모델.*추론'):
            cli_request(cfg,'대화')

    def test_both_valid_selections_pin_the_requested_model_without_duplicate_effort(self):
        for effort in ('low','high'):
            cfg=ConnectionInput(provider='antigravity',model='gemini-3.1-pro-'+effort,reasoning_effort=effort)
            args,stdin=cli_request(cfg,'대화')
            self.assertEqual(args[args.index('--model')+1],cfg.model)
            self.assertNotIn('--effort',args)
            self.assertEqual(json.loads(stdin)['message']['content'],'대화')

    def test_conflict_error_does_not_claim_model_unavailable_or_leak_subprocess_text(self):
        message=cli_failure('antigravity',1,b'invalid model selection: --model gemini-3.1-pro-low conflicts with --effort=high SECRET')
        self.assertIn('추론',message)
        self.assertNotIn('사용할 수 없습니다',message)
        self.assertNotIn('SECRET',message)

    def test_custom_image_dimensions_are_preserved_and_invalid_sizes_rejected(self):
        req=ImageRequest(project_id='fixture',prompt='custom',width=1472,height=832)
        self.assertEqual((req.width,req.height),(1472,832))
        for width,height in [(1024,577),(255,512),(2064,1024)]:
            with self.assertRaises(ValueError): ImageRequest(project_id='fixture',prompt='invalid',width=width,height=height)


if __name__=='__main__': unittest.main()

import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from genesis.contracts.requests import VideoRequest
from genesis.video.service import VideoService
from ltx_py_engine.contracts.engine_adapter_types import EngineExecutionError


class FailedEngine:
    def __init__(self):self.cleaned=False
    def bind_request(self,request):return request
    def prepare(self,bound,workspace):return object()
    def run(self,prepared,emit,cancel):
        emit({'stage':'stage2','progress':.58})
        try:raise RuntimeError('DO_NOT_LOG_PRIVATE_PROMPT_OR_CREDENTIAL')
        except RuntimeError as cause:raise EngineExecutionError('RESOURCE_VRAM_OOM',stage='stage2') from cause
    def cleanup(self,prepared,outcome):self.cleaned=outcome['state']=='failed'


class FailureEvidence(unittest.TestCase):
    def test_original_chain_and_stage_survive_temporary_cleanup_without_private_text(self):
        temporary_root=Path(__file__).resolve().parents[2]/'workspace/verification/video-memory-comparison/cpu-temp'
        temporary_root.mkdir(parents=True,exist_ok=True)
        with TemporaryDirectory(dir=temporary_root) as folder:
            root=Path(folder);workspace=root/'temp'/('a'*32)
            workspace.mkdir(parents=True)
            engine=FailedEngine()
            request=VideoRequest(project_id='p',prompt='DO_NOT_LOG_PRIVATE_PROMPT_OR_CREDENTIAL')
            service=VideoService(model_root=root/'models',workspace=workspace)
            with patch('genesis.video.service.probe_video_models',return_value=SimpleNamespace(ready=True)),\
                 patch('genesis.video.service.build_video_engine',return_value=engine):
                with self.assertRaises(EngineExecutionError):service.generate(request,lambda event:None,lambda:False)
            self.assertTrue(engine.cleaned)
            shutil.rmtree(workspace)
            log=root/'logs'/'video-failures'/('a'*32+'.json')
            self.assertTrue(log.exists(),'failed task must preserve evidence outside its temporary directory')
            text=log.read_text(encoding='utf-8');record=json.loads(text)
            self.assertEqual(record['phase'],'stage2')
            self.assertEqual([item['type'] for item in record['exceptions']],['EngineExecutionError','RuntimeError'])
            self.assertNotIn('DO_NOT_LOG_PRIVATE_PROMPT_OR_CREDENTIAL',text)


if __name__=='__main__':unittest.main()

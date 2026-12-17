"""CPU assembly boundaries for the application-owned cache and kernel scope."""
from contextlib import contextmanager
from pathlib import Path
import unittest
from unittest.mock import patch

from genesis.video.factory import build_video_engine
from genesis.video.service import PromptCacheOwner
from ltx_py_engine.generation.ltx_common import LtxCommonEngine


class ApplicationCacheIntegrationTests(unittest.TestCase):
    def test_separate_factory_engines_share_only_the_injected_cpu_cache(self):
        owner=PromptCacheOwner()
        self.assertIsNone(owner._cache)
        first=build_video_engine(Path('unused-models'),prompt_cache=owner)
        second=build_video_engine(Path('unused-models'),prompt_cache=owner)
        left=first._strategies.strategies[0].runtime
        right=second._strategies.strategies[0].runtime
        self.assertIs(left.sampling._prompt_cache,right.sampling._prompt_cache)
        self.assertIsNot(left.memory_manager,right.memory_manager)
        self.assertFalse(left.sampling._owns_prompt_cache)
        with patch.object(left.memory_manager,'cleanup') as cleanup:
            left.shutdown()
            cleanup.assert_called_once()
        self.assertIs(owner.get_or_create(),right.sampling._prompt_cache)
        owner.clear()
        self.assertIsNone(owner._cache)

    def test_owned_kernel_encloses_attention_and_restores_on_success_and_original_error(self):
        for fail in (False,True):
            with self.subTest(fail=fail):
                order=[]
                cache=Path(__file__).resolve().parents[2]/'workspace/verification/generation-observability/TASK-02/integration-uncreated'
                state={'enabled':True,'candidate_calls':2,'native_calls':0,'first_error':None,
                       'first_launch_wall_seconds':{},'_cache':cache,'_stack':object()}
                @contextmanager
                def kernel_scope(path,*,enabled):
                    self.assertEqual(path,cache)
                    self.assertTrue(enabled)
                    order.append('kernel-enter')
                    try:yield state
                    finally:order.append('kernel-exit')
                @contextmanager
                def attention_scope():
                    order.append('attention-enter')
                    try:yield {'enabled':True}
                    finally:order.append('attention-exit')
                original=RuntimeError('owned original calculation failure')
                def calculate(*args,**kwargs):
                    order.append('calculate')
                    if fail:raise original
                    return 'owned-result'
                engine=build_video_engine(Path('unused-models'),kernel_cache_dir=cache)
                with patch('ltx_py_engine.generation.ltx_common.gguf_kernels.scoped_dequantization',kernel_scope), \
                     patch('genesis.video.factory._video_attention',attention_scope), \
                     patch.object(LtxCommonEngine,'run',calculate):
                    if fail:
                        with self.assertRaises(RuntimeError) as caught:engine.run(object())
                        self.assertIs(caught.exception,original)
                    else:self.assertEqual(engine.run(object()),'owned-result')
                self.assertEqual(order,['kernel-enter','attention-enter','calculate','attention-exit','kernel-exit'])
                self.assertEqual(set(engine.gguf_kernel_stats),{
                    'enabled','candidate_calls','native_calls','first_error','first_launch_wall_seconds'})
                self.assertFalse(cache.exists())


if __name__=='__main__':
    unittest.main()

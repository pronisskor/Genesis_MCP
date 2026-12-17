"""CPU-only projection ownership, invalidation and independent-copy regressions."""
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import torch
from ltx_py_engine.generation.ltx_common.gguf_prompt import EncodedPrompt, PromptProjectionCache
from ltx_py_engine.generation.ltx_common.gguf_sampling import Ltx8GbSamplingCoordinator
from ltx_py_engine.generation.ltx_common.runtime_cancellation import CancellationGuard, GenerationCancelled


def encoded():
    video = torch.arange(48, dtype=torch.float32).reshape(2, 8, 3).to(torch.bfloat16)
    return EncodedPrompt(
        prompt_embeds=video[1:, :4], negative_prompt_embeds=video[:1, :5],
        prompt_attention_mask=torch.ones(1, 4, dtype=torch.int64),
        negative_prompt_attention_mask=torch.ones(1, 5, dtype=torch.int64),
        connector_prompt_embeds=video,
        connector_audio_prompt_embeds=video.clone(),
        connector_attention_mask=torch.ones(2, 8, dtype=torch.int64),
    )


class PromptCacheTests(unittest.TestCase):
    def test_independent_cpu_copies_keep_exact_projection_and_batch_views(self):
        cache = PromptProjectionCache()
        source = encoded()
        self.assertTrue(cache.store(('same',), source))
        first = cache.get(('same',), device='cpu')
        self.assertTrue(torch.equal(first.connector_prompt_embeds, source.connector_prompt_embeds))
        self.assertEqual(first.prompt_embeds.shape, (1, 4, 3))
        self.assertEqual(first.negative_prompt_embeds.shape, (1, 5, 3))
        self.assertEqual(first.positive_connector_prompt_embeds.untyped_storage().data_ptr(),
                         first.connector_prompt_embeds.untyped_storage().data_ptr())
        first.connector_prompt_embeds.zero_()
        source.connector_audio_prompt_embeds.zero_()
        second = cache.get(('same',), device='cpu')
        self.assertGreater(second.connector_prompt_embeds.count_nonzero().item(), 0)
        self.assertGreater(second.connector_audio_prompt_embeds.count_nonzero().item(), 0)
        self.assertLessEqual(cache.stored_bytes, 64 * 1024 * 1024)
        self.assertTrue(all(v.device.type == 'cpu' for v in cache._values.values()))

    def test_key_miss_budget_invalid_and_interrupted_store_never_leave_partial_entry(self):
        cache = PromptProjectionCache()
        cache.store('old', encoded())
        self.assertIsNone(cache.get('changed', device='cpu'))
        self.assertEqual(cache.stored_bytes, 0)
        cache.store('old', encoded())
        original = torch.Tensor.to
        calls = []
        def interrupted(value, *args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError('owned test interrupted CPU copy')
            return original(value, *args, **kwargs)
        candidate = encoded()
        with patch.object(torch.Tensor, 'to', interrupted):
            with self.assertRaisesRegex(RuntimeError, 'interrupted CPU copy'):
                cache.store('new', candidate)
        self.assertIsNone(cache.get('new', device='cpu'))
        self.assertEqual(cache.stored_bytes, 0)
        self.assertFalse(PromptProjectionCache(budget_bytes=1).store('key', encoded()))
        invalid = encoded()
        invalid.connector_attention_mask = None
        self.assertFalse(cache.store('key', invalid))

    def test_injected_cache_survives_coordinator_release_and_private_cache_does_not(self):
        shared = PromptProjectionCache()
        shared.store('key', encoded())
        first = Ltx8GbSamplingCoordinator(components=None, memory_manager=None, device='cpu', prompt_cache=shared)
        first.clear_prompt_cache()
        second = Ltx8GbSamplingCoordinator(components=None, memory_manager=None, device='cpu', prompt_cache=shared)
        self.assertIsNotNone(second._prompt_cache.get('key', device='cpu'))
        private = Ltx8GbSamplingCoordinator(components=None, memory_manager=None, device='cpu')
        private._prompt_cache.store('key', encoded())
        private.clear_prompt_cache()
        self.assertIsNone(private._prompt_cache.get('key', device='cpu'))
        shared.clear()
        self.assertEqual(shared.stored_bytes, 0)

    def test_key_ignores_seed_frames_image_but_checks_prompts_assets_and_model_root(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            model = root/'model.gguf'
            config = root/'config.json'
            tokenizer = root/'tokenizer'
            tokenizer.mkdir()
            vocab = tokenizer/'vocab.json'
            for path in (model, config, vocab):
                path.write_text('{}', encoding='utf-8')
            assets = SimpleNamespace(required_paths=lambda:[config], processor_root=tokenizer, support_revision='locked')
            coordinator = Ltx8GbSamplingCoordinator(components=SimpleNamespace(assets=assets, _paths={'text':model}),
                                                     memory_manager=None, device='cpu')
            inputs = {'prompt':' a room ', 'negative_prompt':'bad', 'seed':188, 'num_frames':193}
            job = SimpleNamespace(request={'inputs':inputs})
            first = coordinator._prompt_cache_key(job)
            self.assertIsNotNone(first)
            inputs.update(seed=189, num_frames=25, start_image_path='different.png')
            self.assertEqual(first, coordinator._prompt_cache_key(job))
            for field in ('prompt', 'negative_prompt'):
                prior = inputs[field]
                inputs[field] = 'changed'
                self.assertNotEqual(first, coordinator._prompt_cache_key(job))
                inputs[field] = prior
            vocab.write_text('{"new":true}', encoding='utf-8')
            self.assertNotEqual(first, coordinator._prompt_cache_key(job))
            second = coordinator._prompt_cache_key(job)
            assets.support_revision = 'changed-revision'
            self.assertNotEqual(second, coordinator._prompt_cache_key(job))
            assets.support_revision = 'locked'
            model.write_text('{"different_model":true}', encoding='utf-8')
            self.assertNotEqual(second, coordinator._prompt_cache_key(job))
            model.unlink()
            self.assertIsNone(coordinator._prompt_cache_key(job))

    def test_cancel_after_projection_does_not_publish_cache_or_load_transformer(self):
        shared = PromptProjectionCache()
        coordinator = Ltx8GbSamplingCoordinator(components=SimpleNamespace(), memory_manager=None,
                                                 device='cpu', prompt_cache=shared)
        token = {}
        def project(*args):
            token['cancelled'] = True
            return encoded()
        job = SimpleNamespace(width=32,height=32,num_frames=1)
        with patch.object(coordinator, '_prompt_cache_key', return_value='key'), \
             patch.object(coordinator, '_encode_and_project_prompt', side_effect=project):
            with self.assertRaises(GenerationCancelled):
                coordinator._prompt_stage(job, CancellationGuard(cancel_token=token))
        self.assertEqual(shared.stored_bytes, 0)

    def test_two_jobs_same_prompt_use_projection_once_and_report_hit(self):
        shared = PromptProjectionCache()
        memory = SimpleNamespace(resource=lambda name:SimpleNamespace(get=lambda:object()))
        components = SimpleNamespace(build_pipeline=lambda **kwargs:kwargs, set_sampling_workload=lambda **kwargs:None)
        with patch.object(Ltx8GbSamplingCoordinator, '_prompt_cache_key', return_value='key'), \
             patch.object(Ltx8GbSamplingCoordinator, '_encode_and_project_prompt', side_effect=lambda *args:encoded()) as project:
            jobs=[]
            for seed in (188,189):
                coordinator = Ltx8GbSamplingCoordinator(components=components,memory_manager=memory,
                                                         device='cpu',prompt_cache=shared)
                job=SimpleNamespace(width=32,height=32,num_frames=1,conditioning=SimpleNamespace(mode='t2v'),seed=seed)
                coordinator._prompt_stage(job,CancellationGuard())
                jobs.append(job)
                coordinator.clear_prompt_cache()
            self.assertEqual(project.call_count,1)
            self.assertFalse(jobs[0].prompt_cache_metadata['hit'])
            self.assertTrue(jobs[1].prompt_cache_metadata['hit'])

    def test_app_creation_and_shared_cache_shutdown_are_cold_and_join_jobs_first(self):
        root=Path(__file__).resolve().parents[2]
        code="""import sys,tempfile,pathlib,asyncio
sys.path.insert(0,str(pathlib.Path('backend').resolve()))
from genesis.api.app import create_app
async def main():
 with tempfile.TemporaryDirectory() as folder:
  app=create_app(pathlib.Path(folder),'owned-test-token')
  assert 'torch' not in sys.modules
  order=[]
  app.state.jobs.shutdown=lambda:order.append('jobs')
  app.state.prompt_cache.clear=lambda:order.append('cache')
  async with app.router.lifespan_context(app): pass
  assert order==['jobs','cache'],order
  assert 'torch' not in sys.modules
asyncio.run(main())
"""
        result=subprocess.run([sys.executable,'-B','-c',code],cwd=root,capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_runtime_failure_and_cancel_invalidate_shared_entry_before_cleanup(self):
        from ltx_py_engine.generation.ltx_common.gguf_runtime import DiffusersLtx8GbRuntime
        for error in (RuntimeError('owned sampling failure'), GenerationCancelled('owned cancel')):
            with self.subTest(error=type(error).__name__):
                cache=PromptProjectionCache()
                cache.store('key',encoded())
                runtime=object.__new__(DiffusersLtx8GbRuntime)
                runtime._cancelled=set()
                def fail(*args):
                    raise error
                runtime.sampling=SimpleNamespace(generate=fail,invalidate_prompt_cache=cache.clear)
                cleanup_sizes=[]
                runtime.memory_manager=SimpleNamespace(cleanup=lambda:cleanup_sizes.append(cache.stored_bytes))
                job=SimpleNamespace(job_id='owned',conditioning_warnings=())
                with self.assertRaises(type(error)):
                    runtime._run_pipeline(job,lambda event:None,{})
                self.assertEqual(cleanup_sizes,[0])
                self.assertIsNone(cache.get('key',device='cpu'))

    def test_job_terminal_failures_clear_owner_including_post_generation_publication(self):
        from genesis.api.app import create_app
        from genesis.contracts.requests import GeneratedArtifact, VideoRequest
        for boundary in ('prepare', 'publish', 'timing', 'cancel_after_service'):
            with self.subTest(boundary=boundary), tempfile.TemporaryDirectory() as folder:
                app=create_app(Path(folder),'owned-test-token')
                project=app.state.projects.create('owned cache failure')
                jobs=app.state.jobs
                cleared=[]
                app.state.prompt_cache.clear=lambda:cleared.append(True)
                def generate(request,emit,cancelled,workspace):
                    if boundary=='prepare':
                        raise RuntimeError('owned prepare failure')
                    path=workspace/'owned.mp4'
                    path.write_bytes(b'owned fixture bytes; calculation mocked in CPU test')
                    if boundary=='cancel_after_service':
                        jobs.cancels[jobs.active_id].set()
                    return [GeneratedArtifact(path=path,media_type='video/mp4')]
                jobs.services['video']=generate
                def fail(*args,**kwargs):
                    raise RuntimeError('owned commit failure')
                if boundary=='publish':jobs.publisher=fail
                if boundary=='timing':jobs.timing_publisher=fail
                try:
                    job=jobs.submit('video',project.id,VideoRequest(project_id=project.id,prompt='owned'))
                    final=jobs.wait_terminal(job.id)
                    # wait_terminal observes the terminal event; joining also
                    # waits for the app-owned finally immediately after it.
                    jobs.shutdown()
                    self.assertEqual(final.state,'cancelled' if boundary=='cancel_after_service' else 'failed')
                    self.assertTrue(cleared)
                    self.assertEqual(app.state.projects.get(project.id).results,[])
                finally:
                    app.state.queue.shutdown()
                    jobs.shutdown()


if __name__=='__main__':
    unittest.main()

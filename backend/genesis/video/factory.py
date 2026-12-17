"""Assemble the effective existing Q4 calculation without Desktop services."""
from __future__ import annotations
from dataclasses import replace
from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path

# Configure only this backend process, before any generation imports. Explicit
# user allocator options take precedence; these options change host transfer
# preparation and do not set a GPU memory fraction or execution limit.
if not any(key in os.environ for key in ("PYTORCH_ALLOC_CONF", "PYTORCH_CUDA_ALLOC_CONF")):
    os.environ["PYTORCH_ALLOC_CONF"] = "pinned_use_cuda_host_register:True,pinned_num_register_threads:8"

RESOURCES = Path(__file__).resolve().parents[2] / "ltx_py_engine" / "resources"
Q4_ID = "model.00.ltx-2-3-22b-distilled-1-1-q4-k-m-gguf"
Q4_FILE = "LTX-2.3-22B-distilled-1.1-Q4_K_M.gguf"
Q4_SHA = "cfebeb7ac973230d61f6f51ba668c236587571461a4f57c72bb6d71ce1f75fbd"
# TASK-02 real Q4/Q6 FP16/BF16 exactness and representative FFN gate passed.
# This flag selects only the owned video scope; absent cache_dir stays native.
GGUF_KERNEL_ENABLED = True


def _attention_dispatch(original, sage, stats):
    """Keep SDPA semantics and use the installed Sage kernel where supported."""
    import torch
    def dispatch(query, key, value, attn_mask=None, dropout_p=0.0,
                 is_causal=False, scale=None, **kwargs):
        supported = (query.dim() == key.dim() == value.dim() == 4
                     and query.device.type == key.device.type == value.device.type == "cuda"
                     and query.device == key.device == value.device
                     and query.dtype == key.dtype == value.dtype
                     and query.dtype in (torch.float16, torch.bfloat16)
                     and query.shape[-1] == key.shape[-1] == value.shape[-1]
                     and query.shape[-1] in {64, 96, 128}
                     and dropout_p == 0.0
                     and not any(k != "enable_gqa" or v for k, v in kwargs.items()))
        # Connector registers replace padding. An exactly zero additive key
        # mask then has no effect. Keep every meaningful/unsupported mask and
        # the smaller audio queries on their original native path.
        zero_mask = False
        if supported and attn_mask is not None:
            supported = False
            if (not torch.is_grad_enabled() and not is_causal
                and query.shape[-1] == 128 and query.shape[-2] >= 1024
                and torch.is_tensor(attn_mask) and attn_mask.is_floating_point()
                and attn_mask.dtype in (torch.float32,query.dtype)
                and not attn_mask.requires_grad and attn_mask.device == query.device
                and 2 <= attn_mask.dim() <= 4 and attn_mask.shape[-2] == 1
                and attn_mask.shape[-1] == key.shape[-2]):
                shape=(1,)*(4-attn_mask.dim())+tuple(attn_mask.shape)
                if all(actual in (1,expected) for actual,expected in zip(shape[:2],query.shape[:2])):
                    zero_mask = torch.count_nonzero(attn_mask).item() == 0
                    supported = zero_mask
        first_kernel_error = None
        if supported:
            try:
                result = sage(query, key, value, tensor_layout="HND", is_causal=is_causal,
                              sm_scale=scale)
                stats["sage_calls"] += 1
                if zero_mask:stats['zero_mask_calls']=stats.get('zero_mask_calls',0)+1
                return result
            except torch.OutOfMemoryError:
                raise
            except Exception as error:
                first_kernel_error = error
                stats["kernel_failures"] += 1
                if stats["kernel_failures"] == 1:
                    logging.getLogger(__name__).warning("SageAttention kernel failed; using native SDPA", exc_info=True)
        stats["native_calls"] += 1
        try:
            return original(query, key, value, attn_mask=attn_mask, dropout_p=dropout_p,
                            is_causal=is_causal, scale=scale, **kwargs)
        except BaseException as error:
            if first_kernel_error is not None:
                raise error from first_kernel_error
            raise
    dispatch._genesis_sage_attention = True
    return dispatch


@contextmanager
def _video_attention():
    """Restore the source app's acceleration only during owned video work.

    The previous Desktop entry point installed Sage on SDPA. Genesis has its
    own entry point, so package presence alone does not enable the kernel.
    Imports stay lazy so home/health do not initialize Torch or CUDA.
    """
    import torch
    import torch.nn.functional as functional
    stats = {"enabled": False, "sage_calls": 0, "native_calls": 0, "kernel_failures": 0}
    original = functional.scaled_dot_product_attention
    patched = None
    try:
        if os.environ.get("USE_SAGE_ATTENTION", "1") == "1":
            try:
                from sageattention import sageattn
            except ImportError:
                logging.getLogger(__name__).warning("SageAttention unavailable; using native SDPA", exc_info=True)
            else:
                sage = torch.compiler.disable(recursive=True)(sageattn)
                patched = _attention_dispatch(original, sage, stats)
                functional.scaled_dot_product_attention = patched
                stats["enabled"] = True
        yield stats
    finally:
        if patched is not None:
            functional.scaled_dot_product_attention = original
        logging.getLogger(__name__).warning("GENESIS_ATTENTION %s", json.dumps(stats, sort_keys=True))


def baseline_bundle_spec() -> Ltx8GbBundleSpec:
    from ltx_py_engine.generation.ltx_common.gguf_models import Ltx8GbBundleSpec
    upstream = Ltx8GbBundleSpec.from_path(RESOURCES / "config/ltx-8gb-model-bundle.json")
    transformer = replace(upstream.components[0], component_id=Q4_ID, filename=Q4_FILE, sha256=Q4_SHA, precision="Q4_K_M")
    return replace(upstream, bundle_id="ltx23-22b-distilled-1.1-q4km-8gb-v1", gguf_file_type=15,
                   components=(transformer, *(c for c in upstream.components[1:] if c.role != "sulphur_lora")))


def baseline_model_lock() -> dict:
    lock = json.loads((RESOURCES / "manifests/ltx-8gb-model-lock.approved.json").read_text(encoding="utf-8"))
    components = []
    for item in lock["components"]:
        if "sulphur" in item["component_id"]:
            continue
        copied = dict(item)
        relative = Path(copied["relative_path"])
        if relative.is_absolute() or ".." in relative.parts or relative.parts[0] != "models":
            raise ValueError("unsafe model lock path")
        copied["relative_path"] = Path(*relative.parts[1:]).as_posix()
        if item["component_id"].startswith("model.00."):
            copied.update(component_id=Q4_ID, artifact_name=Q4_FILE, filename=Q4_FILE, sha256=Q4_SHA,
                          relative_path="unet/" + Q4_FILE,
                          download_url="https://huggingface.co/QuantStack/LTX-2.3-GGUF/resolve/main/LTX-2.3-distilled-1.1/" + Q4_FILE)
        elif item["component_id"].startswith("model.05."):
            copied["relative_path"] = "latent_upscale_models/ltx-2.3-spatial-upscaler-x2-1.1.safetensors"
        components.append(copied)
    return {**lock, "components": components}


def build_video_engine(model_root: Path, *, prompt_cache=None, kernel_cache_dir: Path | None = None) -> LtxCommonEngine:
    from ltx_py_engine.generation.ltx_common import (
        DiffusersLtx8GbRuntime, LocalMemoryProbe, Ltx8GbComponentFactory,
        Ltx8GbGgufExecutionStrategy, Ltx8GbMemoryManager, Ltx8GbMemoryPolicy,
        Ltx8GbModelBundle, Ltx8GbStageSchedule, LtxCommonEngine,
    )
    if callable(getattr(prompt_cache, 'get_or_create', None)):
        prompt_cache = prompt_cache.get_or_create()
    probe = LocalMemoryProbe()
    spec = baseline_bundle_spec()
    memory = Ltx8GbMemoryManager(policy=Ltx8GbMemoryPolicy(), probe=probe,
                               required_roles=tuple(c.role for c in spec.components),
                               schedule=Ltx8GbStageSchedule.default(include_sulphur_lora=False))
    bundle = Ltx8GbModelBundle(model_root, spec=spec, model_lock=baseline_model_lock())
    components = Ltx8GbComponentFactory(bundle=bundle, memory_manager=memory,
        runtime_config_path=RESOURCES / "config/ltx-8gb-runtime.json", shared_model_root=model_root)
    runtime = DiffusersLtx8GbRuntime(components=components, memory_manager=memory,
                                   input_resolver=lambda value: Path(value), prompt_cache=prompt_cache)
    # Genesis publishes final results only. Avoid decoding/encoding an unused
    # intermediate MP4 and displacing weights between the sampling stages.
    runtime.sampling.stage1_preview_enabled = False
    strategy = Ltx8GbGgufExecutionStrategy(bundle=bundle, memory_manager=memory, runtime=runtime)
    class VideoEngine(LtxCommonEngine):
        def run(self, *args, **kwargs):
            from ltx_py_engine.generation.ltx_common.gguf_kernels import scoped_dequantization
            kernel_stats = None
            try:
                with scoped_dequantization(kernel_cache_dir, enabled=GGUF_KERNEL_ENABLED) as kernel_stats, _video_attention() as stats:
                    self.gguf_kernel_stats = kernel_stats
                    self.attention_stats = stats
                    return super().run(*args, **kwargs)
            finally:
                if kernel_stats is not None:
                    public_stats = {key: kernel_stats[key] for key in (
                        'enabled', 'candidate_calls', 'native_calls', 'first_error', 'first_launch_wall_seconds',
                    ) if key in kernel_stats}
                    self.gguf_kernel_stats = public_stats
                    logging.getLogger(__name__).warning('GENESIS_GGUF_KERNEL %s', json.dumps(public_stats, sort_keys=True))
    return VideoEngine([strategy], memory_probe=probe)

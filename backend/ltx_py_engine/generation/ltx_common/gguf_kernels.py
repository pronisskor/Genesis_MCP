# SPDX-License-Identifier: Apache-2.0
# K-quant decoding and half rounding adapted from Diffusers 0.38.0:
# Copyright 2025 The HuggingFace Team and City96. All rights reserved.
# https://github.com/huggingface/diffusers/blob/v0.38.0/src/diffusers/quantizers/gguf/utils.py
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#     http://www.apache.org/licenses/LICENSE-2.0
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Optional, scoped K-quant dequantization. Importing this file loads no GPU code.

The original Diffusers FP16 rounding points are intentional. A fused FP32
formula can produce different BF16 weights. GEMM and offload hooks stay native.
"""
from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
import logging
import os
from pathlib import Path
import tempfile
import threading
import time
import traceback


_STATE = ContextVar('genesis_gguf_dequantization', default=None)
_SCOPE_LOCK = threading.RLock()
_KERNELS = None
_PROCESS_FAILURE = None


def _eligible(tensor, dtype):
    import torch
    # Check the device before consulting CUDA: CPU fallback never initializes it.
    return (getattr(tensor, 'is_cuda', False)
            and getattr(tensor, 'quant_type', None) in (12, 14)  # GGML Q4_K/Q6_K
            and tensor.dtype == torch.uint8 and tensor.ndim >= 2
            and tensor.is_contiguous() and tensor.numel() > 0
            and tensor.shape[-1] % (144 if tensor.quant_type == 12 else 210) == 0
            and dtype in (torch.float16, torch.bfloat16)
            and not tensor.requires_grad and not torch.is_grad_enabled())


def _load_kernels():
    global _KERNELS
    if _KERNELS is not None:
        return _KERNELS
    import triton
    import triton.language as tl

    @triton.jit
    def q4_kernel(packed, output, N: tl.constexpr, BLOCK: tl.constexpr):
        x = tl.program_id(0) * BLOCK + tl.arange(0, BLOCK)
        valid = x < N
        block, element = x // 256, x % 256
        base, group = block * 144, element // 32
        d_bits = tl.load(packed + base, valid, 0).to(tl.uint16)
        d_bits |= tl.load(packed + base + 1, valid, 0).to(tl.uint16) << 8
        m_bits = tl.load(packed + base + 2, valid, 0).to(tl.uint16)
        m_bits |= tl.load(packed + base + 3, valid, 0).to(tl.uint16) << 8
        d = d_bits.to(tl.float16, bitcast=True).to(tl.float32)
        dmin = m_bits.to(tl.float16, bitcast=True).to(tl.float32)
        low = tl.load(packed + base + 4 + group % 4, valid, 0).to(tl.int32)
        mid = tl.load(packed + base + 8 + group % 4, valid, 0).to(tl.int32)
        high = tl.load(packed + base + 12 + group % 4, valid, 0).to(tl.int32)
        scale = tl.where(group < 4, low & 63, (high & 15) | ((low >> 2) & 48))
        minimum = tl.where(group < 4, mid & 63, (high >> 4) | ((mid >> 2) & 48))
        qs = tl.load(packed + base + 16 + (group // 2) * 32 + element % 32, valid, 0).to(tl.int32)
        q = (qs >> ((group % 2) * 4)) & 15
        scaled = (d * scale.to(tl.float32)).to(tl.float16).to(tl.float32)
        offset = (dmin * minimum.to(tl.float32)).to(tl.float16).to(tl.float32)
        product = (scaled * q.to(tl.float32)).to(tl.float16).to(tl.float32)
        value = (product - offset).to(tl.float16)
        tl.store(output + x, value, valid)

    @triton.jit
    def q6_kernel(packed, output, N: tl.constexpr, BLOCK: tl.constexpr):
        x = tl.program_id(0) * BLOCK + tl.arange(0, BLOCK)
        valid = x < N
        block, element = x // 256, x % 256
        base, half = block * 210, element // 128
        subgroup, lane = (element % 128) // 32, element % 32
        low = tl.load(packed + base + half * 64 + (subgroup % 2) * 32 + lane, valid, 0).to(tl.int32)
        high = tl.load(packed + base + 128 + half * 32 + lane, valid, 0).to(tl.int32)
        q = ((low >> ((subgroup // 2) * 4)) & 15) | (((high >> (subgroup * 2)) & 3) << 4)
        q -= 32
        scale = tl.load(packed + base + 192 + element // 16, valid, 0).to(tl.int8).to(tl.float32)
        bits = tl.load(packed + base + 208, valid, 0).to(tl.uint16)
        bits |= tl.load(packed + base + 209, valid, 0).to(tl.uint16) << 8
        d = bits.to(tl.float16, bitcast=True).to(tl.float32)
        scaled = (d * scale).to(tl.float16).to(tl.float32)
        value = (scaled * q.to(tl.float32)).to(tl.float16)
        tl.store(output + x, value, valid)

    _KERNELS = {12: q4_kernel, 14: q6_kernel}
    return _KERNELS


def _launch(tensor, dtype, state):
    import torch
    import triton
    if not state['_knobs_active']:
        # Python overrides take precedence over environment in Triton 3.6.
        state['_stack'].enter_context(triton.knobs.cache.scope())
        triton.knobs.cache.dir = str(state['_cache'] / 'compiled')
        triton.knobs.cache.dump_dir = str(state['_cache'] / 'dump')
        triton.knobs.cache.override_dir = str(state['_cache'] / 'override')
        triton.knobs.cache.manager_class = None
        state['_knobs_active'] = True
    kernels = _load_kernels()
    kind = int(tensor.quant_type)
    packed = tensor.as_tensor() if hasattr(tensor, 'as_tensor') else tensor
    size = 144 if kind == 12 else 210
    shape = (*packed.shape[:-1], packed.shape[-1] // size * 256)
    output = torch.empty(shape, device=packed.device, dtype=dtype)
    with torch.cuda.device(packed.device):
        kernels[kind][(triton.cdiv(output.numel(), 1024),)](
            packed, output, output.numel(), BLOCK=1024, num_warps=4, enable_fp_fusion=False,
        )
    return output


def _attempt(tensor, dtype, state):
    global _PROCESS_FAILURE
    if state['first_error'] or _PROCESS_FAILURE or not _eligible(tensor, dtype):
        return None
    import torch
    started = time.perf_counter()
    try:
        value = _launch(tensor, dtype, state)
    except Exception as error:
        # A damaged CUDA context and memory exhaustion must follow normal job
        # failure/cleanup. Only an unavailable compiler/backend may fall back.
        message = str(error).lower()
        if (isinstance(error, (torch.OutOfMemoryError, MemoryError))
                or type(error).__name__ == 'EngineCancelled'
                or any(part in message for part in ('cuda error:', 'triton error [cuda]:',
                                                    'device-side', 'illegal memory',
                                                    'misaligned address', 'launch failure'))):
            raise
        state['first_error'] = _PROCESS_FAILURE = ''.join(traceback.format_exception(error))
        logging.getLogger(__name__).warning('GGUF Triton unavailable; using native dequantization', exc_info=True)
        return None
    state['candidate_calls'] += 1
    signature = f'{int(getattr(tensor, "quant_type", -1))}:{dtype}'
    if signature not in state['first_launch_wall_seconds']:
        state['first_launch_wall_seconds'][signature] = time.perf_counter() - started
    return value


def dequantize_for_compute(tensor, compute_dtype):
    """Return a candidate dense weight, or None to keep the existing FFN path.

    A successful BF16 result includes all original half rounding but avoids
    retaining an additional full FP16 weight before the final BF16 cast.
    """
    state = _STATE.get()
    if state is None:
        return None
    return _attempt(tensor, compute_dtype, state)


@contextmanager
def scoped_dequantization(cache_dir, *, enabled=False):
    """Opt in only during owned video work; restore global state on every exit.

    Disabled scopes and standalone callers without an owned cache are native.
    The process-wide function dispatches through ContextVar, so unrelated
    threads never select this candidate. Owned active scopes are serialized.
    """
    state = {'enabled': bool(enabled and cache_dir is not None), 'candidate_calls': 0,
             'native_calls': 0, 'first_error': _PROCESS_FAILURE,
             'first_launch_wall_seconds': {}}
    if not state['enabled']:
        token = _STATE.set(None)
        try:
            yield state
        finally:
            _STATE.reset(token)
        return
    try:
        cache = Path(cache_dir).resolve()
        temp = cache / 'tmp'
        temp.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        # Cache availability is optional. Do this before touching environment,
        # tempfile or Diffusers so a read-only/conflicting cache stays native.
        state['enabled'] = False
        state['first_error'] = ''.join(traceback.format_exception(error))
        logging.getLogger(__name__).warning('GGUF kernel cache unavailable; using native dequantization', exc_info=True)
        token = _STATE.set(None)
        try:
            yield state
        finally:
            _STATE.reset(token)
        return
    with _SCOPE_LOCK, ExitStack() as stack:
        values = {'TRITON_CACHE_DIR': str(cache / 'compiled'), 'TRITON_DUMP_DIR': str(cache / 'dump'),
                  'TRITON_OVERRIDE_DIR': str(cache / 'override'),
                  'TEMP': str(temp), 'TMP': str(temp), 'TMPDIR': str(temp)}
        prior = {key: os.environ.get(key) for key in values}
        prior_temp = tempfile.tempdir
        os.environ.update(values)
        tempfile.tempdir = str(temp)
        original = None
        token = None
        try:
            from diffusers.quantizers.gguf import utils
            original = utils.dequantize_gguf_tensor
            # In a nested owned scope bypass the outer wrapper for fallback.
            native = getattr(original, '_genesis_native_dequantize', original)
            state.update(_cache=cache, _stack=stack, _knobs_active=False)
            token = _STATE.set(state)
            def dispatch(tensor):
                active = _STATE.get()
                if active is not None:
                    import torch
                    candidate = _attempt(tensor, torch.float16, active)
                    if candidate is not None:
                        return candidate
                    active['native_calls'] += 1
                return native(tensor)
            dispatch._genesis_native_dequantize = native
            utils.dequantize_gguf_tensor = dispatch
            try:
                yield state
            finally:
                utils.dequantize_gguf_tensor = original
        finally:
            if token is not None:
                _STATE.reset(token)
            # Close knob scopes before restoring the environment captured before
            # Triton was imported. Its own scope captured our temporary values.
            stack.close()
            tempfile.tempdir = prior_temp
            for key, value in prior.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            for key in ('_cache', '_stack', '_knobs_active'):
                state.pop(key, None)

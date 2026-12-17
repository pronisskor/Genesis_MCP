"""Bound temporary token-wise FFN activations during high-resolution inference."""
from contextlib import contextmanager


@contextmanager
def bounded_video_feed_forward(transformer, *, token_chunk_size=512, check_cancel=None):
    """Keep token-independent FFN math/weights; bound its expanded GELU input.

    LTX2 has no public forward-chunking switch. Scope wrappers to the video
    FFNs of this owned transformer, preserving existing offload hooks and
    restoring forwards on failure/cancellation. Training uses the original.
    """
    import torch
    if token_chunk_size<1:
        raise ValueError('token_chunk_size must be positive')
    restored=[]

    def gguf_projection_pair(layer, hidden_states):
        net=getattr(layer,'net',None)
        if net is None or len(net)<3:
            return None
        projections=(getattr(net[0],'proj',None),net[2])
        if any(not hasattr(getattr(projection,'weight',None),'quant_type') for projection in projections):
            return None
        from diffusers.quantizers.gguf import utils as gguf_utils
        if (projections[0] is projections[1]
            or any(type(projection) is not gguf_utils.GGUFLinear
                   or not isinstance(projection.weight,gguf_utils.GGUFParameter)
                   for projection in projections)):
            return None
        first,last=projections
        if (first.in_features!=hidden_states.shape[-1]
            or first.out_features!=last.in_features
            or last.out_features!=hidden_states.shape[-1]):
            return None
        # Preserve the optional CUDA-kernel implementation instead of replacing
        # its numerical behavior with the native dequantization path.
        if gguf_utils.ops is not None and any(projection.weight.is_cuda for projection in projections):
            return None
        return projections,gguf_utils

    def wrap(original,layer):
        def forward(hidden_states,*args,**kwargs):
            if (torch.is_grad_enabled() or layer.training or hidden_states.ndim!=3
                or hidden_states.shape[1]<=token_chunk_size):
                return original(hidden_states,*args,**kwargs)
            pair=gguf_projection_pair(layer,hidden_states)
            if pair is None:
                parts=[]
                for chunk in hidden_states.split(token_chunk_size,dim=1):
                    if check_cancel is not None:check_cancel()
                    parts.append(original(chunk,*args,**kwargs))
                return torch.cat(parts,dim=1)

            projections,gguf_utils=pair
            cache={}
            projection_forwards=[]

            def cached_projection(projection):
                def project(inputs):
                    if projection not in cache:
                        # Same native math as Diffusers 0.38 GGUFLinear;
                        # HuggingFace Team and City96, Apache-2.0:
                        # https://github.com/huggingface/diffusers/blob/v0.38.0/src/diffusers/quantizers/gguf/utils.py
                        # Only these two dequantized weights live across chunks.
                        from .gguf_kernels import dequantize_for_compute
                        weight=dequantize_for_compute(projection.weight,projection.compute_dtype)
                        if weight is None:
                            weight=gguf_utils.dequantize_gguf_tensor(projection.weight).to(projection.compute_dtype)
                        cache[projection]=(
                            weight,
                            projection.bias.to(projection.compute_dtype) if projection.bias is not None else None,
                        )
                    return torch.nn.functional.linear(inputs,*cache[projection])
                return project

            try:
                for projection in projections:
                    existed='forward' in projection.__dict__
                    prior=projection.__dict__.get('forward')
                    projection_forwards.append((projection,prior,existed))
                    projection.forward=cached_projection(projection)
                output=None
                start=0
                for chunk in hidden_states.split(token_chunk_size,dim=1):
                    if check_cancel is not None:check_cancel()
                    result=original(chunk,*args,**kwargs)
                    if output is None:
                        output=torch.empty_like(hidden_states,dtype=result.dtype,device=result.device)
                    end=start+chunk.shape[1]
                    output[:,start:end].copy_(result)
                    start=end
                return output
            finally:
                cache.clear()
                for projection,prior,existed in reversed(projection_forwards):
                    if existed:projection.forward=prior
                    else:del projection.forward
        return forward

    try:
        for block in getattr(transformer,'transformer_blocks',()):
            layer=getattr(block,'ff',None)
            if layer is None:continue
            existed='forward' in layer.__dict__
            prior=layer.__dict__.get('forward')
            original=layer.forward
            restored.append((layer,prior,existed))
            layer.forward=wrap(original,layer)
        yield
    finally:
        for layer,prior,existed in reversed(restored):
            if existed:layer.forward=prior
            else:del layer.forward

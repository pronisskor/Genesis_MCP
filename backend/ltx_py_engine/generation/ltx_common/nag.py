from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator


def normalized_attention_guidance(
    positive: Any,
    negative: Any,
    *,
    scale: float,
    alpha: float,
    tau: float,
    inplace: bool = False,
) -> Any:
    """Apply the normalized-attention-guidance blend used by the locked 8GB workflow."""
    import torch

    if scale <= 0.0:
        raise ValueError("NAG scale must be positive")
    if not 0.0 <= alpha <= 1.0:
        raise ValueError("NAG alpha must be from 0 to 1")
    if tau <= 0.0:
        raise ValueError("NAG tau must be positive")

    if inplace:
        guided = negative.mul_(scale - 1.0).neg_().add_(positive, alpha=scale)
    else:
        guided = positive * scale - negative * (scale - 1.0)

    positive_norm = torch.norm(positive, p=1, dim=-1, keepdim=True)
    guided_norm = torch.norm(guided, p=1, dim=-1, keepdim=True)
    ratio = guided_norm / positive_norm
    torch.nan_to_num_(ratio, nan=10.0)
    adjustment = (positive_norm * tau) / (guided_norm + 1e-7)
    factor = torch.where(ratio > tau, adjustment, torch.ones_like(adjustment))
    clipped = guided.mul_(factor) if inplace else guided * factor
    return clipped.mul_(alpha).add_(positive, alpha=1.0 - alpha) if inplace else clipped * alpha + positive * (1.0 - alpha)


@dataclass(slots=True)
class _NagProcessor:
    delegate: Any
    negative_hidden_states: Any
    negative_attention_mask: Any | None
    scale: float
    alpha: float
    tau: float
    inplace: bool

    def __call__(
        self,
        attn: Any,
        hidden_states: Any,
        encoder_hidden_states: Any | None = None,
        attention_mask: Any | None = None,
        query_rotary_emb: Any | None = None,
        key_rotary_emb: Any | None = None,
        **_kwargs: Any,
    ) -> Any:
        import torch
        from diffusers.models.attention_dispatch import dispatch_attention_fn
        from diffusers.models.transformers.transformer_ltx2 import apply_interleaved_rotary_emb, apply_split_rotary_emb

        if encoder_hidden_states is None:
            encoder_hidden_states = hidden_states
        batch_size, sequence_length, _ = encoder_hidden_states.shape
        positive_mask = attention_mask
        if positive_mask is not None:
            positive_mask = attn.prepare_attention_mask(positive_mask, sequence_length, batch_size)
            positive_mask = positive_mask.view(batch_size, attn.heads, -1, positive_mask.shape[-1])

        gate_logits = attn.to_gate_logits(hidden_states) if attn.to_gate_logits is not None else None
        query = attn.norm_q(attn.to_q(hidden_states))
        positive_key = attn.norm_k(attn.to_k(encoder_hidden_states))
        positive_value = attn.to_v(encoder_hidden_states)
        negative_key = attn.norm_k(attn.to_k(self.negative_hidden_states))
        negative_value = attn.to_v(self.negative_hidden_states)

        if query_rotary_emb is not None:
            if attn.rope_type == "interleaved":
                query = apply_interleaved_rotary_emb(query, query_rotary_emb)
                key_rotary = key_rotary_emb if key_rotary_emb is not None else query_rotary_emb
                positive_key = apply_interleaved_rotary_emb(positive_key, key_rotary)
                negative_key = apply_interleaved_rotary_emb(negative_key, key_rotary)
            elif attn.rope_type == "split":
                query = apply_split_rotary_emb(query, query_rotary_emb)
                key_rotary = key_rotary_emb if key_rotary_emb is not None else query_rotary_emb
                positive_key = apply_split_rotary_emb(positive_key, key_rotary)
                negative_key = apply_split_rotary_emb(negative_key, key_rotary)

        query = query.unflatten(2, (attn.heads, -1))
        positive_key = positive_key.unflatten(2, (attn.heads, -1))
        positive_value = positive_value.unflatten(2, (attn.heads, -1))
        negative_key = negative_key.unflatten(2, (attn.heads, -1))
        negative_value = negative_value.unflatten(2, (attn.heads, -1))
        backend = getattr(self.delegate, "_attention_backend", None)
        parallel = getattr(self.delegate, "_parallel_config", None)

        positive = dispatch_attention_fn(
            query, positive_key, positive_value, attn_mask=positive_mask, dropout_p=0.0, is_causal=False,
            backend=backend, parallel_config=parallel,
        ).flatten(2, 3).to(query.dtype)
        # The locked KJ NAG path intentionally does not apply the real prompt mask to the NAG context.
        negative = dispatch_attention_fn(
            query, negative_key, negative_value, attn_mask=None, dropout_p=0.0, is_causal=False,
            backend=backend, parallel_config=parallel,
        ).flatten(2, 3).to(query.dtype)
        guided = normalized_attention_guidance(
            positive, negative, scale=self.scale, alpha=self.alpha, tau=self.tau, inplace=self.inplace
        )

        if gate_logits is not None:
            guided = guided.unflatten(2, (attn.heads, -1))
            guided = guided * (2.0 * torch.sigmoid(gate_logits)).unsqueeze(-1)
            guided = guided.flatten(2, 3)
        guided = attn.to_out[0](guided)
        guided = attn.to_out[1](guided)
        return guided


@contextmanager
def ltx2_nag_context(
    transformer: Any,
    *,
    negative_video_context: Any,
    negative_audio_context: Any,
    negative_attention_mask: Any | None,
    scale: float,
    alpha: float,
    tau: float,
    inplace: bool,
) -> Iterator[None]:
    """Temporarily apply NAG to LTX2 video/audio text cross-attention blocks."""
    blocks = getattr(transformer, "transformer_blocks", None)
    if blocks is None:
        raise RuntimeError("LTX2 transformer does not expose text cross-attention blocks")

    restored: list[tuple[Any, Any]] = []
    try:
        count = 0
        for block in blocks:
            for attribute, negative_context in (
                ("attn2", negative_video_context),
                ("audio_attn2", negative_audio_context),
            ):
                attention = getattr(block, attribute, None)
                if attention is None:
                    continue
                original = getattr(attention, "processor", None)
                if original is None:
                    raise RuntimeError("LTX2 cross-attention processor is unavailable")
                wrapped = _NagProcessor(
                    delegate=original,
                    negative_hidden_states=negative_context,
                    negative_attention_mask=negative_attention_mask,
                    scale=scale,
                    alpha=alpha,
                    tau=tau,
                    inplace=inplace,
                )
                setter = getattr(attention, "set_processor", None)
                if callable(setter):
                    setter(wrapped)
                else:
                    attention.processor = wrapped
                restored.append((attention, original))
                count += 1
        if count == 0:
            raise RuntimeError("LTX2 NAG could not find text cross-attention processors")
        yield
    finally:
        for attention, original in reversed(restored):
            setter = getattr(attention, "set_processor", None)
            if callable(setter):
                setter(original)
            else:
                attention.processor = original


__all__ = ["ltx2_nag_context", "normalized_attention_guidance"]

# Copyright 2025 The Lightricks team and The HuggingFace Team.
# All rights reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
# Adapted from the installed Diffusers 0.38.0 LTX2VideoTransformerBlock.forward,
# official source commit 275869dcae4ebcfee6a80253fdabc56033335020.
# Changes: phase-local video modulation, frame-wise broadcasting, and early
# release of finished temporaries. Original audio computation is preserved.
# https://github.com/huggingface/diffusers/blob/275869dcae4ebcfee6a80253fdabc56033335020/src/diffusers/models/transformers/transformer_ltx2.py

from __future__ import annotations
from contextlib import contextmanager
from functools import wraps

from .frame_memory import frame_gate, frame_modulate


def selected_mod_params(table, temb, batch_size, indices):
    values=temb.reshape(batch_size,temb.shape[1],table.shape[0],-1)
    return tuple(table[index][None,None].to(temb.device)+values[:,:,index] for index in indices)


def install_bounded_blocks(transformer):
    from diffusers.models.transformers.transformer_ltx2 import LTX2VideoTransformerBlock
    for block in getattr(transformer,'transformer_blocks',()):
        if not isinstance(block,LTX2VideoTransformerBlock) or getattr(block,'_genesis_memory_forward_installed',False):continue
        original=block.forward
        def make_forward(block,original):
            @wraps(original)
            def forward(*args,**kwargs):
                import torch
                if getattr(block,'_genesis_bounded_activations',False) and not torch.is_grad_enabled() and not block.training:
                    return memory_bounded_forward(block,*args,**kwargs)
                return original(*args,**kwargs)
            return forward
        # Install before group-offload captures forward, preserving its hooks.
        block.forward=make_forward(block,original)
        block._genesis_memory_forward_installed=True


@contextmanager
def bounded_block_activations(transformer):
    restored=[]
    try:
        for block in getattr(transformer,'transformer_blocks',()):
            if not getattr(block,'_genesis_memory_forward_installed',False):continue
            previous=getattr(block,'_genesis_bounded_activations',False)
            restored.append((block,previous));block._genesis_bounded_activations=True
        yield
    finally:
        for block,previous in restored:block._genesis_bounded_activations=previous


def memory_bounded_forward(
    self,
    hidden_states: torch.Tensor,
    audio_hidden_states: torch.Tensor,
    encoder_hidden_states: torch.Tensor,
    audio_encoder_hidden_states: torch.Tensor,
    temb: torch.Tensor,
    temb_audio: torch.Tensor,
    temb_ca_scale_shift: torch.Tensor,
    temb_ca_audio_scale_shift: torch.Tensor,
    temb_ca_gate: torch.Tensor,
    temb_ca_audio_gate: torch.Tensor,
    temb_prompt: torch.Tensor | None = None,
    temb_prompt_audio: torch.Tensor | None = None,
    video_rotary_emb: tuple[torch.Tensor, torch.Tensor] | None = None,
    audio_rotary_emb: tuple[torch.Tensor, torch.Tensor] | None = None,
    ca_video_rotary_emb: tuple[torch.Tensor, torch.Tensor] | None = None,
    ca_audio_rotary_emb: tuple[torch.Tensor, torch.Tensor] | None = None,
    encoder_attention_mask: torch.Tensor | None = None,
    audio_encoder_attention_mask: torch.Tensor | None = None,
    self_attention_mask: torch.Tensor | None = None,
    audio_self_attention_mask: torch.Tensor | None = None,
    a2v_cross_attention_mask: torch.Tensor | None = None,
    v2a_cross_attention_mask: torch.Tensor | None = None,
    use_a2v_cross_attention: bool = True,
    use_v2a_cross_attention: bool = True,
    perturbation_mask: torch.Tensor | None = None,
    all_perturbed: bool | None = None,
) -> torch.Tensor:
    batch_size = hidden_states.size(0)

    # 1. Video and Audio Self-Attention
    # 1.1. Video Self-Attention
    shift_msa, scale_msa, gate_msa = selected_mod_params(self.scale_shift_table, temb, batch_size, (0, 1, 2))

    norm_hidden_states = self.norm1(hidden_states)
    norm_hidden_states = frame_modulate(norm_hidden_states, scale_msa, shift_msa)

    video_self_attn_args = {
        "hidden_states": norm_hidden_states,
        "encoder_hidden_states": None,
        "query_rotary_emb": video_rotary_emb,
        "attention_mask": self_attention_mask,
    }
    if self.perturbed_attn:
        video_self_attn_args["perturbation_mask"] = perturbation_mask
        video_self_attn_args["all_perturbed"] = all_perturbed

    attn_hidden_states = self.attn1(**video_self_attn_args)
    hidden_states = hidden_states + frame_gate(attn_hidden_states, gate_msa)
    del shift_msa, scale_msa, gate_msa, norm_hidden_states, attn_hidden_states, video_self_attn_args

    # 1.2. Audio Self-Attention
    audio_ada_params = self.get_mod_params(self.audio_scale_shift_table, temb_audio, batch_size)
    audio_shift_msa, audio_scale_msa, audio_gate_msa, audio_shift_mlp, audio_scale_mlp, audio_gate_mlp = (
        audio_ada_params[:6]
    )
    if self.audio_cross_attn_adaln:
        audio_shift_text_q, audio_scale_text_q, audio_gate_text_q = audio_ada_params[6:9]

    norm_audio_hidden_states = self.audio_norm1(audio_hidden_states)
    norm_audio_hidden_states = norm_audio_hidden_states * (1 + audio_scale_msa) + audio_shift_msa

    audio_self_attn_args = {
        "hidden_states": norm_audio_hidden_states,
        "encoder_hidden_states": None,
        "query_rotary_emb": audio_rotary_emb,
        "attention_mask": audio_self_attention_mask,
    }
    if self.perturbed_attn:
        audio_self_attn_args["perturbation_mask"] = perturbation_mask
        audio_self_attn_args["all_perturbed"] = all_perturbed

    attn_audio_hidden_states = self.audio_attn1(**audio_self_attn_args)
    audio_hidden_states = audio_hidden_states + attn_audio_hidden_states * audio_gate_msa
    del norm_audio_hidden_states, attn_audio_hidden_states, audio_self_attn_args

    # 2. Video and Audio Cross-Attention with the text embeddings (Q: Video or Audio; K,V: Text)
    if self.cross_attn_adaln:
        video_prompt_ada_params = self.get_mod_params(self.prompt_scale_shift_table, temb_prompt, batch_size)
        shift_text_kv, scale_text_kv = video_prompt_ada_params

        audio_prompt_ada_params = self.get_mod_params(
            self.audio_prompt_scale_shift_table, temb_prompt_audio, batch_size
        )
        audio_shift_text_kv, audio_scale_text_kv = audio_prompt_ada_params

    # 2.1. Video-Text Cross-Attention (Q: Video; K,V: Text)
    if self.video_cross_attn_adaln:
        shift_text_q, scale_text_q, gate_text_q = selected_mod_params(self.scale_shift_table, temb, batch_size, (6, 7, 8))
    norm_hidden_states = self.norm2(hidden_states)
    if self.video_cross_attn_adaln:
        norm_hidden_states = frame_modulate(norm_hidden_states, scale_text_q, shift_text_q)
    if self.cross_attn_adaln:
        encoder_hidden_states = encoder_hidden_states * (1 + scale_text_kv) + shift_text_kv

    attn_hidden_states = self.attn2(
        norm_hidden_states,
        encoder_hidden_states=encoder_hidden_states,
        query_rotary_emb=None,
        attention_mask=encoder_attention_mask,
    )
    if self.video_cross_attn_adaln:
        attn_hidden_states = frame_gate(attn_hidden_states, gate_text_q)
    hidden_states = hidden_states + attn_hidden_states
    del norm_hidden_states, attn_hidden_states
    if self.video_cross_attn_adaln:
        del shift_text_q, scale_text_q, gate_text_q

    # 2.2. Audio-Text Cross-Attention
    norm_audio_hidden_states = self.audio_norm2(audio_hidden_states)
    if self.audio_cross_attn_adaln:
        norm_audio_hidden_states = norm_audio_hidden_states * (1 + audio_scale_text_q) + audio_shift_text_q
    if self.cross_attn_adaln:
        audio_encoder_hidden_states = audio_encoder_hidden_states * (1 + audio_scale_text_kv) + audio_shift_text_kv

    attn_audio_hidden_states = self.audio_attn2(
        norm_audio_hidden_states,
        encoder_hidden_states=audio_encoder_hidden_states,
        query_rotary_emb=None,
        attention_mask=audio_encoder_attention_mask,
    )
    if self.audio_cross_attn_adaln:
        attn_audio_hidden_states = attn_audio_hidden_states * audio_gate_text_q
    audio_hidden_states = audio_hidden_states + attn_audio_hidden_states
    del norm_audio_hidden_states, attn_audio_hidden_states

    # 3. Audio-to-Video (a2v) and Video-to-Audio (v2a) Cross-Attention
    if use_a2v_cross_attention or use_v2a_cross_attention:
        norm_hidden_states = self.audio_to_video_norm(hidden_states)
        norm_audio_hidden_states = self.video_to_audio_norm(audio_hidden_states)

        # 3.1. Combine global and per-layer cross attention modulation parameters
        # Video
        video_per_layer_ca_scale_shift = self.video_a2v_cross_attn_scale_shift_table[:4, :]
        video_per_layer_ca_gate = self.video_a2v_cross_attn_scale_shift_table[4:, :]

        video_ca_ada_params = self.get_mod_params(video_per_layer_ca_scale_shift, temb_ca_scale_shift, batch_size)
        video_ca_gate_param = self.get_mod_params(video_per_layer_ca_gate, temb_ca_gate, batch_size)

        video_a2v_ca_scale, video_a2v_ca_shift, video_v2a_ca_scale, video_v2a_ca_shift = video_ca_ada_params
        a2v_gate = video_ca_gate_param[0].squeeze(2)

        # Audio
        audio_per_layer_ca_scale_shift = self.audio_a2v_cross_attn_scale_shift_table[:4, :]
        audio_per_layer_ca_gate = self.audio_a2v_cross_attn_scale_shift_table[4:, :]

        audio_ca_ada_params = self.get_mod_params(
            audio_per_layer_ca_scale_shift, temb_ca_audio_scale_shift, batch_size
        )
        audio_ca_gate_param = self.get_mod_params(audio_per_layer_ca_gate, temb_ca_audio_gate, batch_size)

        audio_a2v_ca_scale, audio_a2v_ca_shift, audio_v2a_ca_scale, audio_v2a_ca_shift = audio_ca_ada_params
        v2a_gate = audio_ca_gate_param[0].squeeze(2)

        # 3.2. Audio-to-Video Cross Attention: Q: Video; K,V: Audio
        if use_a2v_cross_attention:
            mod_norm_hidden_states = frame_modulate(
                norm_hidden_states, video_a2v_ca_scale.squeeze(2), video_a2v_ca_shift.squeeze(2)
            )
            mod_norm_audio_hidden_states = norm_audio_hidden_states * (
                1 + audio_a2v_ca_scale.squeeze(2)
            ) + audio_a2v_ca_shift.squeeze(2)

            a2v_attn_hidden_states = self.audio_to_video_attn(
                mod_norm_hidden_states,
                encoder_hidden_states=mod_norm_audio_hidden_states,
                query_rotary_emb=ca_video_rotary_emb,
                key_rotary_emb=ca_audio_rotary_emb,
                attention_mask=a2v_cross_attention_mask,
            )

            hidden_states = hidden_states + frame_gate(a2v_attn_hidden_states, a2v_gate, gate_first=True)

        # 3.3. Video-to-Audio Cross Attention: Q: Audio; K,V: Video
        if use_v2a_cross_attention:
            mod_norm_hidden_states = frame_modulate(
                norm_hidden_states, video_v2a_ca_scale.squeeze(2), video_v2a_ca_shift.squeeze(2)
            )
            mod_norm_audio_hidden_states = norm_audio_hidden_states * (
                1 + audio_v2a_ca_scale.squeeze(2)
            ) + audio_v2a_ca_shift.squeeze(2)

            v2a_attn_hidden_states = self.video_to_audio_attn(
                mod_norm_audio_hidden_states,
                encoder_hidden_states=mod_norm_hidden_states,
                query_rotary_emb=ca_audio_rotary_emb,
                key_rotary_emb=ca_video_rotary_emb,
                attention_mask=v2a_cross_attention_mask,
            )

            audio_hidden_states = audio_hidden_states + v2a_gate * v2a_attn_hidden_states

    if use_a2v_cross_attention or use_v2a_cross_attention:
        del norm_hidden_states, norm_audio_hidden_states, mod_norm_hidden_states, mod_norm_audio_hidden_states
        del video_ca_ada_params, video_ca_gate_param, audio_ca_ada_params, audio_ca_gate_param
        del video_a2v_ca_scale, video_a2v_ca_shift, video_v2a_ca_scale, video_v2a_ca_shift, a2v_gate
        del audio_a2v_ca_scale, audio_a2v_ca_shift, audio_v2a_ca_scale, audio_v2a_ca_shift, v2a_gate
        if use_a2v_cross_attention:
            del a2v_attn_hidden_states
        if use_v2a_cross_attention:
            del v2a_attn_hidden_states

    # 4. Feedforward
    shift_mlp, scale_mlp, gate_mlp = selected_mod_params(self.scale_shift_table, temb, batch_size, (3, 4, 5))
    norm_hidden_states = frame_modulate(self.norm3(hidden_states), scale_mlp, shift_mlp)
    ff_output = self.ff(norm_hidden_states)
    hidden_states = hidden_states + frame_gate(ff_output, gate_mlp)
    del norm_hidden_states, ff_output, shift_mlp, scale_mlp, gate_mlp

    norm_audio_hidden_states = self.audio_norm3(audio_hidden_states) * (1 + audio_scale_mlp) + audio_shift_mlp
    audio_ff_output = self.audio_ff(norm_audio_hidden_states)
    audio_hidden_states = audio_hidden_states + audio_ff_output * audio_gate_mlp

    return hidden_states, audio_hidden_states

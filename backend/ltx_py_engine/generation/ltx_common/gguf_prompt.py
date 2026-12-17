from __future__ import annotations

from dataclasses import dataclass
from threading import RLock
from typing import Any


@dataclass(slots=True)
class EncodedPrompt:
    prompt_embeds: Any
    prompt_attention_mask: Any
    negative_prompt_embeds: Any
    negative_prompt_attention_mask: Any
    connector_prompt_embeds: Any | None = None
    connector_audio_prompt_embeds: Any | None = None
    connector_attention_mask: Any | None = None
    negative_connector_prompt_embeds: Any | None = None
    negative_connector_audio_prompt_embeds: Any | None = None
    negative_connector_attention_mask: Any | None = None
    positive_connector_prompt_embeds: Any | None = None
    positive_connector_audio_prompt_embeds: Any | None = None
    positive_connector_attention_mask: Any | None = None
    padding_side: str = "left"


class PrecomputedConnectors:
    def __init__(self, encoded: EncodedPrompt) -> None:
        if encoded.connector_prompt_embeds is None or encoded.connector_audio_prompt_embeds is None:
            raise RuntimeError("text projection has not been computed")
        self.encoded = encoded

    def __call__(self, prompt_embeds: Any, _attention_mask: Any, *, padding_side: str = "left") -> tuple[Any, Any, Any]:
        if padding_side != self.encoded.padding_side:
            raise RuntimeError("prompt padding changed after the locked text projection was released")
        batch = int(getattr(prompt_embeds, "shape", (0,))[0])
        if batch == 1:
            return (
                self.encoded.positive_connector_prompt_embeds,
                self.encoded.positive_connector_audio_prompt_embeds,
                self.encoded.positive_connector_attention_mask,
            )
        if batch == 2:
            return (
                self.encoded.connector_prompt_embeds,
                self.encoded.connector_audio_prompt_embeds,
                self.encoded.connector_attention_mask,
            )
        raise RuntimeError("prompt batch changed after the locked text projection was released")

    def to(self, device: str) -> "PrecomputedConnectors":
        for name in (
            "connector_prompt_embeds",
            "connector_audio_prompt_embeds",
            "connector_attention_mask",
            "negative_connector_prompt_embeds",
            "negative_connector_audio_prompt_embeds",
            "negative_connector_attention_mask",
            "positive_connector_prompt_embeds",
            "positive_connector_audio_prompt_embeds",
            "positive_connector_attention_mask",
        ):
            value = getattr(self.encoded, name)
            mover = getattr(value, "to", None)
            if callable(mover):
                setattr(self.encoded, name, mover(device))
        return self

    def parameters(self) -> tuple[Any, ...]:
        return ()

    def buffers(self) -> tuple[Any, ...]:
        return ()


def encode_text_prompt(
    pipeline: Any,
    *,
    prompt: str,
    negative_prompt: str,
    text_device: str = "cpu",
    max_sequence_length: int = 1024,
) -> EncodedPrompt:
    import torch

    with torch.inference_mode():
        values = pipeline.encode_prompt(
            prompt=prompt,
            negative_prompt=negative_prompt,
            do_classifier_free_guidance=True,
            num_videos_per_prompt=1,
            max_sequence_length=max_sequence_length,
            device=text_device,
        )
    if not isinstance(values, tuple) or len(values) != 4:
        raise RuntimeError("the locked LTX text encoder returned an unsupported prompt contract")
    prompt_embeds, prompt_mask, negative_embeds, negative_mask = values
    tokenizer = getattr(pipeline, "tokenizer", None)
    return EncodedPrompt(
        prompt_embeds=prompt_embeds,
        prompt_attention_mask=prompt_mask,
        negative_prompt_embeds=negative_embeds,
        negative_prompt_attention_mask=negative_mask,
        padding_side=str(getattr(tokenizer, "padding_side", "left")),
    )


def project_prompt(connectors: Any, encoded: EncodedPrompt) -> EncodedPrompt:
    import torch

    try:
        connector_device = str(next(iter(connectors.parameters())).device)
    except (StopIteration, AttributeError, TypeError):
        raise RuntimeError("the locked text projection exposes no device-owned parameters")
    merged_embeds = torch.cat([encoded.negative_prompt_embeds, encoded.prompt_embeds], dim=0).to(connector_device)
    merged_mask = torch.cat([encoded.negative_prompt_attention_mask, encoded.prompt_attention_mask], dim=0).to(connector_device)
    # The joined batch already owns these exact values. Release the two
    # original allocations before projection needs its working buffers.
    if (merged_embeds.dtype == encoded.negative_prompt_embeds.dtype == encoded.prompt_embeds.dtype
            and merged_embeds.device == encoded.negative_prompt_embeds.device == encoded.prompt_embeds.device):
        negative_batch = encoded.negative_prompt_embeds.shape[0]
        encoded.negative_prompt_embeds = merged_embeds[:negative_batch]
        encoded.prompt_embeds = merged_embeds[negative_batch:]
    values = connectors(merged_embeds, merged_mask, padding_side=encoded.padding_side)
    if not isinstance(values, tuple) or len(values) != 3:
        raise RuntimeError("the locked LTX text projection returned an unsupported prompt contract")
    encoded.connector_prompt_embeds, encoded.connector_audio_prompt_embeds, encoded.connector_attention_mask = values
    try:
        encoded.negative_connector_prompt_embeds, encoded.positive_connector_prompt_embeds = values[0].chunk(2, dim=0)
        encoded.negative_connector_audio_prompt_embeds, encoded.positive_connector_audio_prompt_embeds = values[1].chunk(2, dim=0)
        encoded.negative_connector_attention_mask, encoded.positive_connector_attention_mask = values[2].chunk(2, dim=0)
    except Exception as exc:
        raise RuntimeError("the locked LTX text projection did not preserve negative/positive batches") from exc
    return compact_prompt_inputs(encoded)


def compact_prompt_inputs(encoded: EncodedPrompt) -> EncodedPrompt:
    """Release Gemma hidden states after the exact AV projection is complete.

    The sampling pipeline reads only the input batch/sequence and calls
    PrecomputedConnectors for its actual video/audio contexts.
    """
    for raw_name, projected_name in (
        ("prompt_embeds", "positive_connector_prompt_embeds"),
        ("negative_prompt_embeds", "negative_connector_prompt_embeds"),
    ):
        raw = getattr(encoded, raw_name)
        projected = getattr(encoded, projected_name)
        if projected is None:
            raise RuntimeError("cannot release hidden states before text projection")
        setattr(encoded, raw_name, projected[:, :raw.shape[1]].to(dtype=raw.dtype))
    return encoded


class PromptProjectionCache:
    """One bounded CPU entry; keep shared batch storage instead of each view."""

    _names = (
        "connector_prompt_embeds", "connector_audio_prompt_embeds", "connector_attention_mask",
        "prompt_attention_mask", "negative_prompt_attention_mask",
    )

    def __init__(self, *, budget_bytes: int = 64 * 1024 * 1024) -> None:
        self.budget_bytes = max(0, int(budget_bytes))
        self._lock = RLock()
        self.clear()

    def clear(self) -> None:
        with self._lock:
            self._key: Any = None
            self._values: dict[str, Any] = {}
            self._layout: tuple[Any, ...] = ()
            self.stored_bytes = 0

    def store(self, key: Any, encoded: EncodedPrompt) -> bool:
        import torch

        self.clear()
        values = {name: getattr(encoded, name) for name in self._names}
        if not all(torch.is_tensor(value) for value in values.values()):
            return False
        size = sum(value.numel() * value.element_size() for value in values.values())
        if key is None or size > self.budget_bytes:
            return False
        # Build the complete CPU entry locally. A failed transfer must never
        # expose a partially copied projection to a later job.
        copied = {name: value.detach().to("cpu", copy=True) for name, value in values.items()}
        layout = (
            encoded.prompt_embeds.shape[1], encoded.prompt_embeds.dtype,
            encoded.negative_prompt_embeds.shape[1], encoded.negative_prompt_embeds.dtype,
            encoded.padding_side,
        )
        with self._lock:
            self._values, self._layout = copied, layout
            self._key, self.stored_bytes = key, int(size)
        return True

    def get(self, key: Any, *, device: str) -> EncodedPrompt | None:
        with self._lock:
            if key is None or key != self._key or not self._values:
                self.clear()
                return None
            values = {name: value.to(device, copy=True) for name, value in self._values.items()}
            layout = self._layout
        negative_video, positive_video = values["connector_prompt_embeds"].chunk(2, dim=0)
        negative_audio, positive_audio = values["connector_audio_prompt_embeds"].chunk(2, dim=0)
        negative_mask, positive_mask = values["connector_attention_mask"].chunk(2, dim=0)
        positive_sequence, positive_dtype, negative_sequence, negative_dtype, padding = layout
        return EncodedPrompt(
            prompt_embeds=positive_video[:, :positive_sequence].to(dtype=positive_dtype),
            negative_prompt_embeds=negative_video[:, :negative_sequence].to(dtype=negative_dtype),
            positive_connector_prompt_embeds=positive_video,
            negative_connector_prompt_embeds=negative_video,
            positive_connector_audio_prompt_embeds=positive_audio,
            negative_connector_audio_prompt_embeds=negative_audio,
            positive_connector_attention_mask=positive_mask,
            negative_connector_attention_mask=negative_mask,
            padding_side=padding, **values,
        )


__all__ = ["EncodedPrompt", "PrecomputedConnectors", "PromptProjectionCache", "compact_prompt_inputs",
           "encode_text_prompt", "project_prompt"]

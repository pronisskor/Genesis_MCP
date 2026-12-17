from __future__ import annotations

from dataclasses import dataclass
import math

from .memory_types import Ltx8GbMemoryPolicy, Ltx8GbStageSchedule, MemoryStagePlan


@dataclass(frozen=True, slots=True)
class StageEstimate:
    temporary_gpu_bytes: int
    temporary_cpu_bytes: int
    cache_bytes: int


@dataclass(frozen=True, slots=True)
class Ltx8GbStageEstimates:
    prompt: StageEstimate
    stage1: StageEstimate
    upscale: StageEstimate
    stage2: StageEstimate
    decode: StageEstimate

    def apply(self, schedule: Ltx8GbStageSchedule) -> Ltx8GbStageSchedule:
        def attach(plan: MemoryStagePlan, estimate: StageEstimate) -> MemoryStagePlan:
            return plan.with_estimates(
                temporary_gpu_bytes=estimate.temporary_gpu_bytes,
                temporary_cpu_bytes=estimate.temporary_cpu_bytes,
                cache_bytes=estimate.cache_bytes,
            )

        return Ltx8GbStageSchedule(
            prompt=attach(schedule.prompt, self.prompt),
            stage1=attach(schedule.stage1, self.stage1),
            upscale=attach(schedule.upscale, self.upscale),
            stage2=attach(schedule.stage2, self.stage2),
            decode=attach(schedule.decode, self.decode),
        )


class Ltx8GbStageEstimator:
    """Estimate real transient tensors and caches from the requested workload."""

    def __init__(self, policy: Ltx8GbMemoryPolicy) -> None:
        self.policy = policy

    @staticmethod
    def _latent_shape(width: int, height: int, frames: int) -> tuple[int, int, int]:
        latent_width = max(1, math.ceil(width / 32))
        latent_height = max(1, math.ceil(height / 32))
        latent_frames = max(1, math.ceil((frames - 1) / 8) + 1)
        return latent_width, latent_height, latent_frames

    def estimate(
        self,
        *,
        width: int,
        height: int,
        num_frames: int,
        max_sequence_length: int = 1024,
        audio_enabled: bool = True,
    ) -> Ltx8GbStageEstimates:
        if min(width, height, num_frames, max_sequence_length) < 1:
            raise ValueError("8GB workload dimensions must be positive")
        # The caller supplies final dimensions; sampling begins at half each edge.
        lw, lh, lf = self._latent_shape(width // 2, height // 2, num_frames)
        latent_elements = 128 * lw * lh * lf
        upscaled_elements = 128 * (lw * 2) * (lh * 2) * lf
        bf16 = 2

        prompt_hidden = max_sequence_length * 5376
        prompt_gpu = prompt_hidden * bf16 * 6
        prompt_cpu = prompt_hidden * bf16 * 4
        prompt_cache = prompt_hidden * bf16

        audio_latent = max(1, math.ceil(num_frames / 2)) * 128 * bf16 if audio_enabled else 0
        stage1_gpu = latent_elements * bf16 * 10 + audio_latent * 4
        stage1_cpu = latent_elements * bf16 * 3 + audio_latent * 2
        stage1_cache = latent_elements * bf16

        upscale_gpu = upscaled_elements * bf16 * 4
        upscale_cpu = (latent_elements + upscaled_elements) * bf16
        upscale_cache = upscaled_elements * bf16

        stage2_gpu = upscaled_elements * bf16 * 10 + audio_latent * 4
        stage2_cpu = upscaled_elements * bf16 * 3 + audio_latent * 2
        stage2_cache = upscaled_elements * bf16

        tile_w = min(width, self.policy.vae_tile_size)
        tile_h = min(height, self.policy.vae_tile_size)
        tile_t = min(num_frames, self.policy.vae_temporal_size)
        video_tile = tile_w * tile_h * tile_t * 3 * bf16
        decode_gpu = video_tile * 4 + audio_latent * 8
        decode_cpu = width * height * num_frames * 3 + audio_latent * 8
        decode_cache = video_tile

        return Ltx8GbStageEstimates(
            prompt=StageEstimate(prompt_gpu, prompt_cpu, prompt_cache),
            stage1=StageEstimate(stage1_gpu, stage1_cpu, stage1_cache),
            upscale=StageEstimate(upscale_gpu, upscale_cpu, upscale_cache),
            stage2=StageEstimate(stage2_gpu, stage2_cpu, stage2_cache),
            decode=StageEstimate(decode_gpu, decode_cpu, decode_cache),
        )


__all__ = ["Ltx8GbStageEstimator", "Ltx8GbStageEstimates", "StageEstimate"]

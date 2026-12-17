from __future__ import annotations

from dataclasses import replace
from typing import Any, Callable

from .gguf_decode import decode_audio_latents, decode_video_latents
from .gguf_job import Ltx8GbPreparedJob
from .gguf_media import write_ltx_mp4
from .memory_manager import Ltx8GbMemoryManager
from .output_validation import LtxOutputExpectation, validate_ltx_output
from .quality_profiles import COMFY_8GB_QUALITY_PROFILE
from .runtime_cancellation import CancellationGuard
from .runtime_failures import classify_ltx_runtime_exception


class Ltx8GbOutputCoordinator:
    """Own video/audio decoding and the final MP4 write."""

    def __init__(self, *, memory_manager: Ltx8GbMemoryManager) -> None:
        self.memory_manager = memory_manager

    def write_preview(
        self,
        prepared: Ltx8GbPreparedJob,
        video_latents: Any,
        audio_latents: Any,
        emit: Callable[[dict[str, Any]], None],
        guard: CancellationGuard,
    ) -> None:
        path = prepared.temp_dir / "stage1-preview.mp4"
        encoding_dir = prepared.temp_dir / "stage1-preview-encode"
        preview = replace(prepared, result_path=path, temp_dir=encoding_dir,
                          width=prepared.low_width, height=prepared.low_height)
        try:
            # Decode a separate branch: neither decoder can mutate finish's x0 input.
            self.write(preview, video_latents.detach().clone(), audio_latents.detach().clone(),
                       emit, guard, stage1_preview=True)
            validate_ltx_output(path, LtxOutputExpectation(
                width=preview.width, height=preview.height, fps=preview.frame_rate,
                frame_count=preview.num_frames, audio_required=True,
            ))
            guard.check("stage1-preview")
            emit({"type":"preview", "stage":"stage1-preview", "path":str(path),
                  "temporary":True, "width":preview.width, "height":preview.height})
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        finally:
            for name in ("video-only.mp4", "audio.f32"):
                (encoding_dir / name).unlink(missing_ok=True)
            if encoding_dir.exists():
                encoding_dir.rmdir()
            self.memory_manager.clear_cache()

    def write(
        self,
        prepared: Ltx8GbPreparedJob,
        video_latents: Any,
        audio_latents: Any,
        emit: Callable[[dict[str, Any]], None],
        guard: CancellationGuard,
        *,
        stage1_preview: bool = False,
    ) -> None:
        import torch

        quality = COMFY_8GB_QUALITY_PROFILE
        failure_stage = "decode"
        try:
            decode_plan = self.memory_manager.schedule.decode
            if stage1_preview:
                # Finish reuses the same pipeline objects; unload only after final output.
                decode_plan = replace(decode_plan, name="stage1-preview", release_before=(), release_after=())
            with torch.inference_mode(), self.memory_manager.stage(decode_plan, cancel_token=guard.cancel_token):
                guard.check("decode")
                emit({"type": "progress", "progress": 0.32 if stage1_preview else 0.88,
                      "stage": "stage1-preview" if stage1_preview else "decode"})
                with self.memory_manager.gpu_resource(
                    "video_vae",
                    cancel_token=guard.cancel_token,
                    stage_name="video-decode",
                    temporary_gpu_bytes=decode_plan.temporary_gpu_bytes,
                    temporary_cpu_bytes=decode_plan.temporary_cpu_bytes,
                    cache_bytes=decode_plan.cache_bytes,
                ):
                    video_vae = self.memory_manager.resource("video_vae").get()
                    failure_stage = "video-decode"
                    video = decode_video_latents(
                        video_vae,
                        video_latents,
                        policy=self.memory_manager.policy,
                        cancel_check=lambda: guard.check("video-decode"),
                    )
                    # VAE is B,C,F,H,W in [-1,1]; the media writer consumes B,F,C,H,W in [0,1].
                    video = video.add_(1.0).mul_(0.5).clamp_(0.0, 1.0).permute(0, 2, 1, 3, 4)
                with self.memory_manager.gpu_resource(
                    "audio_vae",
                    cancel_token=guard.cancel_token,
                    stage_name="audio-decode",
                    temporary_gpu_bytes=max(1, decode_plan.temporary_gpu_bytes // 4),
                    temporary_cpu_bytes=max(1, decode_plan.temporary_cpu_bytes // 4),
                    cache_bytes=max(1, decode_plan.cache_bytes // 4),
                ):
                    audio_codec = self.memory_manager.resource("audio_vae").get()
                    failure_stage = "audio-decode"
                    audio = decode_audio_latents(
                        audio_codec,
                        audio_latents,
                        cancel_check=lambda: guard.check("audio-decode"),
                    )
                    sample_rate = int(
                        getattr(getattr(audio_codec.vocoder, "config", object()), "output_sampling_rate", 16000)
                    )
                failure_stage = "output"
                write_ltx_mp4(
                    prepared.result_path,
                    video=video,
                    audio=audio,
                    fps=prepared.frame_rate,
                    sample_rate=sample_rate,
                    temp_dir=prepared.temp_dir,
                    encoding=quality.output,
                    metadata=prepared.execution_metadata() if not stage1_preview else None,
                    cancel_check=lambda: guard.check("stage1-preview-encode" if stage1_preview else "output"),
                )
                guard.check("output")
                emit({"type": "progress", "progress": 0.35 if stage1_preview else 0.96,
                      "stage": "stage1-preview" if stage1_preview else "output"})
        except BaseException as exc:
            classified = classify_ltx_runtime_exception(exc, stage=failure_stage)
            if classified is not None and classified is not exc:
                raise classified from exc
            raise


__all__ = ["Ltx8GbOutputCoordinator"]

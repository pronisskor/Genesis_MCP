from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import traceback
from typing import Any, Callable

from ...contracts.engine_adapter_types import CleanupReport, OutputArtifact, PreparedJob, RunHandle

from .conditioning import LtxConditioningPlan
from .gguf_components import Ltx8GbComponentFactory
from .gguf_job import (
    Ltx8GbJobPreparer,
    Ltx8GbPreparedJob,
    compute_8gb_num_frames,
    resolve_8gb_dimensions,
)
from .gguf_models import ModelBundleValidationReport
from .gguf_output import Ltx8GbOutputCoordinator
from .gguf_prompt import PromptProjectionCache
from .gguf_sampling import Ltx8GbSamplingCoordinator, stage_keyframes
from .memory_estimates import Ltx8GbStageEstimator
from .memory_manager import Ltx8GbMemoryManager
from .output_cleanup import cleanup_final_output
from .output_validation import LtxOutputExpectation, LtxOutputValidationError, validate_ltx_output
from .quality_profiles import COMFY_8GB_QUALITY_PROFILE
from .runtime_cancellation import CancellationGuard, GenerationCancelled


class DiffusersLtx8GbRuntime:
    """Direct seven-model LTX 2.3 runtime with explicit low-memory stage ownership."""

    def __init__(
        self,
        *,
        components: Ltx8GbComponentFactory,
        memory_manager: Ltx8GbMemoryManager,
        input_resolver: Callable[[str], Path],
        device: str = "cuda",
        prompt_cache: PromptProjectionCache | None = None,
    ) -> None:
        self.components = components
        self.memory_manager = memory_manager
        self.input_resolver = input_resolver
        self.device = device
        self.estimator = Ltx8GbStageEstimator(memory_manager.policy)
        self.preparer = Ltx8GbJobPreparer(
            input_resolver=input_resolver,
            estimator=self.estimator,
            memory_manager=memory_manager,
        )
        self.sampling = Ltx8GbSamplingCoordinator(
            components=components,
            memory_manager=memory_manager,
            device=device,
            prompt_cache=prompt_cache,
        )
        self.output = Ltx8GbOutputCoordinator(memory_manager=memory_manager)
        self._cancelled: set[str] = set()
        self._active_jobs: set[str] = set()

    def _quality_configuration_error(self) -> str | None:
        quality = COMFY_8GB_QUALITY_PROFILE
        assets = self.components.assets
        if (
            assets.stage1_sigmas != quality.stage1.sigmas
            or assets.stage1_finish_sigmas != quality.stage1_finish.sigmas
            or assets.stage2_sigmas != quality.stage2.sigmas
        ):
            return "8GB sampling sigmas do not match the locked Comfy-compatible quality profile"
        if "sulphur_lora" in self.memory_manager.resource_roles() and abs(float(assets.lora_scale) - quality.sulphur_lora_strength) > 1e-9:
            return "8GB Sulphur LoRA strength does not match the locked quality profile"
        if (
            quality.stage1.sampler != "euler"
            or quality.stage1_finish.sampler != "euler"
            or quality.stage2.sampler != "euler"
        ):
            return "8GB quality profile requires the locked Euler sampling contract"
        if quality.stage_noise_policy != "independent-cpu-av-streams":
            return "8GB quality profile seed policy is unsupported"
        if not quality.internal_x2_enabled or quality.internal_x2_factor != 2:
            return "8GB quality profile must keep the internal x2 latent stage enabled"
        if not quality.audio_enabled or any(abs(value - 1.0) > 1e-9 for value in quality.audio_normalization_factors):
            return "8GB audio profile is incompatible with the locked workflow"
        return None

    @staticmethod
    def _cuda_state() -> tuple[bool, str | None]:
        try:
            import torch

            if not torch.cuda.is_available():
                return False, "nvidia_cuda_unavailable"
            return True, None
        except Exception:
            return False, "torch_cuda_probe_failed"

    def probe(self) -> dict[str, Any]:
        dependencies = self.components.probe()
        memory = self.memory_manager.probe_state()
        cuda_ready, cuda_reason = self._cuda_state()
        quality_error = self._quality_configuration_error()
        ready = dependencies.ready and bool(memory.get("runtime_ready")) and cuda_ready and quality_error is None
        reasons: list[str] = []
        if dependencies.missing_modules:
            reasons.append("missing modules: " + ", ".join(dependencies.missing_modules))
        if dependencies.missing_support:
            reasons.append("missing runtime support: " + ", ".join(dependencies.missing_support))
        if not bool(memory.get("runtime_ready")):
            reasons.append(str(memory.get("reason") or "memory resources are not connected"))
        if cuda_reason:
            reasons.append(cuda_reason)
        if quality_error:
            reasons.append(quality_error)
        return {
            "ready": ready,
            "reason": "; ".join(reasons) if reasons else None,
            "runtime": "ltx-8gb-gguf-direct",
            "hidden_comfyui_process": False,
            "component_roles": list(self.memory_manager.resource_roles()),
            "missing_modules": list(dependencies.missing_modules),
            "missing_support": list(dependencies.missing_support),
            "gpu_validated": False,
            "windows_validated": False,
        }

    @staticmethod
    def _dimensions(inputs: dict[str, Any]) -> tuple[int, int]:
        return resolve_8gb_dimensions(inputs)

    @staticmethod
    def _num_frames(duration: float, fps: int) -> int:
        return compute_8gb_num_frames(duration, fps)

    def prepare(
        self,
        request: dict[str, Any],
        conditioning: LtxConditioningPlan,
        workspace: Path,
        bundle: ModelBundleValidationReport,
    ) -> PreparedJob:
        return self.preparer.prepare(request, conditioning, workspace, bundle)

    def _guard(self, prepared: Ltx8GbPreparedJob, cancel_token: dict[str, Any]) -> CancellationGuard:
        return CancellationGuard(
            cancel_token=cancel_token,
            is_cancelled=lambda: prepared.job_id in self._cancelled,
        )

    @staticmethod
    def _stage_keyframes(prepared: Ltx8GbPreparedJob, stage: int):
        return stage_keyframes(prepared, stage)

    @staticmethod
    def _release_failed_frame_values(error: BaseException) -> None:
        # Keep diagnostic locations/causes, but release model and CUDA tensor
        # arguments retained by completed Diffusers and callback frames.
        pending = [error]
        seen: set[int] = set()
        while pending:
            current = pending.pop()
            if id(current) in seen:
                continue
            seen.add(id(current))
            traceback.clear_frames(current.__traceback__)
            for linked in (current.__cause__, current.__context__):
                if linked is not None:
                    pending.append(linked)

    def _run_pipeline(
        self,
        prepared: Ltx8GbPreparedJob,
        emit: Callable[[dict[str, Any]], None],
        cancel_token: dict[str, Any],
    ) -> None:
        guard = self._guard(prepared, cancel_token)
        failed = False
        video_latents = audio_latents = None
        try:
            for warning in prepared.conditioning_warnings:
                emit({"type": "warning", "code": warning, "stage": "conditioning"})
            video_latents, audio_latents = self.sampling.generate(prepared, emit, guard)
            guard.check("decode")
            self.memory_manager.resource("transformer").unload()
            self.memory_manager.clear_cache()
            self.output.write(prepared, video_latents, audio_latents, emit, guard)
            prepared.result_path.with_suffix(".owner.json").write_text(
                json.dumps(prepared.execution_metadata(), ensure_ascii=False, indent=2), encoding="utf-8",
            )
        except BaseException as exc:
            failed = True
            self.sampling.invalidate_prompt_cache()
            self._release_failed_frame_values(exc)
            raise
        finally:
            del video_latents, audio_latents
            try:
                self.memory_manager.cleanup()
            except Exception:
                if not failed:
                    raise

    def run(
        self,
        prepared: PreparedJob,
        emit: Callable[[dict[str, Any]], None],
        cancel_token: dict[str, Any],
    ) -> RunHandle:
        if not isinstance(prepared, Ltx8GbPreparedJob):
            raise TypeError("Ltx8GbPreparedJob required")
        self._active_jobs.add(prepared.job_id)
        try:
            self._run_pipeline(prepared, emit, cancel_token)
        except GenerationCancelled:
            prepared.result_path.unlink(missing_ok=True)
            prepared.result_path.with_suffix(".owner.json").unlink(missing_ok=True)
            raise
        except Exception:
            prepared.result_path.unlink(missing_ok=True)
            prepared.result_path.with_suffix(".owner.json").unlink(missing_ok=True)
            raise
        finally:
            self._active_jobs.discard(prepared.job_id)
        return RunHandle(backend_job_id=f"ltx-8gb-{prepared.job_id}", process_id=None)

    def cancel(self, job_id: str) -> dict[str, Any]:
        self._cancelled.add(job_id)
        return {"job_id": job_id, "cancel_requested": True, "active": job_id in self._active_jobs}

    @staticmethod
    def _artifact(job_id: str, path: Path) -> OutputArtifact:
        data = path.read_bytes()
        return OutputArtifact(
            artifact_token="out_ltx8_" + hashlib.sha256((job_id + str(path)).encode("utf-8")).hexdigest()[:24],
            path=path,
            media_type="video/mp4",
            size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
        )

    def collect(self, prepared: PreparedJob, handle: RunHandle | None) -> list[OutputArtifact]:
        if not isinstance(prepared, Ltx8GbPreparedJob):
            raise TypeError("Ltx8GbPreparedJob required")
        if handle is None:
            raise RuntimeError("8GB LTX output missing")
        validate_ltx_output(
            prepared.result_path,
            LtxOutputExpectation(
                width=prepared.width,
                height=prepared.height,
                fps=prepared.frame_rate,
                frame_count=prepared.num_frames,
                audio_required=COMFY_8GB_QUALITY_PROFILE.audio_enabled,
            ),
        )
        return [self._artifact(prepared.job_id, prepared.result_path)]

    def cleanup(self, prepared: PreparedJob, outcome: dict[str, Any]) -> CleanupReport:
        warnings: list[str] = []
        removed = False
        if outcome.get("state") != "succeeded":
            self.sampling.invalidate_prompt_cache()
        self._cancelled.discard(prepared.job_id)
        try:
            self.memory_manager.cleanup()
        except Exception:
            warnings.append("LTX_8GB_MEMORY_CLEANUP_FAILED")
        if isinstance(prepared, Ltx8GbPreparedJob):
            output_removed, output_warnings = cleanup_final_output(prepared.result_path, outcome)
            removed = removed or output_removed
            warnings.extend(output_warnings)
            metadata_removed, metadata_warnings = cleanup_final_output(prepared.result_path.with_suffix(".owner.json"), outcome)
            removed = removed or metadata_removed
            warnings.extend(metadata_warnings)
            try:
                if prepared.temp_dir.exists():
                    target = prepared.temp_dir.resolve()
                    if not target.is_relative_to(prepared.workspace.resolve()) or target == prepared.workspace.resolve():
                        warnings.append("LTX_8GB_TEMP_CLEANUP_OUTSIDE_WORKSPACE")
                    else:
                        shutil.rmtree(target)
                        removed = True
            except OSError:
                warnings.append("LTX_8GB_TEMP_CLEANUP_FAILED")
        return CleanupReport(
            freed_memory=not any("MEMORY" in item for item in warnings),
            removed_temp=removed,
            warnings=tuple(warnings),
        )

    def recovery_state(self, job: dict[str, Any], workspace: Path) -> dict[str, Any]:
        request = job.get("request") if isinstance(job.get("request"), dict) else {}
        output = request.get("output") if isinstance(request.get("output"), dict) else {}
        prefix = output.get("prefix")
        if not isinstance(prefix, str) or not prefix:
            return {"state": "unavailable", "artifacts": []}
        path = Path(workspace) / str(job.get("job_id", "")) / "output" / f"{prefix}.mp4"
        if not path.is_file() or path.stat().st_size < 1:
            return {"state": "missing", "artifacts": []}
        inputs = request.get("inputs") if isinstance(request.get("inputs"), dict) else {}
        try:
            sidecar = path.with_suffix(".owner.json")
            if sidecar.is_file():
                actual = json.loads(sidecar.read_text(encoding="utf-8"))
                width, height = int(actual["width"]), int(actual["height"])
                fps, frame_count = int(actual["fps"]), int(actual["frameCount"])
            else:
                width, height = self._dimensions(inputs)
                fps = int(inputs.get("fps", 24))
                frame_count = self._num_frames(float(inputs.get("duration_seconds", 5.0)), fps)
            validate_ltx_output(
                path,
                LtxOutputExpectation(
                    width=width,
                    height=height,
                    fps=float(fps),
                    frame_count=frame_count,
                    audio_required=COMFY_8GB_QUALITY_PROFILE.audio_enabled,
                ),
            )
        except (OSError, KeyError, TypeError, ValueError, LtxOutputValidationError):
            return {"state": "missing", "artifacts": []}
        return {"state": "succeeded", "artifacts": [self._artifact(str(job.get("job_id")), path)]}

    def shutdown(self) -> None:
        self._cancelled.clear()
        self._active_jobs.clear()
        self.sampling.clear_prompt_cache()
        self.memory_manager.cleanup()


__all__ = ["DiffusersLtx8GbRuntime", "Ltx8GbPreparedJob"]

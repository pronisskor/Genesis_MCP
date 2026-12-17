from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Protocol

from ...contracts.engine_adapter_types import CleanupReport, OutputArtifact, PreparedJob, RunHandle, ValidationResult

from .conditioning import LtxConditioningPlan
from .execution_metadata import LtxExecutionMetadata
from .gguf_models import Ltx8GbModelBundle, ModelBundleError, ModelBundleValidationReport
from .memory_manager import Ltx8GbMemoryManager
from .i2v_profiles import COMFY_8GB_I2V_PROFILE
from .gguf_job import compute_8gb_num_frames, resolve_8gb_dimensions
from .start_end_profiles import COMFY_8GB_START_END_PROFILE
from .quality_profiles import validate_owner_advanced_inputs


class Ltx8GbRuntime(Protocol):
    def probe(self) -> dict[str, Any]: ...
    def prepare(
        self,
        request: dict[str, Any],
        conditioning: LtxConditioningPlan,
        workspace: Path,
        bundle: ModelBundleValidationReport,
    ) -> PreparedJob: ...
    def run(
        self,
        prepared: PreparedJob,
        emit: Callable[[dict[str, Any]], None],
        cancel_token: dict[str, Any],
    ) -> RunHandle: ...
    def cancel(self, job_id: str) -> dict[str, Any]: ...
    def collect(self, prepared: PreparedJob, handle: RunHandle | None) -> list[OutputArtifact]: ...
    def cleanup(self, prepared: PreparedJob, outcome: dict[str, Any]) -> CleanupReport: ...
    def recovery_state(self, job: dict[str, Any], workspace: Path) -> dict[str, Any]: ...
    def shutdown(self) -> None: ...


class Ltx8GbGgufExecutionStrategy:
    strategy_id = "ltx-8gb-gguf"
    engine_version = "1.1"
    conditioning_profile = "comfy_8gb"

    def __init__(
        self,
        *,
        bundle: Ltx8GbModelBundle,
        memory_manager: Ltx8GbMemoryManager,
        runtime: Ltx8GbRuntime,
    ) -> None:
        self.bundle = bundle
        self.memory_manager = memory_manager
        self.runtime = runtime

    def _bundle_readiness(self) -> ModelBundleValidationReport:
        readiness = getattr(self.bundle, "validate_readiness", None)
        if callable(readiness):
            return readiness(require_files=True)
        return self.bundle.validate(require_files=True, verify_integrity=False)

    def probe(self) -> dict[str, Any]:
        bundle_state = self.bundle.probe()
        runtime_state = dict(self.runtime.probe())
        memory_state = self.memory_manager.probe_state()
        ready = (
            bool(bundle_state.get("ready"))
            and bool(runtime_state.get("ready"))
            and bool(memory_state.get("runtime_ready"))
        )
        return {
            "strategy_id": self.strategy_id,
            "engine_version": self.engine_version,
            "ready": ready,
            "gpu_validated": False,
            "profiles": ["8gb", "12gb"],
            "bundle": bundle_state,
            "memory": memory_state,
            "runtime": runtime_state,
        }

    def supports(self, request: dict[str, Any], conditioning: LtxConditioningPlan) -> bool:
        return request.get("profile") in {"8gb", "12gb"} and conditioning.mode in {"t2v", "i2v", "start_end"}

    def validate(self, request: dict[str, Any], conditioning: LtxConditioningPlan) -> ValidationResult:
        errors: list[str] = []
        if not self.supports(request, conditioning):
            return ValidationResult(False, (f"{self.strategy_id} supports the 8gb/12gb T2V/I2V/Start+End scope only",))
        try:
            validate_owner_advanced_inputs(request.get("inputs", {}))
        except ValueError as exc:
            errors.append(str(exc))
        if conditioning.mode == "i2v":
            image = conditioning.images[0]
            if image.role != "start" or not 0 <= float(image.strength) <= 1:
                errors.append("8GB I2V requires a start guide with strength from 0 to 1")
        try:
            self._bundle_readiness()
        except ModelBundleError as exc:
            errors.append(str(exc))
        memory_state = self.memory_manager.probe_state()
        if not bool(memory_state.get("runtime_ready")):
            errors.append(str(memory_state.get("reason") or "8GB memory manager is not connected to all runtime models"))
        runtime_state = dict(self.runtime.probe())
        if not bool(runtime_state.get("ready")):
            errors.append(str(runtime_state.get("reason") or "8GB GGUF runtime is not ready"))
        return ValidationResult(not errors, tuple(errors))

    def prepare(self, request: dict[str, Any], conditioning: LtxConditioningPlan, workspace: Path) -> PreparedJob:
        validation = self.validate(request, conditioning)
        if not validation.ok:
            raise ValueError("; ".join(validation.errors))
        bundle = self._bundle_readiness()
        return self.runtime.prepare(request, conditioning, Path(workspace), bundle)

    def run(
        self,
        prepared: PreparedJob,
        emit: Callable[[dict[str, Any]], None],
        cancel_token: dict[str, Any],
    ) -> RunHandle:
        return self.runtime.run(prepared, emit, cancel_token)

    def cancel(self, job_id: str) -> dict[str, Any]:
        return dict(self.runtime.cancel(job_id))

    def collect(self, prepared: PreparedJob, handle: RunHandle | None) -> list[OutputArtifact]:
        return list(self.runtime.collect(prepared, handle))

    def cleanup(self, prepared: PreparedJob, outcome: dict[str, Any]) -> CleanupReport:
        return self.runtime.cleanup(prepared, outcome)


    def output_expectation_for_request(self, request: dict[str, Any]) -> dict[str, Any]:
        inputs = request.get("inputs") if isinstance(request.get("inputs"), dict) else {}
        width, height = resolve_8gb_dimensions(inputs)
        fps = float(inputs["fps"])
        frame_count = compute_8gb_num_frames(float(inputs["duration_seconds"]), int(inputs["fps"]))
        return {
            "width": width,
            "height": height,
            "fps": fps,
            "frame_count": frame_count,
            "duration_seconds": frame_count / fps,
            "audio_required": True,
        }

    def execution_metadata_for_request(self, request: dict[str, Any]) -> dict[str, str]:
        components = {component.role: component for component in self.bundle.spec.components}
        text_encoder = components.get("text_encoder")
        text_projection = components.get("text_projection")
        if text_encoder is None or text_projection is None:
            raise ValueError("8GB bundle text path is incomplete")
        metadata = LtxExecutionMetadata(
            model_id=self.bundle.spec.bundle_id,
            text_path=f"{text_encoder.filename} -> {text_projection.filename}",
            quality_profile=self.bundle.spec.quality_profile,
            memory_profile=self.bundle.spec.memory_profile,
        ).as_request_metadata()
        inputs = request.get("inputs") if isinstance(request.get("inputs"), dict) else {}
        if inputs.get("video_mode") == "i2v":
            metadata.update(COMFY_8GB_I2V_PROFILE.as_metadata())
        elif inputs.get("video_mode") == "start_end":
            metadata.update(COMFY_8GB_START_END_PROFILE.as_metadata(inputs))
        return metadata

    def definition_provenance_for_request(self, request: dict[str, Any]) -> dict[str, str]:
        return {**self.bundle.definition_hashes(), "memory_policy_sha256": self.memory_manager.policy.sha256()}

    def definition_provenance(self, prepared: PreparedJob) -> dict[str, str]:
        return {**self.bundle.definition_hashes(), "memory_policy_sha256": self.memory_manager.policy.sha256()}

    def recovery_state(self, job: dict[str, Any], workspace: Path) -> dict[str, Any]:
        return dict(self.runtime.recovery_state(job, workspace))

    def shutdown(self) -> None:
        self.runtime.shutdown()


__all__ = ["Ltx8GbGgufExecutionStrategy", "Ltx8GbRuntime"]

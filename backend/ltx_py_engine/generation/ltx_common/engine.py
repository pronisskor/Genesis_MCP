from __future__ import annotations

import copy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ...contracts.engine_adapter_types import CleanupReport, OutputArtifact, PreparedJob, RunHandle, ValidationResult

from .conditioning import ConditioningRegistry, LtxConditioningPlan
from .strategy import LtxExecutionStrategy, StrategyRegistry
from .memory_probe import MemoryProbe
from .profile_selector import AutoProfileSelector
from .execution_policy import (
    LEGACY_COMPAT_STRATEGY,
    LtxExecutionChoice,
    clear_modern_binding,
    request_for_resolved_profile,
    requested_profile,
    resolved_profile,
)


@dataclass
class LtxCommonPreparedJob(PreparedJob):
    strategy_id: str
    conditioning: LtxConditioningPlan
    delegate: PreparedJob


class LtxCommonEngine:
    kind = "video.generate"
    engine_id = "ltx-common"
    engine_version = "1.1"

    def __init__(
        self,
        strategies: list[LtxExecutionStrategy] | tuple[LtxExecutionStrategy, ...],
        *,
        conditioning: ConditioningRegistry | None = None,
        memory_probe: MemoryProbe | None = None,
    ) -> None:
        self._strategies = StrategyRegistry(strategies)
        self._conditioning = conditioning or ConditioningRegistry()
        self._auto_profiles = AutoProfileSelector(memory_probe)
        self._job_strategies: dict[str, LtxExecutionStrategy] = {}

    def probe(self) -> dict[str, Any]:
        probes = [dict(strategy.probe()) for strategy in self._strategies.strategies]
        return {
            "engine_id": self.engine_id,
            "engine_version": self.engine_version,
            "kind": self.kind,
            "ready": any(bool(probe.get("ready")) for probe in probes),
            "gpu_validated": False,
            "strategies": probes,
        }

    @staticmethod
    def _metadata(request: dict[str, Any]) -> dict[str, Any]:
        metadata = request.get("metadata")
        return metadata if isinstance(metadata, dict) else {}

    def _conditioning_plan(self, request: dict[str, Any]) -> LtxConditioningPlan:
        if request.get("schema_version") != "1.0":
            raise ValueError("schema_version must be 1.0")
        if request.get("kind") != self.kind:
            raise ValueError(f"kind must be {self.kind}")
        if request.get("profile") not in {"auto", "8gb", "12gb", "16gb"}:
            raise ValueError("invalid profile")
        output = request.get("output")
        if not isinstance(output, dict) or not isinstance(output.get("prefix"), str) or not output["prefix"].strip():
            raise ValueError("output prefix is required")
        inputs = request.get("inputs")
        if not isinstance(inputs, dict):
            raise ValueError("inputs must be an object")
        prompt = inputs.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("prompt is required")
        return self._conditioning.build(request)

    def _select_choice(
        self,
        request: dict[str, Any],
        conditioning: LtxConditioningPlan,
        *,
        recovery: bool = False,
    ) -> tuple[LtxExecutionStrategy, LtxExecutionChoice, dict[str, Any]]:
        metadata = self._metadata(request)
        pinned = metadata.get("ltx_execution_strategy")
        if isinstance(pinned, str) and pinned:
            strategy = self._strategies.get(pinned)
            if pinned == LEGACY_COMPAT_STRATEGY:
                return strategy, LtxExecutionChoice(pinned, str(request.get("profile") or "auto")), request
            actual_profile = resolved_profile(request) or str(request.get("profile") or "")
            if actual_profile not in {"8gb", "12gb", "16gb"}:
                raise ValueError("bound LTX request is missing its resolved profile")
            strategy_request = request_for_resolved_profile(request, actual_profile)
            if recovery:
                return strategy, LtxExecutionChoice(pinned, actual_profile), strategy_request
            if not strategy.supports(strategy_request, conditioning):
                raise ValueError(f"selected LTX execution strategy is unavailable: {pinned}")
            return strategy, LtxExecutionChoice(pinned, actual_profile), strategy_request

        profile = str(request.get("profile") or "")
        candidates: tuple[tuple[str, str], ...]
        if profile == "auto":
            candidates = self._auto_profiles.candidates()
        elif profile == "16gb":
            candidates = (("16gb", "ltx-desktop-direct"),)
        elif profile in {"12gb", "8gb"}:
            candidates = ((profile, "ltx-8gb-gguf"),)
        else:
            raise ValueError("invalid profile")

        last_error: ValueError | None = None
        for actual_profile, strategy_id in candidates:
            try:
                strategy = self._strategies.get(strategy_id)
            except ValueError as exc:
                last_error = exc
                continue
            strategy_request = request_for_resolved_profile(request, actual_profile)
            if recovery or strategy.supports(strategy_request, conditioning):
                return strategy, LtxExecutionChoice(strategy_id, actual_profile), strategy_request
        if last_error is not None and len(candidates) == 1:
            raise last_error
        raise ValueError(f"no LTX execution strategy supports video mode {conditioning.mode}")

    def _select_strategy(
        self,
        request: dict[str, Any],
        conditioning: LtxConditioningPlan,
        *,
        recovery: bool = False,
    ) -> LtxExecutionStrategy:
        strategy, _choice, _strategy_request = self._select_choice(request, conditioning, recovery=recovery)
        return strategy

    def bind_request(self, request: dict[str, Any]) -> dict[str, Any]:
        """Persist the chosen execution basis before the job enters the queue."""
        conditioning = self._conditioning_plan(request)
        strategy, choice, strategy_request = self._select_choice(request, conditioning)
        validation = strategy.validate(strategy_request, conditioning)
        if not validation.ok:
            raise ValueError("; ".join(validation.errors))
        bound = copy.deepcopy(request)
        metadata = bound.setdefault("metadata", {})
        if not isinstance(metadata, dict):
            raise ValueError("metadata must be an object")
        metadata["ltx_requested_profile"] = requested_profile(request)
        metadata["ltx_resolved_profile"] = choice.resolved_profile
        metadata["ltx_execution_strategy"] = strategy.strategy_id
        metadata["ltx_conditioning_profile"] = str(getattr(strategy, "conditioning_profile", "unknown"))
        execution_metadata = getattr(strategy, "execution_metadata_for_request", None)
        if callable(execution_metadata):
            values = dict(execution_metadata(strategy_request))
            required = {
                "ltx_model_id",
                "ltx_text_path",
                "ltx_quality_profile",
                "ltx_memory_profile",
            }
            optional = {
                "ltx_i2v_profile",
                "ltx_i2v_preprocess_profile",
                "ltx_i2v_negative_profile",
                "ltx_i2v_nag_profile",
                "ltx_i2v_sampling_profile",
                "ltx_i2v_lora_profile",
                "ltx_i2v_stage_profile",
                "ltx_start_end_profile",
                "ltx_start_end_preprocess_profile",
                "ltx_start_end_frame_policy",
                "ltx_start_image_frame",
                "ltx_end_image_frame",
                "ltx_end_image_frame_policy",
                "ltx_start_image_strength",
                "ltx_end_image_strength",
                "ltx_start_end_warning_policy",
                "ltx_start_end_stage_profile",
            }
            unexpected = set(values) - required - optional
            if unexpected:
                raise ValueError("unexpected LTX execution metadata: " + ", ".join(sorted(unexpected)))
            if not required.issubset(values) or any(not isinstance(value, str) or not value.strip() for value in values.values()):
                raise ValueError("incomplete LTX execution metadata")
            metadata.update(values)
        metadata["ltx_definition_provenance"] = dict(strategy.definition_provenance_for_request(strategy_request))
        return bound

    def output_expectation_for_request(self, request: dict[str, Any]) -> dict[str, Any] | None:
        conditioning = self._conditioning_plan(request)
        strategy, _choice, strategy_request = self._select_choice(request, conditioning, recovery=True)
        provider = getattr(strategy, "output_expectation_for_request", None)
        if not callable(provider):
            return None
        value = provider(strategy_request)
        return dict(value) if isinstance(value, dict) else None

    def rebind_request_for_profile(self, request: dict[str, Any], profile: str) -> dict[str, Any]:
        rebound = copy.deepcopy(request)
        rebound["profile"] = profile
        metadata = self._metadata(rebound)
        if metadata.get("ltx_execution_strategy") == LEGACY_COMPAT_STRATEGY:
            return rebound
        rebound = clear_modern_binding(rebound)
        rebound["profile"] = profile
        return self.bind_request(rebound)

    def validate(self, request: dict[str, Any]) -> ValidationResult:
        try:
            conditioning = self._conditioning_plan(request)
            strategy, _choice, strategy_request = self._select_choice(request, conditioning)
        except ValueError as exc:
            return ValidationResult(False, (str(exc),))
        return strategy.validate(strategy_request, conditioning)

    def prepare(self, request: dict[str, Any], workspace: Path) -> LtxCommonPreparedJob:
        conditioning = self._conditioning_plan(request)
        strategy, _choice, strategy_request = self._select_choice(request, conditioning)
        validation = strategy.validate(strategy_request, conditioning)
        if not validation.ok:
            raise ValueError("; ".join(validation.errors))
        delegate = strategy.prepare(strategy_request, conditioning, Path(workspace))
        prepared = LtxCommonPreparedJob(
            job_id=delegate.job_id,
            kind=delegate.kind,
            workspace=delegate.workspace,
            output_path=delegate.output_path,
            resolved_profile=delegate.resolved_profile,
            strategy_id=strategy.strategy_id,
            conditioning=conditioning,
            delegate=delegate,
        )
        self._job_strategies[prepared.job_id] = strategy
        return prepared

    def _strategy_for_prepared(self, prepared: LtxCommonPreparedJob) -> LtxExecutionStrategy:
        strategy = self._job_strategies.get(prepared.job_id)
        if strategy is not None and strategy.strategy_id == prepared.strategy_id:
            return strategy
        strategy = self._strategies.get(prepared.strategy_id)
        self._job_strategies[prepared.job_id] = strategy
        return strategy

    def run(
        self,
        prepared: LtxCommonPreparedJob,
        emit: Callable[[dict[str, Any]], None],
        cancel_token: dict[str, Any],
    ) -> RunHandle:
        return self._strategy_for_prepared(prepared).run(prepared.delegate, emit, cancel_token)

    def cancel(self, job_id: str) -> dict[str, Any]:
        strategy = self._job_strategies.get(job_id)
        if strategy is None:
            return {"job_id": job_id, "cancel_requested": True, "reason": "not-started"}
        return dict(strategy.cancel(job_id))

    def collect(self, prepared: LtxCommonPreparedJob, handle: RunHandle | None) -> list[OutputArtifact]:
        return list(self._strategy_for_prepared(prepared).collect(prepared.delegate, handle))

    def cleanup(self, prepared: LtxCommonPreparedJob, outcome: dict[str, Any]) -> CleanupReport:
        try:
            return self._strategy_for_prepared(prepared).cleanup(prepared.delegate, outcome)
        finally:
            self._job_strategies.pop(prepared.job_id, None)

    def definition_provenance(self, prepared: LtxCommonPreparedJob) -> dict[str, str]:
        return self._strategy_for_prepared(prepared).definition_provenance(prepared.delegate)

    def definition_provenance_for_request(self, request: dict[str, Any]) -> dict[str, str]:
        metadata = self._metadata(request)
        persisted = metadata.get("ltx_definition_provenance")
        if isinstance(persisted, dict):
            workflow = persisted.get("workflow_sha256")
            binding = persisted.get("binding_sha256")
            if isinstance(workflow, str) and isinstance(binding, str):
                return {"workflow_sha256": workflow, "binding_sha256": binding}
        conditioning = self._conditioning_plan(request)
        strategy, _choice, strategy_request = self._select_choice(request, conditioning, recovery=True)
        return dict(strategy.definition_provenance_for_request(strategy_request))

    def recovery_state(self, job: dict[str, Any], workspace: Path) -> dict[str, Any]:
        request = copy.deepcopy(job.get("request") or {})
        request["profile"] = str(job.get("profile") or request.get("profile") or "auto")
        try:
            conditioning = self._conditioning_plan(request)
            strategy = self._select_strategy(request, conditioning, recovery=True)
        except ValueError:
            return {"state": "unavailable", "artifacts": []}
        resolver = getattr(strategy, "recovery_state", None)
        if resolver is None:
            return {"state": "unavailable", "artifacts": []}
        return dict(resolver(job, Path(workspace)))

    def shutdown(self) -> None:
        for strategy in self._strategies.strategies:
            closer = getattr(strategy, "shutdown", None)
            if callable(closer):
                closer()

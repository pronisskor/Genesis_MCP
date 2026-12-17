from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Protocol

from ...contracts.engine_adapter_types import CleanupReport, OutputArtifact, PreparedJob, RunHandle, ValidationResult

from .conditioning import LtxConditioningPlan


class LtxExecutionStrategy(Protocol):
    strategy_id: str
    engine_version: str
    conditioning_profile: str

    def probe(self) -> dict[str, Any]: ...
    def supports(self, request: dict[str, Any], conditioning: LtxConditioningPlan) -> bool: ...
    def validate(self, request: dict[str, Any], conditioning: LtxConditioningPlan) -> ValidationResult: ...
    def prepare(self, request: dict[str, Any], conditioning: LtxConditioningPlan, workspace: Path) -> PreparedJob: ...
    def run(
        self,
        prepared: PreparedJob,
        emit: Callable[[dict[str, Any]], None],
        cancel_token: dict[str, Any],
    ) -> RunHandle: ...
    def cancel(self, job_id: str) -> dict[str, Any]: ...
    def collect(self, prepared: PreparedJob, handle: RunHandle | None) -> list[OutputArtifact]: ...
    def cleanup(self, prepared: PreparedJob, outcome: dict[str, Any]) -> CleanupReport: ...
    def definition_provenance(self, prepared: PreparedJob) -> dict[str, str]: ...
    def definition_provenance_for_request(self, request: dict[str, Any]) -> dict[str, str]: ...
    def execution_metadata_for_request(self, request: dict[str, Any]) -> dict[str, str]: ...


class StrategyRegistry:
    def __init__(self, strategies: list[LtxExecutionStrategy] | tuple[LtxExecutionStrategy, ...]) -> None:
        self._strategies = tuple(strategies)
        if not self._strategies:
            raise ValueError("at least one LTX execution strategy is required")
        ids = [strategy.strategy_id for strategy in self._strategies]
        if len(ids) != len(set(ids)):
            raise ValueError("LTX execution strategy ids must be unique")
        self._by_id = {strategy.strategy_id: strategy for strategy in self._strategies}

    @property
    def strategies(self) -> tuple[LtxExecutionStrategy, ...]:
        return self._strategies

    def get(self, strategy_id: str) -> LtxExecutionStrategy:
        try:
            return self._by_id[strategy_id]
        except KeyError as exc:
            raise ValueError(f"unknown LTX execution strategy: {strategy_id}") from exc

    def select(self, request: dict[str, Any], conditioning: LtxConditioningPlan) -> LtxExecutionStrategy:
        for strategy in self._strategies:
            if strategy.supports(request, conditioning):
                return strategy
        raise ValueError(f"no LTX execution strategy supports video mode {conditioning.mode}")

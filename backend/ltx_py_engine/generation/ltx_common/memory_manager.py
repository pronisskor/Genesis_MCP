from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Callable, Iterator, Sequence

from .block_streamer import Ltx8GbBlockStreamer
from .memory_budget import Ltx8GbBudgetEvaluator, MemoryBudgetError
from .memory_cleanup import MemoryCleanupCoordinator
from .memory_probe import LocalMemoryProbe, MemoryProbe, StaticMemoryProbe
from .memory_resources import FileBackedResource, ResourceRegistry
from .runtime_cancellation import GenerationCancelled
from .memory_types import (
    Ltx8GbMemoryPolicy,
    Ltx8GbStageSchedule,
    MemoryDecision,
    MemoryResource,
    MemorySnapshot,
    MemoryStagePlan,
    StreamableBlock,
)

_REQUIRED_RUNTIME_ROLES = (
    "transformer",
    "text_encoder",
    "text_projection",
    "video_vae",
    "audio_vae",
    "spatial_upscaler",
    "sulphur_lora",
)


class Ltx8GbMemoryManager:
    """Small facade over measurement, budget, lifecycle, block streaming and cleanup."""

    def __init__(
        self,
        *,
        policy: Ltx8GbMemoryPolicy | None = None,
        probe: MemoryProbe | None = None,
        cache_clearer: Callable[[], None] | None = None,
        device: str = "cuda",
        schedule: Ltx8GbStageSchedule | None = None,
        required_roles: tuple[str, ...] = _REQUIRED_RUNTIME_ROLES,
    ) -> None:
        self.policy = policy or Ltx8GbMemoryPolicy()
        self.probe = probe or LocalMemoryProbe()
        self.device = device
        self.schedule = schedule or Ltx8GbStageSchedule.default()
        self.required_roles = required_roles
        self.registry = ResourceRegistry()
        self.cleanup_coordinator = MemoryCleanupCoordinator(self.registry.values, cache_clearer=cache_clearer)
        self.budget = Ltx8GbBudgetEvaluator(
            policy=self.policy,
            probe=self.probe,
            resolve_resource=self._resource,
        )
        self.block_streamer = Ltx8GbBlockStreamer(self)
        self._active_stage: str | None = None
        self._last_decisions: dict[str, MemoryDecision] = {}

    def register(self, resource: MemoryResource, *, replace: bool = False) -> None:
        self.registry.register(resource, replace=replace)

    def unregister(self, role: str, *, unload: bool = True) -> None:
        self.registry.unregister(role, unload=unload)
        self.clear_cache()

    def resource_roles(self) -> tuple[str, ...]:
        return self.registry.roles()

    def connected_roles(self) -> tuple[str, ...]:
        return self.registry.connected_roles()

    def _resource(self, role: str) -> MemoryResource:
        try:
            return self.registry.get(role)
        except KeyError as exc:
            raise MemoryBudgetError(str(exc)) from exc

    def resource(self, role: str) -> MemoryResource:
        return self._resource(role)

    def set_schedule(self, schedule: Ltx8GbStageSchedule) -> None:
        if self._active_stage is not None:
            raise RuntimeError("cannot replace the 8GB memory schedule while a stage is active")
        self.schedule = schedule

    def preflight(self, plan: MemoryStagePlan, *, enforce_estimates: bool = True) -> MemoryDecision:
        decision = self.budget.preflight(plan, enforce_estimates=enforce_estimates)
        self._last_decisions[plan.name] = decision
        return decision

    @staticmethod
    def _check_cancel(cancel_token: dict[str, Any]) -> None:
        if bool(cancel_token.get("cancelled")):
            raise GenerationCancelled("8GB generation cancelled during memory transition")

    def enter_stage(self, plan: MemoryStagePlan, *, cancel_token: dict[str, Any]) -> MemoryDecision:
        if self._active_stage is not None:
            raise RuntimeError(f"memory stage already active: {self._active_stage}")
        self._check_cancel(cancel_token)
        try:
            for role in plan.release_before:
                self._check_cancel(cancel_token)
                self._resource(role).unload()
            decision = self.preflight(plan, enforce_estimates=False)
            if not decision.accepted:
                raise MemoryBudgetError("; ".join(decision.reasons))
            for role in plan.cpu_roles:
                self._check_cancel(cancel_token)
                self._resource(role).move_to_cpu()
            for role in plan.gpu_roles:
                self._check_cancel(cancel_token)
                self._resource(role).move_to_gpu()
        except Exception:
            self.cleanup()
            raise
        self._active_stage = plan.name
        return decision

    def exit_stage(self, plan: MemoryStagePlan) -> None:
        if self._active_stage != plan.name:
            raise RuntimeError(f"memory stage mismatch: expected {self._active_stage!r}, got {plan.name!r}")
        try:
            for role in plan.release_after:
                self._resource(role).unload()
        finally:
            self._active_stage = None
            self.clear_cache()

    @contextmanager
    def stage(self, plan: MemoryStagePlan, *, cancel_token: dict[str, Any]) -> Iterator[MemoryDecision]:
        decision = self.enter_stage(plan, cancel_token=cancel_token)
        try:
            yield decision
            self._check_cancel(cancel_token)
        except Exception:
            self.cleanup()
            raise
        else:
            self.exit_stage(plan)

    @contextmanager
    def gpu_resource(
        self,
        role: str,
        *,
        cancel_token: dict[str, Any],
        stage_name: str,
        temporary_gpu_bytes: int = 0,
        temporary_cpu_bytes: int = 0,
        cache_bytes: int = 0,
        unload_after: bool = False,
    ) -> Iterator[MemoryDecision]:
        """Use one resource on GPU, then return it to CPU or retire its storage."""
        if self._active_stage is None:
            raise RuntimeError("a parent 8GB memory stage must be active")
        self._check_cancel(cancel_token)
        plan = MemoryStagePlan(
            name=stage_name,
            gpu_roles=(role,),
            temporary_gpu_bytes=max(0, int(temporary_gpu_bytes)),
            temporary_cpu_bytes=max(0, int(temporary_cpu_bytes)),
            cache_bytes=max(0, int(cache_bytes)),
        )
        decision = self.preflight(plan, enforce_estimates=False)
        if not decision.accepted:
            raise MemoryBudgetError("; ".join(decision.reasons))
        resource = self._resource(role)
        try:
            resource.move_to_gpu()
            yield decision
            self._check_cancel(cancel_token)
        finally:
            if unload_after:
                resource.unload()
            else:
                resource.move_to_cpu()
            self.clear_cache()

    def ensure_gpu_window(
        self, *, block_gpu_bytes: Sequence[int], workspace_gpu_bytes: int = 0,
        pinned_cpu_bytes: int = 0,
    ) -> MemoryDecision:
        if any(int(value) < 0 for value in block_gpu_bytes) or int(workspace_gpu_bytes) < 0:
            raise ValueError("GPU window byte estimates must be non-negative")
        window = sorted((int(value) for value in block_gpu_bytes), reverse=True)[: self.policy.max_resident_blocks]
        role = "__block_window__"
        self.registry.register(FileBackedResource(role, "block-window", 0, sum(window)), replace=True)
        try:
            return self.preflight(
                MemoryStagePlan(
                    name="block-window",
                    gpu_roles=(role,),
                    temporary_gpu_bytes=int(workspace_gpu_bytes),
                    pinned_cpu_bytes=int(pinned_cpu_bytes),
                ),
                enforce_estimates=False,
            )
        finally:
            self.registry.unregister(role, unload=False)

    def clear_cache(self) -> None:
        self.cleanup_coordinator.clear_cache()

    def cleanup(self) -> None:
        self._active_stage = None
        self.cleanup_coordinator.cleanup()

    def readiness(self, required_roles: tuple[str, ...] | None = None) -> tuple[bool, tuple[str, ...]]:
        connected = set(self.connected_roles())
        roles = self.required_roles if required_roles is None else required_roles
        missing = tuple(role for role in roles if role not in connected)
        return not missing, missing

    def probe_state(self) -> dict[str, Any]:
        snapshot = self.probe.snapshot()
        ready, missing = self.readiness()
        decisions = {
            name: {
                "accepted": value.accepted,
                "uses_shared_gpu": value.uses_shared_gpu,
                "shared_gpu_overflow_bytes": value.shared_gpu_overflow_bytes,
                "uses_pagefile": value.uses_pagefile,
                "reasons": list(value.reasons),
                "warnings": list(value.warnings),
            }
            for name, value in self._last_decisions.items()
        }
        reason = None if ready else "missing runtime model connections: " + ", ".join(missing)
        return {
            "configured": True,
            "ready": ready,
            "runtime_ready": ready,
            "reason": reason,
            "hardware_validated": False,
            "policy_sha256": self.policy.sha256(),
            "policy": self.policy.canonical_dict(),
            "snapshot": snapshot.canonical_dict(),
            "registered_roles": list(self.resource_roles()),
            "connected_roles": list(self.connected_roles()),
            "missing_connections": list(missing),
            "stage_decisions": decisions,
        }


__all__ = [
    "LocalMemoryProbe",
    "Ltx8GbBlockStreamer",
    "Ltx8GbMemoryManager",
    "Ltx8GbMemoryPolicy",
    "Ltx8GbStageSchedule",
    "MemoryBudgetError",
    "MemoryDecision",
    "MemoryProbe",
    "MemoryResource",
    "MemorySnapshot",
    "MemoryStagePlan",
    "StaticMemoryProbe",
    "StreamableBlock",
]

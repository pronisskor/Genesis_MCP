from __future__ import annotations

from typing import Callable

from .memory_probe import MemoryProbe
from .memory_types import Ltx8GbMemoryPolicy, MemoryDecision, MemoryResource, MemoryStagePlan


class MemoryBudgetError(RuntimeError):
    pass


class Ltx8GbBudgetEvaluator:
    """Make stage admission decisions; shared GPU memory is emergency spill, never normal capacity."""

    def __init__(
        self,
        *,
        policy: Ltx8GbMemoryPolicy,
        probe: MemoryProbe,
        resolve_resource: Callable[[str], MemoryResource],
    ) -> None:
        self.policy = policy
        self.probe = probe
        self.resolve_resource = resolve_resource

    def preflight(self, plan: MemoryStagePlan, *, enforce_estimates: bool = True) -> MemoryDecision:
        gpu_roles = tuple(dict.fromkeys(plan.gpu_roles))
        cpu_roles = tuple(dict.fromkeys((*plan.cpu_roles, *plan.gpu_roles)))
        gpu_peak = sum(int(self.resolve_resource(role).gpu_bytes) for role in gpu_roles)
        gpu_peak += int(plan.temporary_gpu_bytes) + int(plan.cache_bytes)
        cpu_peak = sum(int(self.resolve_resource(role).cpu_bytes) for role in cpu_roles)
        cpu_peak += int(plan.temporary_cpu_bytes)

        snapshot = self.probe.snapshot()
        dedicated = snapshot.dedicated_gpu_free_bytes
        shared = snapshot.shared_gpu_free_bytes
        ram = snapshot.system_ram_available_bytes
        page = snapshot.pagefile_available_bytes if self.policy.allow_pagefile_fallback else None
        reasons: list[str] = []
        uses_shared = False
        shared_overflow = 0
        uses_pagefile = False

        # CUDA host pinning needs physical RAM; pagefile capacity cannot back it.
        if plan.pinned_cpu_bytes and (ram is None or plan.pinned_cpu_bytes > int(ram)):
            reasons.append(
                f"pinned physical RAM budget exceeded: need {plan.pinned_cpu_bytes} bytes, "
                f"physical RAM available {ram} bytes"
            )

        if gpu_peak > 0:
            if dedicated is None:
                reasons.append("GPU memory telemetry is unavailable")
            elif gpu_peak > int(dedicated):
                shared_overflow = gpu_peak - int(dedicated)
                allowed_shared = min(
                    int(shared or 0),
                    int(self.policy.shared_gpu_spill_limit_bytes),
                )
                if not self.policy.allow_shared_gpu_spill or shared_overflow > allowed_shared:
                    reasons.append(
                        "dedicated GPU memory budget exceeded: "
                        f"need {gpu_peak} bytes, dedicated available {dedicated} bytes; "
                        f"shared overflow request {shared_overflow} bytes is not approved"
                    )
                else:
                    uses_shared = True

        if cpu_peak > 0:
            if ram is None:
                reasons.append("system RAM telemetry is unavailable")
            elif cpu_peak > int(ram):
                combined = int(ram) + int(page or 0)
                if page is None or cpu_peak > combined:
                    reasons.append(
                        f"system RAM/pagefile budget exceeded: need {cpu_peak} bytes, available {combined} bytes"
                    )
                else:
                    uses_pagefile = True

        if plan.cache_bytes > self.policy.cache_budget_bytes:
            reasons.append(
                f"cache budget exceeded: need {plan.cache_bytes} bytes, allowed {self.policy.cache_budget_bytes} bytes"
            )

        # Live execution attempts the actual allocations. Every estimate stays
        # observable; only an explicit diagnostic preflight treats it as a veto.
        return MemoryDecision(
            accepted=not reasons if enforce_estimates else True,
            stage=plan.name,
            gpu_peak_bytes=gpu_peak,
            cpu_peak_bytes=cpu_peak,
            gpu_capacity_bytes=dedicated,
            system_ram_capacity_bytes=ram,
            pagefile_capacity_bytes=page,
            uses_shared_gpu=uses_shared,
            uses_pagefile=uses_pagefile,
            reasons=tuple(reasons) if enforce_estimates else (),
            snapshot=snapshot,
            shared_gpu_capacity_bytes=shared,
            shared_gpu_overflow_bytes=shared_overflow,
            pinned_cpu_bytes=plan.pinned_cpu_bytes,
            warnings=tuple(reasons) if not enforce_estimates else (),
        )


__all__ = ["Ltx8GbBudgetEvaluator", "MemoryBudgetError"]

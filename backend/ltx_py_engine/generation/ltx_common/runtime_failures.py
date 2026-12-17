from __future__ import annotations

from typing import Any

from ...contracts.engine_adapter_types import EngineCancelled, EngineExecutionError


def classify_ltx_runtime_exception(exc: BaseException, *, stage: str) -> EngineExecutionError | None:
    """Map typed accelerator OOM failures to the product VRAM error without message guessing."""

    if isinstance(exc, EngineCancelled):
        return None
    if isinstance(exc, EngineExecutionError):
        return exc
    try:
        import torch
    except Exception:
        return None
    oom_type: Any = getattr(torch, "OutOfMemoryError", None)
    if isinstance(oom_type, type) and isinstance(exc, oom_type):
        return EngineExecutionError("RESOURCE_VRAM_OOM", stage=stage)
    return None


__all__ = ["classify_ltx_runtime_exception"]

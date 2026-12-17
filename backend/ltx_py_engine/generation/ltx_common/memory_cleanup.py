from __future__ import annotations

import gc
from typing import Callable, Iterable


class MemoryCleanupCoordinator:
    """One cleanup path used by success, cancellation and failure."""

    def __init__(self, resources: Callable[[], Iterable[object]], *, cache_clearer: Callable[[], None] | None = None) -> None:
        self._resources = resources
        self._cache_clearer = cache_clearer or self._default_cache_clearer

    @staticmethod
    def _default_cache_clearer() -> None:
        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
                try:
                    torch.cuda.ipc_collect()
                except Exception:
                    pass
        except Exception:
            pass

    def clear_cache(self) -> None:
        self._cache_clearer()

    def cleanup(self) -> None:
        errors: list[str] = []
        for resource in reversed(tuple(self._resources())):
            try:
                resource.unload()
            except Exception as exc:
                errors.append(f"{getattr(resource, 'role', 'unknown')}: {exc}")
        self._cache_clearer()
        if errors:
            raise RuntimeError("8GB memory cleanup failed: " + "; ".join(errors))


__all__ = ["MemoryCleanupCoordinator"]

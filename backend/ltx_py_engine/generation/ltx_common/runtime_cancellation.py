from __future__ import annotations

from contextlib import contextmanager
from functools import wraps
import importlib
import inspect
import threading
from typing import Any, Callable, Iterator

from ...contracts.engine_adapter_types import EngineCancelled


class GenerationCancelled(EngineCancelled):
    """Raised when a product cancellation request reaches an active generation stage."""


class CancellationGuard:
    def __init__(
        self,
        *,
        cancel_token: dict[str, Any] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
        on_check: Callable[[str, int | None], None] | None = None,
    ) -> None:
        self.cancel_token = cancel_token if cancel_token is not None else {}
        self.is_cancelled = is_cancelled
        self.on_check = on_check

    def cancelled(self) -> bool:
        if bool(self.cancel_token.get("cancelled")):
            return True
        return bool(self.is_cancelled()) if self.is_cancelled is not None else False

    def check(self, stage: str, step: int | None = None) -> None:
        if self.on_check is not None:
            self.on_check(stage, step)
        if self.cancelled():
            suffix = f" at step {step}" if step is not None else ""
            raise GenerationCancelled(f"generation cancelled during {stage}{suffix}")

    def diffusers_callback(
        self,
        _pipeline: Any,
        step_index: int,
        _timestep: Any,
        callback_kwargs: dict[str, Any],
    ) -> dict[str, Any]:
        self.check("sampling", int(step_index))
        return callback_kwargs


_PATCH_LOCK = threading.RLock()


def _checked_callable(
    original: Callable[..., Any],
    *,
    guard: CancellationGuard,
    stage: str,
    progress: Callable[[str, int], None] | None,
) -> Callable[..., Any]:
    signature = inspect.signature(original)

    @wraps(original)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        guard.check(stage)
        try:
            bound = signature.bind_partial(*args, **kwargs)
        except TypeError:
            result = original(*args, **kwargs)
            guard.check(stage)
            return result

        denoiser_name = next(
            (
                name
                for name in ("denoiser", "denoise_fn", "model_fn", "model")
                if name in bound.arguments and callable(bound.arguments[name])
            ),
            None,
        )
        if denoiser_name is None:
            result = original(*args, **kwargs)
            guard.check(stage)
            return result

        denoiser = bound.arguments[denoiser_name]
        counter = 0

        @wraps(denoiser)
        def checked_denoiser(*inner_args: Any, **inner_kwargs: Any) -> Any:
            nonlocal counter
            guard.check(stage, counter)
            if progress is not None:
                progress(stage, counter)
            result = denoiser(*inner_args, **inner_kwargs)
            guard.check(stage, counter)
            counter += 1
            return result

        bound.arguments[denoiser_name] = checked_denoiser
        result = original(*bound.args, **bound.kwargs)
        guard.check(stage, counter)
        return result

    return wrapper


@contextmanager
def cancellable_ltx_sampler_loops(
    guard: CancellationGuard,
    *,
    progress: Callable[[str, int], None] | None = None,
) -> Iterator[None]:
    """Patch the official LTX sampler loop entry points for cooperative per-step cancellation.

    LTX Desktop's pipeline imports sampler functions into more than one module. This context
    replaces every loaded denoising-loop entry point and restores it in all exit paths.
    """

    patched: list[tuple[Any, str, Any]] = []
    with _PATCH_LOCK:
        for module_name in ("ltx_pipelines.utils.samplers", "ltx_pipelines.utils.blocks"):
            try:
                module = importlib.import_module(module_name)
            except ImportError:
                continue
            for name in dir(module):
                if "denoising_loop" not in name:
                    continue
                original = getattr(module, name)
                if not callable(original):
                    continue
                patched.append((module, name, original))
                setattr(
                    module,
                    name,
                    _checked_callable(
                        original,
                        guard=guard,
                        stage=name.replace("_denoising_loop", "") or "sampling",
                        progress=progress,
                    ),
                )
        try:
            guard.check("pipeline-start")
            yield
            guard.check("pipeline-finish")
        finally:
            for module, name, original in reversed(patched):
                setattr(module, name, original)


__all__ = [
    "CancellationGuard",
    "GenerationCancelled",
    "cancellable_ltx_sampler_loops",
]

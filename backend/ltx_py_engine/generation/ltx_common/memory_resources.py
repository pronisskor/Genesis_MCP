from __future__ import annotations

from dataclasses import dataclass
import gc
from typing import Any, Callable, Iterable, cast


def _clear_cuda_cache() -> None:
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def module_nbytes(value: Any) -> int:
    total = 0
    parameters = getattr(value, "parameters", None)
    if callable(parameters):
        try:
            for tensor in cast(Iterable[Any], parameters()):
                stored = getattr(tensor, "nbytes", None)
                total += int(stored) if stored is not None else int(tensor.numel()) * int(tensor.element_size())
                params = getattr(tensor, "_params", None)
                for name in ("scale", "block_scale"):
                    scale = getattr(params, name, None)
                    if scale is not None:
                        total += int(scale.nbytes)
        except Exception:
            pass
    buffers = getattr(value, "buffers", None)
    if callable(buffers):
        try:
            for tensor in cast(Iterable[Any], buffers()):
                stored = getattr(tensor, "nbytes", None)
                total += int(stored) if stored is not None else int(tensor.numel()) * int(tensor.element_size())
                params = getattr(tensor, "_params", None)
                for name in ("scale", "block_scale"):
                    scale = getattr(params, name, None)
                    if scale is not None:
                        total += int(scale.nbytes)
        except Exception:
            pass
    return total


def _offload_groups(value: Any, *, move: bool) -> bool:
    """Use the group owner's CPU storage instead of an ignored model.to()."""
    modules = getattr(value, "modules", None)
    if not callable(modules):
        return False
    groups = {}
    for module in modules():
        registry = getattr(module, "_diffusers_hook", None)
        hook = registry.get_hook("group_offloading") if registry is not None else None
        group = getattr(hook, "group", None)
        if group is not None:
            groups[id(group)] = group
    if not groups:
        return False
    if move:
        # A failed forward can leave a prefetched group on the side stream.
        # Finish its copies/consumers before restoring the owner's CPU tensors.
        for group in groups.values():
            if group.stream is not None:
                group.stream.synchronize()
        if any(str(group.onload_device).startswith("cuda") for group in groups.values()):
            import torch
            if torch.cuda.is_initialized():
                torch.cuda.synchronize()
        for group in groups.values():
            group.offload_()
    return True


@dataclass(slots=True)
class FileBackedResource:
    role: str
    path: str
    cpu_bytes: int
    gpu_bytes: int = 0

    @property
    def connected(self) -> bool:
        return bool(self.path)

    def move_to_cpu(self) -> None:
        return None

    def move_to_gpu(self) -> None:
        return None

    def unload(self) -> None:
        return None


class LazyTorchResource:
    """Own one real model object and its CPU/GPU/unload lifecycle."""

    def __init__(
        self,
        role: str,
        loader: Callable[[], Any],
        *,
        cpu_bytes: int,
        gpu_bytes: int,
        device: str = "cuda",
        on_unload: Callable[[Any], None] | None = None,
        connected_probe: Callable[[], bool] | None = None,
    ) -> None:
        if not role:
            raise ValueError("resource role is required")
        if cpu_bytes < 0 or gpu_bytes < 0:
            raise ValueError("resource byte estimates must be non-negative")
        self.role = role
        self._loader = loader
        self.cpu_bytes = int(cpu_bytes)
        self.gpu_bytes = int(gpu_bytes)
        self.device = device
        self._on_unload = on_unload
        self._connected_probe = connected_probe
        self._value: Any | None = None
        self._state = "unloaded"

    @property
    def connected(self) -> bool:
        if not callable(self._loader):
            return False
        if self._connected_probe is None:
            return True
        try:
            return bool(self._connected_probe())
        except Exception:
            return False

    @property
    def loaded(self) -> bool:
        return self._value is not None

    @property
    def state(self) -> str:
        return self._state

    def get(self) -> Any:
        if self._value is None:
            self._value = self._loader()
            measured = module_nbytes(self._value)
            if measured > 0:
                self.cpu_bytes = max(self.cpu_bytes, measured)
                self.gpu_bytes = max(self.gpu_bytes, measured)
            self._state = "cpu"
        return self._value

    def move_to_cpu(self) -> None:
        if self._value is None:
            self._state = "unloaded"
            return
        if not _offload_groups(self._value, move=True):
            mover = getattr(self._value, "to", None)
            if callable(mover):
                mover("cpu")
        self._state = "cpu"
        _clear_cuda_cache()

    def move_to_gpu(self) -> None:
        value = self.get()
        if _offload_groups(value, move=False):
            self._state = "offloaded"
            return
        mover = getattr(value, "to", None)
        if not callable(mover):
            raise RuntimeError(f"resource cannot move to GPU: {self.role}")
        mover(self.device)
        self._state = "gpu"

    def unload(self) -> None:
        value = self._value
        mover = None
        try:
            if value is not None:
                if self._on_unload is not None:
                    self._on_unload(value)
                elif not _offload_groups(value, move=True):
                    mover = getattr(value, "to", None)
                    if callable(mover):
                        mover("cpu")
        finally:
            self._value = None
            self._state = "unloaded"
            mover = None
            del value
            _clear_cuda_cache()


class ResourceRegistry:
    def __init__(self) -> None:
        self._resources: dict[str, Any] = {}

    def register(self, resource: Any, *, replace: bool = False) -> None:
        role = str(getattr(resource, "role", ""))
        if not role:
            raise ValueError("memory resource role is required")
        if role in self._resources and not replace:
            raise ValueError(f"memory resource already registered: {role}")
        if int(getattr(resource, "cpu_bytes", -1)) < 0 or int(getattr(resource, "gpu_bytes", -1)) < 0:
            raise ValueError(f"memory resource byte estimate must be non-negative: {role}")
        self._resources[role] = resource

    def unregister(self, role: str, *, unload: bool = True) -> None:
        resource = self._resources.pop(role, None)
        if resource is not None and unload:
            resource.unload()

    def get(self, role: str) -> Any:
        try:
            return self._resources[role]
        except KeyError as exc:
            raise KeyError(f"memory resource is not registered: {role}") from exc

    def roles(self) -> tuple[str, ...]:
        return tuple(sorted(self._resources))

    def connected_roles(self) -> tuple[str, ...]:
        return tuple(sorted(role for role, value in self._resources.items() if bool(getattr(value, "connected", False))))

    def values(self) -> tuple[Any, ...]:
        return tuple(self._resources.values())


__all__ = [
    "FileBackedResource",
    "LazyTorchResource",
    "ResourceRegistry",
    "module_nbytes",
]

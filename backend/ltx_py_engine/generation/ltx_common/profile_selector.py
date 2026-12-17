from __future__ import annotations

from dataclasses import dataclass

from .memory_probe import LocalMemoryProbe, MemoryProbe

_GIB = 1024**3


@dataclass(frozen=True, slots=True)
class AutoProfileCapacity:
    profile: str
    dedicated_gpu_total_bytes: int
    reported_gib: int


class AutoProfileSelector:
    """Resolve the highest LTX profile the dedicated GPU can actually represent."""

    def __init__(self, probe: MemoryProbe | None = None) -> None:
        self._probe = probe or LocalMemoryProbe()

    def capacity(self) -> AutoProfileCapacity:
        snapshot = self._probe.snapshot()
        total = snapshot.dedicated_gpu_total_bytes
        if total is None or int(total) <= 0:
            raise ValueError("auto LTX profile requires dedicated GPU memory telemetry")
        total = int(total)
        reported_gib = int((total + (_GIB // 2)) // _GIB)
        if reported_gib >= 16:
            profile = "16gb"
        elif reported_gib >= 12:
            profile = "12gb"
        elif reported_gib >= 8:
            profile = "8gb"
        else:
            raise ValueError("auto LTX profile requires at least 8GB of dedicated GPU memory")
        return AutoProfileCapacity(profile, total, reported_gib)

    def candidates(self) -> tuple[tuple[str, str], ...]:
        profile = self.capacity().profile
        if profile == "16gb":
            return (("12gb", "ltx-8gb-gguf"), ("8gb", "ltx-8gb-gguf"))
        if profile == "12gb":
            return (("12gb", "ltx-8gb-gguf"), ("8gb", "ltx-8gb-gguf"))
        return (("8gb", "ltx-8gb-gguf"),)


__all__ = ["AutoProfileCapacity", "AutoProfileSelector"]

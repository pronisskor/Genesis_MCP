from __future__ import annotations

import os
import platform
from typing import Any, Callable, Protocol

from .memory_types import MemorySnapshot


class MemoryProbe(Protocol):
    def snapshot(self) -> MemorySnapshot: ...


class StaticMemoryProbe:
    def __init__(self, snapshot: MemorySnapshot) -> None:
        self._snapshot = snapshot

    def snapshot(self) -> MemorySnapshot:
        return self._snapshot


class LocalMemoryProbe:
    """Collect dedicated GPU, shared GPU, RAM and pagefile values without guessing."""

    def __init__(self, *, shared_gpu_provider: Callable[[], tuple[int | None, int | None]] | None = None) -> None:
        self._shared_gpu_provider = shared_gpu_provider

    @staticmethod
    def _system_memory() -> tuple[int | None, int | None, int | None, int | None, str]:
        try:
            import psutil  # type: ignore

            virtual = psutil.virtual_memory()
            swap = psutil.swap_memory()
            return int(virtual.total), int(virtual.available), int(swap.total), int(swap.free), "psutil"
        except Exception:
            pass
        if hasattr(os, "sysconf"):
            try:
                page_size = int(os.sysconf("SC_PAGE_SIZE"))
                total_pages = int(os.sysconf("SC_PHYS_PAGES"))
                avail_pages = int(os.sysconf("SC_AVPHYS_PAGES"))
                return page_size * total_pages, page_size * avail_pages, None, None, "sysconf"
            except (OSError, ValueError):
                pass
        return None, None, None, None, "unavailable"

    @staticmethod
    def _cuda_memory() -> tuple[int | None, int | None, str]:
        try:
            import torch

            if not torch.cuda.is_available():
                return None, None, "cuda-unavailable"
            free, total = torch.cuda.mem_get_info()
            return int(total), int(free), "torch.cuda"
        except Exception:
            return None, None, "cuda-unavailable"

    @staticmethod
    def _windows_dxgi_shared_memory() -> tuple[int | None, int | None]:
        if platform.system() != "Windows":
            return None, None
        try:
            import ctypes
            from ctypes import wintypes
            import uuid

            class GUID(ctypes.Structure):
                _fields_ = [
                    ("Data1", wintypes.DWORD),
                    ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD),
                    ("Data4", ctypes.c_ubyte * 8),
                ]

                @classmethod
                def parse(cls, value: str) -> "GUID":
                    return cls.from_buffer_copy(uuid.UUID(value).bytes_le)

            class QueryInfo(ctypes.Structure):
                _fields_ = [
                    ("Budget", ctypes.c_uint64),
                    ("CurrentUsage", ctypes.c_uint64),
                    ("AvailableForReservation", ctypes.c_uint64),
                    ("CurrentReservation", ctypes.c_uint64),
                ]

            dxgi = ctypes.WinDLL("dxgi")
            create_factory = dxgi.CreateDXGIFactory1
            create_factory.argtypes = [ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
            create_factory.restype = ctypes.c_long
            factory = ctypes.c_void_p()
            if create_factory(ctypes.byref(GUID.parse("770AAE78-F26F-4DBA-A829-253C83D1B387")), ctypes.byref(factory)) < 0:
                return None, None
            if not factory.value:
                return None, None

            def method(pointer: ctypes.c_void_p, index: int, restype: Any, *argtypes: Any) -> Any:
                vtable = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtable[index])

            release_factory = method(factory, 2, ctypes.c_ulong)
            enum_adapters = method(factory, 12, ctypes.c_long, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p))
            best: tuple[int, int, int] | None = None
            try:
                index = 0
                while True:
                    adapter = ctypes.c_void_p()
                    if int(enum_adapters(factory, index, ctypes.byref(adapter))) != 0 or not adapter.value:
                        break
                    index += 1
                    release_adapter = method(adapter, 2, ctypes.c_ulong)
                    query_interface = method(adapter, 0, ctypes.c_long, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))
                    adapter3 = ctypes.c_void_p()
                    try:
                        iid_adapter3 = GUID.parse("645967A4-1392-4310-A798-8053CE3E93FD")
                        if int(query_interface(adapter, ctypes.byref(iid_adapter3), ctypes.byref(adapter3))) < 0:
                            continue
                        if not adapter3.value:
                            continue
                        release_adapter3 = method(adapter3, 2, ctypes.c_ulong)
                        query_memory = method(adapter3, 14, ctypes.c_long, ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(QueryInfo))
                        local = QueryInfo()
                        shared = QueryInfo()
                        try:
                            if int(query_memory(adapter3, 0, 0, ctypes.byref(local))) < 0:
                                continue
                            if int(query_memory(adapter3, 0, 1, ctypes.byref(shared))) < 0:
                                continue
                            candidate = (
                                int(local.Budget),
                                int(shared.Budget),
                                max(0, int(shared.Budget) - int(shared.CurrentUsage)),
                            )
                            if best is None or candidate[0] > best[0]:
                                best = candidate
                        finally:
                            release_adapter3(adapter3)
                    finally:
                        release_adapter(adapter)
            finally:
                release_factory(factory)
            return (None, None) if best is None else (best[1], best[2])
        except Exception:
            return None, None

    def snapshot(self) -> MemorySnapshot:
        gpu_total, gpu_free, gpu_source = self._cuda_memory()
        ram_total, ram_available, page_total, page_available, ram_source = self._system_memory()
        shared_total: int | None = None
        shared_free: int | None = None
        shared_source = "shared-gpu-unavailable"
        if self._shared_gpu_provider is not None:
            try:
                shared_total, shared_free = self._shared_gpu_provider()
                shared_source = "shared-gpu-provider"
            except Exception:
                shared_total = shared_free = None
        elif platform.system() == "Windows":
            shared_total, shared_free = self._windows_dxgi_shared_memory()
            if shared_total is not None:
                shared_source = "dxgi-nonlocal"
        return MemorySnapshot(
            dedicated_gpu_total_bytes=gpu_total,
            dedicated_gpu_free_bytes=gpu_free,
            shared_gpu_total_bytes=shared_total,
            shared_gpu_free_bytes=shared_free,
            system_ram_total_bytes=ram_total,
            system_ram_available_bytes=ram_available,
            pagefile_total_bytes=page_total,
            pagefile_available_bytes=page_available,
            source=f"{gpu_source}+{ram_source}+{shared_source}+{platform.system().lower()}",
        )


__all__ = ["LocalMemoryProbe", "MemoryProbe", "StaticMemoryProbe"]

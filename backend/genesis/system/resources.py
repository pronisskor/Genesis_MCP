"""Windows counters and optional driver sensors. No inference imports or CUDA contexts."""
import ctypes
from datetime import datetime, timezone
import math
import re
import sys
import threading
import time
from uuid import UUID
from genesis.contracts.resources import GpuResources, ResourceSnapshot
from genesis.system.temperatures import NvmlTemperatures


def cpu_percent(previous, current):
    if previous is None:
        return None
    idle, kernel, user = (right - left for left, right in zip(previous, current))
    total = kernel + user  # Windows kernel time already includes idle.
    if min(idle, kernel, user) < 0 or total <= 0 or idle > total:
        return None
    return 100 * (total - idle) / total


_INSTANCE = re.compile(r'luid_0x([0-9a-f]+)_0x([0-9a-f]+)_phys_(\d+)', re.I)
_ENGINE = re.compile(r'_eng_(\d+)(?:_|$)', re.I)


def instance_adapter(name):
    found = _INSTANCE.search(name)
    if not found:
        return None
    return f'{int(found[1], 16):08x}:{int(found[2], 16):08x}', int(found[3])


def aggregate_gpu(adapter, engines, dedicated, shared, *, warmed=True):
    """Keep one selected LUID; sum processes on an engine, then take busiest."""
    luid = adapter['luid']
    rows = [row for rows in (engines, dedicated, shared) for row in rows
            if (identity := instance_adapter(row[0])) and identity[0] == luid]
    nodes = {instance_adapter(row[0])[1] for row in rows}
    result = GpuResources(adapter_id=luid, name=adapter['name'],
        dedicated_total_bytes=adapter.get('dedicated_total_bytes'), shared_limit_bytes=adapter.get('shared_limit_bytes'))
    if len(nodes) > 1:
        return result, ['gpu_nodes_ambiguous']
    errors = []
    def memory(values):
        matches = [value for name, value in values if (identity := instance_adapter(name)) and identity[0] == luid
                   and isinstance(value, (int, float)) and math.isfinite(value) and value >= 0]
        # Adapter memory is already global. Duplicate counters are not summed.
        return int(matches[0]) if len(matches) == 1 else None
    result.dedicated_used_bytes = memory(dedicated)
    result.shared_used_bytes = memory(shared)
    if result.dedicated_used_bytes is None:
        errors.append('gpu_dedicated_unavailable')
    if result.shared_used_bytes is None:
        errors.append('gpu_shared_unavailable')
    grouped = {}
    for name, value in engines:
        identity, engine = instance_adapter(name), _ENGINE.search(name)
        if identity and identity[0] == luid and engine and math.isfinite(value) and value >= 0:
            key = (identity[1], engine[1])
            grouped[key] = grouped.get(key, 0) + value
    if warmed and grouped:
        result.utilization_percent = min(100., max(grouped.values()))
    else:
        errors.append('gpu_utilization_warming_up' if not warmed else 'gpu_utilization_unavailable')
    return result, errors


def _dxgi_adapters():
    """Only enumerate adapter descriptors; never create a D3D/CUDA device."""
    DWORD, UINT, HRESULT = ctypes.c_ulong, ctypes.c_uint, ctypes.c_long
    class Luid(ctypes.Structure):
        _fields_ = [('low', DWORD), ('high', ctypes.c_long)]
    class Desc(ctypes.Structure):
        _fields_ = [('name', ctypes.c_wchar * 128), ('vendor', UINT), ('device', UINT), ('subsystem', UINT),
            ('revision', UINT), ('dedicated', ctypes.c_size_t), ('dedicated_system', ctypes.c_size_t),
            ('shared', ctypes.c_size_t), ('luid', Luid)]
    class Guid(ctypes.Structure):
        _fields_ = [('data', ctypes.c_ubyte * 16)]
    def method(pointer, index, result, *arguments):
        table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        return ctypes.WINFUNCTYPE(result, ctypes.c_void_p, *arguments)(table[index])
    factory = ctypes.c_void_p()
    guid = Guid((ctypes.c_ubyte * 16).from_buffer_copy(UUID('770aae78-f26f-4dba-a829-253c83d1b387').bytes_le))
    library = ctypes.WinDLL('dxgi', use_last_error=True)
    create = library.CreateDXGIFactory1
    create.argtypes, create.restype = [ctypes.POINTER(Guid), ctypes.POINTER(ctypes.c_void_p)], HRESULT
    if create(ctypes.byref(guid), ctypes.byref(factory)) < 0:
        raise OSError('DXGI factory unavailable')
    adapters = []
    try:
        enumerate_adapter = method(factory, 12, HRESULT, UINT, ctypes.POINTER(ctypes.c_void_p))
        for index in range(32):
            adapter = ctypes.c_void_p()
            status = enumerate_adapter(factory, index, ctypes.byref(adapter))
            if status & 0xffffffff == 0x887a0002:
                break
            if status < 0:
                raise OSError('DXGI enumeration unavailable')
            try:
                desc = Desc()
                if method(adapter, 8, HRESULT, ctypes.POINTER(Desc))(adapter, ctypes.byref(desc)) >= 0 and desc.vendor == 0x10de:
                    adapters.append({'luid': f'{desc.luid.high & 0xffffffff:08x}:{desc.luid.low:08x}',
                        'name': desc.name, 'dedicated_total_bytes': desc.dedicated, 'shared_limit_bytes': desc.shared})
            finally:
                method(adapter, 2, ctypes.c_ulong)(adapter)
    finally:
        method(factory, 2, ctypes.c_ulong)(factory)
    return adapters


class _Pdh:
    PATHS = {'engines': r'\GPU Engine(*)\Utilization Percentage',
             'dedicated': r'\GPU Adapter Memory(*)\Dedicated Usage', 'shared': r'\GPU Adapter Memory(*)\Shared Usage'}

    def __init__(self):
        self.library = ctypes.WinDLL('pdh', use_last_error=True)
        self.query, self.handles = ctypes.c_void_p(), {}
        self.add_status, self.array_status = {}, {}
        self.collect_status = None
        DWORD, PTR = ctypes.c_ulong, ctypes.c_void_p
        signatures = {
            'PdhOpenQueryW': ([ctypes.c_wchar_p, ctypes.c_size_t, ctypes.POINTER(PTR)], DWORD),
            'PdhAddEnglishCounterW': ([PTR, ctypes.c_wchar_p, ctypes.c_size_t, ctypes.POINTER(PTR)], DWORD),
            'PdhCollectQueryData': ([PTR], DWORD),
            'PdhGetFormattedCounterArrayW': ([PTR, DWORD, ctypes.POINTER(DWORD), ctypes.POINTER(DWORD), PTR], DWORD),
            'PdhCloseQuery': ([PTR], DWORD),
        }
        for name, (arguments, result) in signatures.items():
            function = getattr(self.library, name)
            function.argtypes, function.restype = arguments, result
        if self.library.PdhOpenQueryW(None, 0, ctypes.byref(self.query)):
            raise OSError('PDH query unavailable')
        for name, path in self.PATHS.items():
            handle = PTR()
            status = self.library.PdhAddEnglishCounterW(self.query, path, 0, ctypes.byref(handle))
            self.add_status[name] = status
            if not status:
                self.handles[name] = handle
        self.samples = 0

    def _values(self, name):
        handle = self.handles.get(name)
        if handle is None:
            return []
        class Number(ctypes.Union):
            _fields_ = [('integer', ctypes.c_longlong), ('real', ctypes.c_double)]
        class Value(ctypes.Structure):
            _fields_ = [('status', ctypes.c_ulong), ('number', Number)]
        class Item(ctypes.Structure):
            _fields_ = [('name', ctypes.c_wchar_p), ('value', Value)]
        # Reset size to zero for each attempt: dynamic instance growth can race sizing.
        for _ in range(3):
            size, count = ctypes.c_ulong(), ctypes.c_ulong()
            format_ = 0x200 if name == 'engines' else 0x400 | 0x1000
            status = self.library.PdhGetFormattedCounterArrayW(handle, format_, ctypes.byref(size), ctypes.byref(count), None)
            self.array_status[name] = {'sizing': status, 'read': None}
            if status != 0x800007d2 or not 0 < size.value <= 16 * 1024**2:
                return []
            buffer = ctypes.create_string_buffer(size.value)
            status = self.library.PdhGetFormattedCounterArrayW(handle, format_, ctypes.byref(size), ctypes.byref(count), buffer)
            self.array_status[name]['read'] = status
            if status == 0x800007d2:
                continue
            if status:
                return []
            items = ctypes.cast(buffer, ctypes.POINTER(Item))
            return [(items[i].name, items[i].value.number.real if name == 'engines' else items[i].value.number.integer)
                    for i in range(count.value) if items[i].value.status in (0, 1) and items[i].name]
        return []

    def sample(self):
        self.collect_status = self.library.PdhCollectQueryData(self.query)
        if self.collect_status:
            self.samples = 0
            return {name: [] for name in self.PATHS}, False
        self.samples += 1
        return {name: self._values(name) for name in self.PATHS}, self.samples > 1

    def close(self):
        if self.query:
            self.library.PdhCloseQuery(self.query)
            self.query = ctypes.c_void_p()


class WindowsResources:
    def __init__(self):
        if sys.platform != 'win32':
            raise OSError('Windows counters unavailable')
        class FileTime(ctypes.Structure):
            _fields_ = [('low', ctypes.c_ulong), ('high', ctypes.c_ulong)]
        class Memory(ctypes.Structure):
            _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong),
                *[(name, ctypes.c_ulonglong) for name in ('total', 'available', 'commit', 'available_commit',
                    'virtual', 'available_virtual', 'extended')]]
        self.FileTime, self.Memory = FileTime, Memory
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        self.kernel.GetSystemTimes.argtypes = [ctypes.POINTER(FileTime)] * 3
        self.kernel.GetSystemTimes.restype = ctypes.c_int
        self.kernel.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(Memory)]
        self.kernel.GlobalMemoryStatusEx.restype = ctypes.c_int
        self.kernel.GetActiveProcessorCount.argtypes = [ctypes.c_ushort]
        self.kernel.GetActiveProcessorCount.restype = ctypes.c_ulong
        self.cpu_supported = self.kernel.GetActiveProcessorCount(0xffff) <= 64
        self.previous = None
        self.adapter, self.pdh = None, None
        self.temperatures = None
        self.gpu_error = 'gpu_adapter_unavailable'
        try:
            adapters = _dxgi_adapters()
            if len(adapters) == 1:
                self.adapter = adapters[0]
            elif len(adapters) > 1:
                self.gpu_error = 'gpu_adapter_ambiguous'
        except Exception:
            pass
        if self.adapter:
            try:
                self.pdh = _Pdh()
            except Exception:
                self.gpu_error = 'gpu_counters_unavailable'
            self.temperatures = NvmlTemperatures(self.adapter)

    def sample(self):
        result = ResourceSnapshot(status='partial')
        result.temperature_unavailable = ['cpu_temperature_unsupported', 'ram_temperature_unsupported',
                                          'vram_temperature_unsupported']
        cpu_error = 'cpu_warming_up' if self.cpu_supported else 'cpu_groups_unsupported'
        if self.cpu_supported:
            values = [self.FileTime() for _ in range(3)]
            if self.kernel.GetSystemTimes(*(ctypes.byref(value) for value in values)):
                current = tuple((value.high << 32) | value.low for value in values)
                result.cpu_percent = cpu_percent(self.previous, current)
                self.previous = current
            else:
                self.previous = None
                cpu_error = 'cpu_unavailable'
        if result.cpu_percent is None:
            result.unavailable.append(cpu_error)
        memory = self.Memory()
        memory.length = ctypes.sizeof(memory)
        if self.kernel.GlobalMemoryStatusEx(ctypes.byref(memory)) and 0 <= memory.available <= memory.total and memory.total > 0:
            result.ram_total_bytes = memory.total
            result.ram_used_bytes = memory.total - memory.available
            result.ram_percent = 100 * result.ram_used_bytes / memory.total
        else:
            result.unavailable.append('ram_unavailable')
        if self.adapter:
            result.selected_gpu_id = self.adapter['luid']
            try:
                counters, warmed = self.pdh.sample() if self.pdh else ({name: [] for name in _Pdh.PATHS}, False)
                gpu, errors = aggregate_gpu(self.adapter, **counters, warmed=warmed)
                if not self.pdh or self.pdh.collect_status or 'engines' not in self.pdh.handles:
                    errors = [error for error in errors if error != 'gpu_utilization_warming_up']
                    errors.append('gpu_counters_unavailable')
                result.gpus = [gpu]
                result.unavailable.extend(errors)
            except Exception:
                result.gpus = [GpuResources(adapter_id=self.adapter['luid'], name=self.adapter['name'])]
                result.unavailable.append('gpu_counters_unavailable')
        else:
            result.unavailable.append(self.gpu_error)
        temperatures = getattr(self, 'temperatures', None)
        if result.gpus and temperatures:
            try:
                temperature, errors = temperatures.sample()
                result.gpus[0].temperature_c = temperature
                result.gpus[0].temperature_source = 'nvidia_nvml' if temperature is not None else None
                result.temperature_unavailable.extend(errors)
            except Exception:
                result.temperature_unavailable.append('gpu_temperature_query_unavailable')
        else:
            result.temperature_unavailable.append('gpu_temperature_adapter_unavailable')
        result.status = 'ready' if not result.unavailable else 'partial'
        return result

    def close(self):
        try:
            if self.pdh:
                self.pdh.close()
        finally:
            if getattr(self, 'temperatures', None):
                self.temperatures.close()


class ResourceCollector:
    def __init__(self, provider_factory=WindowsResources, *, interval=1., clock=time.monotonic):
        self.provider_factory, self.interval, self.clock = provider_factory, interval, clock
        self.lock, self.stop = threading.Lock(), threading.Event()
        self.thread = None
        self.latest, self.sampled_mono = ResourceSnapshot(interval_ms=round(interval * 1000)), None

    def start(self):
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            self.stop.clear()
            self.thread = threading.Thread(target=self._run, name='genesis-resources', daemon=True)
            self.thread.start()

    def _run(self):
        provider = None
        try:
            while not self.stop.is_set():
                started = self.clock()
                try:
                    if provider is None:
                        provider = self.provider_factory()
                    sample = provider.sample()
                except Exception:
                    sample = ResourceSnapshot(status='unavailable', unavailable=['collector_unavailable'])
                sample.sampled_at = datetime.now(timezone.utc).isoformat()
                sample.interval_ms = round(self.interval * 1000)
                with self.lock:
                    self.latest, self.sampled_mono = sample, self.clock()
                self.stop.wait(max(.01, self.interval - (self.clock() - started)))
        finally:
            if provider is not None:
                try:
                    provider.close()
                except Exception:
                    pass

    def snapshot(self):
        with self.lock:
            result = self.latest.model_copy(deep=True)
            result.age_ms = None if self.sampled_mono is None else max(0, round((self.clock() - self.sampled_mono) * 1000))
        if result.age_ms is not None and result.age_ms > max(5000, result.interval_ms * 5):
            result.status = 'stale'
            result.cpu_percent = result.ram_used_bytes = result.ram_percent = None
            result.cpu_temperature_c = result.ram_temperature_c = None
            for gpu in result.gpus:
                gpu.utilization_percent = gpu.dedicated_used_bytes = gpu.shared_used_bytes = None
                gpu.temperature_c = gpu.memory_temperature_c = gpu.temperature_source = None
        return result

    def close(self):
        self.stop.set()
        thread = self.thread
        if thread:
            thread.join(timeout=3)

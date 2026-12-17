"""Optional NVIDIA driver sensor queries; no inference imports or subprocesses."""
import ctypes
import os
from pathlib import Path


class _TemperatureV(ctypes.Structure):
    _fields_ = [('version', ctypes.c_uint), ('sensorType', ctypes.c_uint), ('temperature', ctypes.c_int)]


def _load_nvml():
    """Load only installed driver libraries, without changing the DLL search path."""
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    directory = kernel.GetSystemDirectoryW
    directory.argtypes, directory.restype = [ctypes.c_wchar_p, ctypes.c_uint], ctypes.c_uint
    buffer = ctypes.create_unicode_buffer(32768)
    length = directory(buffer, len(buffer))
    paths = [Path(buffer.value) / 'nvml.dll'] if 0 < length < len(buffer) else []
    program_files = os.environ.get('ProgramW6432')
    if program_files and Path(program_files).is_absolute():
        paths.append(Path(program_files) / 'NVIDIA Corporation' / 'NVSMI' / 'nvml.dll')
    for path in paths:
        try:
            # NVML uses cdecl. Dependencies are restricted to its directory and System32.
            return ctypes.CDLL(str(path), winmode=0x100 | 0x800)
        except OSError:
            continue
    raise OSError('NVIDIA sensor library unavailable')


def _reason(status):
    return {3: 'gpu_temperature_unsupported', 4: 'gpu_temperature_permission_denied',
            9: 'gpu_temperature_driver_unavailable', 15: 'gpu_temperature_gpu_lost'}.get(
                status, 'gpu_temperature_query_unavailable')


def _normalized_name(name):
    return ' '.join(name.split()).casefold()


class NvmlTemperatures:
    """Read the GPU core sensor only when it unambiguously matches the DXGI GPU."""
    def __init__(self, adapter, *, loader=None):
        self.library, self.handle = None, ctypes.c_void_p()
        self.initialized, self.closed = False, False
        self.error = 'gpu_temperature_library_unavailable'
        try:
            self.library = (loader or _load_nvml)()
        except Exception:
            return
        try:
            pointer = ctypes.POINTER
            signatures = {
                'nvmlInit_v2': [], 'nvmlShutdown': [],
                'nvmlDeviceGetCount_v2': [pointer(ctypes.c_uint)],
                'nvmlDeviceGetHandleByIndex_v2': [ctypes.c_uint, pointer(ctypes.c_void_p)],
                'nvmlDeviceGetName': [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint],
            }
            self.modern = getattr(self.library, 'nvmlDeviceGetTemperatureV', None)
            sensor = 'nvmlDeviceGetTemperatureV' if self.modern else 'nvmlDeviceGetTemperature'
            signatures[sensor] = ([ctypes.c_void_p, pointer(_TemperatureV)] if self.modern
                                  else [ctypes.c_void_p, ctypes.c_uint, pointer(ctypes.c_uint)])
            for name, arguments in signatures.items():
                function = getattr(self.library, name)
                function.argtypes, function.restype = arguments, ctypes.c_int
        except Exception:
            self.error = 'gpu_temperature_api_unavailable'
            return
        try:
            status = self.library.nvmlInit_v2()
            if status:
                self.error = _reason(status)
                return
            self.initialized = True
            count = ctypes.c_uint()
            status = self.library.nvmlDeviceGetCount_v2(ctypes.byref(count))
            if status:
                self.error = _reason(status)
                return
            if count.value != 1:
                self.error = 'gpu_temperature_adapter_ambiguous' if count.value > 1 else 'gpu_temperature_adapter_unavailable'
                return
            status = self.library.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(self.handle))
            if status:
                self.error = _reason(status)
                return
            name = ctypes.create_string_buffer(96)
            status = self.library.nvmlDeviceGetName(self.handle, name, len(name))
            if status:
                self.error = _reason(status)
                return
            selected = _normalized_name(adapter.get('name') or '')
            if not selected or selected != _normalized_name(name.value.decode('utf-8', errors='replace')):
                self.error = 'gpu_temperature_adapter_mismatch'
                return
            self.error = None
        except Exception:
            self.error = 'gpu_temperature_query_unavailable'

    def sample(self):
        if self.closed:
            return None, ['gpu_temperature_closed']
        if self.error:
            return None, [self.error]
        try:
            if self.modern:
                temperature = _TemperatureV((1 << 24) | ctypes.sizeof(_TemperatureV), 0, 0)
                status = self.modern(self.handle, ctypes.byref(temperature))
                value = temperature.temperature
            else:
                temperature = ctypes.c_uint()
                status = self.library.nvmlDeviceGetTemperature(self.handle, 0, ctypes.byref(temperature))
                value = temperature.value
            if status:
                return None, [_reason(status)]
            if not -40 <= value <= 200:
                return None, ['gpu_temperature_invalid']
            return value, []
        except Exception:
            return None, ['gpu_temperature_query_unavailable']

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.initialized:
            self.initialized = False
            try:
                self.library.nvmlShutdown()
            except Exception:
                pass

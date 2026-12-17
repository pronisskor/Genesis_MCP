"""Temperature readings must stay optional and belong to the selected adapter."""
import ctypes
import importlib.util
import sys
from types import SimpleNamespace
import unittest

from genesis.contracts.resources import GpuResources, ResourceSnapshot
from genesis.system.resources import ResourceCollector, WindowsResources


class NativeFunction:
    def __init__(self, function):
        self.function = function

    def __call__(self, *args):
        return self.function(*args)


class NvmlDriver:
    """External DLL boundary only; the real temperature provider remains in use."""
    def __init__(self, *, count=1, name='NVIDIA GeForce RTX 4060 Laptop GPU',
                 modern=True, init_status=0, read_status=0, temperature=49):
        self.initializations = self.shutdowns = self.modern_reads = self.legacy_reads = 0
        self.count, self.name = count, name
        self.init_status, self.read_status, self.temperature = init_status, read_status, temperature
        self.nvmlInit_v2 = NativeFunction(self.initialize)
        self.nvmlShutdown = NativeFunction(self.shutdown)
        self.nvmlDeviceGetCount_v2 = NativeFunction(self.get_count)
        self.nvmlDeviceGetHandleByIndex_v2 = NativeFunction(self.get_handle)
        self.nvmlDeviceGetName = NativeFunction(self.get_name)
        self.nvmlDeviceGetTemperature = NativeFunction(self.get_legacy)
        if modern:
            self.nvmlDeviceGetTemperatureV = NativeFunction(self.get_modern)

    def initialize(self):
        self.initializations += 1
        return self.init_status

    def shutdown(self):
        self.shutdowns += 1
        return 0

    def get_count(self, pointer):
        ctypes.cast(pointer, ctypes.POINTER(ctypes.c_uint))[0] = self.count
        return 0

    def get_handle(self, index, pointer):
        if index != 0:
            return 2
        ctypes.cast(pointer, ctypes.POINTER(ctypes.c_void_p))[0] = 1
        return 0

    def get_name(self, handle, buffer, length):
        buffer.value = self.name.encode('utf-8')
        return 0

    def get_modern(self, handle, pointer):
        self.modern_reads += 1
        fields = ctypes.cast(pointer, ctypes.POINTER(ctypes.c_uint))
        if fields[0] != 0x100000C or fields[1] != 0:
            return 2
        ctypes.cast(pointer, ctypes.POINTER(ctypes.c_int))[2] = self.temperature
        return self.read_status

    def get_legacy(self, handle, sensor, pointer):
        self.legacy_reads += 1
        if sensor != 0:
            return 2
        ctypes.cast(pointer, ctypes.POINTER(ctypes.c_uint))[0] = self.temperature
        return self.read_status


class TemperatureContractTests(unittest.TestCase):
    def test_absent_sensors_serialize_null_instead_of_invented_zero(self):
        snapshot = ResourceSnapshot(status='ready').model_dump()
        gpu = GpuResources(adapter_id='selected').model_dump()
        for name in ('cpu_temperature_c', 'ram_temperature_c'):
            self.assertIn(name, snapshot)
            self.assertIsNone(snapshot[name])
        self.assertEqual(snapshot.get('temperature_unavailable'), [])
        for name in ('temperature_c', 'memory_temperature_c', 'temperature_source'):
            self.assertIn(name, gpu)
            self.assertIsNone(gpu[name])

    def test_stale_snapshot_drops_all_temperatures_without_mutating_cache(self):
        collector = ResourceCollector(clock=lambda: 20.)
        collector.latest = ResourceSnapshot(status='ready', cpu_temperature_c=50, ram_temperature_c=30,
            gpus=[GpuResources(adapter_id='selected', temperature_c=49, memory_temperature_c=60,
                               temperature_source='nvidia_nvml')])
        collector.sampled_mono = 10.
        result = collector.snapshot().model_dump()
        self.assertEqual(result['status'], 'stale')
        self.assertIn('cpu_temperature_c', result)
        self.assertIsNone(result['cpu_temperature_c'])
        self.assertIsNone(result['ram_temperature_c'])
        self.assertIsNone(result['gpus'][0]['temperature_c'])
        self.assertIsNone(result['gpus'][0]['memory_temperature_c'])
        self.assertEqual(collector.latest.model_dump()['gpus'][0]['temperature_c'], 49)

    def test_unsupported_temperature_does_not_degrade_valid_usage(self):
        class FileTime(ctypes.Structure):
            _fields_ = [('low', ctypes.c_ulong), ('high', ctypes.c_ulong)]
        class Memory(ctypes.Structure):
            _fields_ = [('length', ctypes.c_ulong), ('total', ctypes.c_ulonglong), ('available', ctypes.c_ulonglong)]
        def system_times(*pointers):
            for pointer, value in zip(pointers, (10, 50, 50)):
                ctypes.cast(pointer, ctypes.POINTER(FileTime)).contents.low = value
            return 1
        def memory_status(pointer):
            memory = ctypes.cast(pointer, ctypes.POINTER(Memory)).contents
            memory.total, memory.available = 1000, 600
            return 1
        reader = WindowsResources.__new__(WindowsResources)
        reader.cpu_supported, reader.previous = True, (0, 0, 0)
        reader.FileTime, reader.Memory = FileTime, Memory
        reader.kernel = SimpleNamespace(GetSystemTimes=system_times, GlobalMemoryStatusEx=memory_status)
        reader.adapter = {'luid': '00000000:000000ab', 'name': 'NVIDIA test'}
        identity = 'luid_0x00000000_0x000000ab_phys_0'
        reader.pdh = SimpleNamespace(collect_status=0, handles={'engines': 1}, sample=lambda: ({
            'engines': [(f'pid_1_{identity}_eng_0_engtype_Compute', 25)],
            'dedicated': [(identity, 400)], 'shared': [(identity, 10)]}, True))
        reader.temperatures = SimpleNamespace(sample=lambda: (None, ['gpu_temperature_unsupported']))
        result = reader.sample()
        self.assertEqual(result.status, 'ready')
        self.assertEqual(result.unavailable, [])
        self.assertIn('gpu_temperature_unsupported', result.model_dump().get('temperature_unavailable', []))
        self.assertEqual(result.gpus[0].utilization_percent, 25)


class NvmlTemperatureTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.find_spec('genesis.system.temperatures')
        self.assertIsNotNone(spec, 'Optional NVML sensor provider is not implemented yet')
        from genesis.system.temperatures import NvmlTemperatures
        self.provider_type = NvmlTemperatures
        self.adapter = {'luid': 'selected', 'name': 'NVIDIA GeForce RTX 4060 Laptop GPU'}
        self.readers = []

    def tearDown(self):
        for reader in getattr(self, 'readers', []):
            reader.close()

    def reader(self, driver):
        result = self.provider_type(self.adapter, loader=lambda: driver)
        self.readers.append(result)
        return result

    def test_modern_sensor_returns_real_temperature_without_torch(self):
        imported = set(sys.modules)
        driver = NvmlDriver()
        reader = self.reader(driver)
        self.assertEqual(reader.sample(), (49, []))
        self.assertEqual(driver.modern_reads, 1)
        self.assertEqual(driver.legacy_reads, 0)
        self.assertNotIn('torch', set(sys.modules) - imported)

    def test_old_driver_without_modern_export_still_reports_temperature(self):
        driver = NvmlDriver(modern=False)
        self.assertEqual(self.reader(driver).sample(), (49, []))
        self.assertEqual(driver.legacy_reads, 1)

    def test_dll_missing_is_null_without_leaking_exception_text(self):
        def missing():
            raise OSError('private path or credential must not escape')
        reader = self.provider_type(self.adapter, loader=missing)
        self.readers.append(reader)
        value, errors = reader.sample()
        self.assertIsNone(value)
        self.assertEqual(errors, ['gpu_temperature_library_unavailable'])

    def test_two_devices_are_ambiguous_even_if_first_name_matches(self):
        driver = NvmlDriver(count=2)
        self.assertEqual(self.reader(driver).sample(), (None, ['gpu_temperature_adapter_ambiguous']))
        self.assertEqual(driver.modern_reads + driver.legacy_reads, 0)

    def test_mismatched_device_name_is_not_attached_to_selected_gpu(self):
        driver = NvmlDriver(name='NVIDIA Other GPU')
        self.assertEqual(self.reader(driver).sample(), (None, ['gpu_temperature_adapter_mismatch']))

    def test_name_matching_tolerates_case_and_whitespace(self):
        driver = NvmlDriver(name=' nvidia   geforce RTX 4060 Laptop GPU ')
        self.assertEqual(self.reader(driver).sample(), (49, []))

    def test_unsupported_read_is_null_and_does_not_fall_back_to_another_sensor(self):
        driver = NvmlDriver(read_status=3)
        self.assertEqual(self.reader(driver).sample(), (None, ['gpu_temperature_unsupported']))
        self.assertEqual(driver.legacy_reads, 0)

    def test_failed_initialization_has_no_shutdown_reference(self):
        driver = NvmlDriver(init_status=9)
        reader = self.reader(driver)
        self.assertEqual(reader.sample(), (None, ['gpu_temperature_driver_unavailable']))
        reader.close()
        self.assertEqual(driver.shutdowns, 0)

    def test_initialized_reader_is_shutdown_once_after_many_reads(self):
        driver = NvmlDriver()
        reader = self.reader(driver)
        reader.sample()
        reader.sample()
        reader.close()
        reader.close()
        self.assertEqual(driver.initializations, 1)
        self.assertEqual(driver.shutdowns, 1)
        self.assertEqual(reader.sample(), (None, ['gpu_temperature_closed']))

    def test_lost_gpu_and_implausible_values_never_become_zero_degrees(self):
        for driver, reason in ((NvmlDriver(read_status=15), 'gpu_temperature_gpu_lost'),
                               (NvmlDriver(temperature=1000), 'gpu_temperature_invalid')):
            self.assertEqual(self.reader(driver).sample(), (None, [reason]))


if __name__ == '__main__':
    unittest.main()

import sys
import ctypes
from types import SimpleNamespace
import threading
import time
import unittest
from genesis.contracts.resources import ResourceSnapshot
from genesis.system.resources import ResourceCollector, WindowsResources, aggregate_gpu, cpu_percent, instance_adapter


class ResourceTests(unittest.TestCase):
    def test_cpu_uses_system_delta_without_counting_idle_twice(self):
        self.assertIsNone(cpu_percent(None, (50, 100, 100)))
        self.assertEqual(cpu_percent((50, 100, 100), (60, 150, 150)), 90)
        self.assertEqual(cpu_percent((0, 0, 0), (10, 10, 0)), 0)
        self.assertIsNone(cpu_percent((50, 100, 100), (40, 150, 150)))
        self.assertIsNone(cpu_percent((50, 100, 100), (50, 100, 100)))

    def test_gpu_selection_filters_intel_and_groups_processes_by_engine(self):
        adapter = {'luid': '00000000:000000ab', 'name': 'NVIDIA test'}
        identity = 'luid_0x00000000_0x000000ab_phys_0'
        other = 'luid_0x00000000_0x000000ff_phys_0'
        gpu, errors = aggregate_gpu(adapter,
            [(f'pid_1_{identity}_eng_0_engtype_Compute', 40), (f'pid_2_{identity}_eng_0_engtype_Compute', 35),
             (f'pid_3_{identity}_eng_1_engtype_Copy', 60), (f'pid_4_{other}_eng_0_engtype_3D', 100)],
            [(identity, 8_000_000_000), (other, 1000)], [(identity, 0), (other, 9000)])
        self.assertEqual(gpu.utilization_percent, 75)  # Neither max(PID)=60 nor sum(engines)=135.
        self.assertEqual(gpu.dedicated_used_bytes, 8_000_000_000)
        self.assertEqual(gpu.shared_used_bytes, 0)
        self.assertEqual(errors, [])
        self.assertEqual(instance_adapter(identity), ('00000000:000000ab', 0))

    def test_gpu_missing_and_warming_up_are_null_and_not_zero(self):
        adapter = {'luid': '00000000:000000ab', 'name': 'NVIDIA test'}
        identity = 'luid_0x00000000_0x000000ab_phys_0'
        gpu, errors = aggregate_gpu(adapter, [(f'pid_1_{identity}_eng_0_engtype_Compute', 100)], [], [], warmed=False)
        self.assertIsNone(gpu.utilization_percent)
        self.assertIsNone(gpu.dedicated_used_bytes)
        self.assertIsNone(gpu.shared_used_bytes)
        self.assertIn('gpu_utilization_warming_up', errors)
        gpu, _ = aggregate_gpu(adapter, [(f'pid_1_{identity}_eng_0_engtype_Compute', 80),
            (f'pid_2_{identity}_eng_0_engtype_Compute', 40)], [(identity, 0)], [(identity, 0)])
        self.assertEqual(gpu.utilization_percent, 100)
        gpu, errors = aggregate_gpu(adapter, [], [(identity, 1), (identity.replace('phys_0', 'phys_1'), 1)], [])
        self.assertIsNone(gpu.dedicated_used_bytes)
        self.assertIn('gpu_nodes_ambiguous', errors)

    def test_collector_does_not_start_at_construction_or_import_models(self):
        constructed = []
        imported = set(sys.modules)
        class Provider:
            def __init__(self): constructed.append(True)
        collector = ResourceCollector(Provider)
        self.assertEqual(constructed, [])
        self.assertIsNone(collector.thread)
        self.assertEqual(collector.snapshot().status, 'warming_up')
        self.assertNotIn('torch', set(sys.modules) - imported)
        collector.close()

    def test_collector_one_thread_cached_copy_stale_and_close(self):
        entered, closed = threading.Event(), threading.Event()
        clock = [100.]
        class Provider:
            calls = 0
            def sample(self):
                self.calls += 1
                entered.set()
                return ResourceSnapshot(status='ready', cpu_percent=25, ram_used_bytes=40, ram_total_bytes=100)
            def close(self): closed.set()
        provider = Provider()
        collector = ResourceCollector(lambda: provider, interval=60, clock=lambda: clock[0])
        collector.start()
        thread = collector.thread
        collector.start()
        self.assertIs(collector.thread, thread)
        try:
            self.assertTrue(entered.wait(1))
            deadline = time.monotonic() + 1
            while collector.snapshot().sampled_at is None and time.monotonic() < deadline:
                time.sleep(.001)
            snapshot = collector.snapshot()
            self.assertEqual(snapshot.cpu_percent, 25)
            snapshot.cpu_percent = 99
            self.assertEqual(collector.snapshot().cpu_percent, 25)
            self.assertEqual(provider.calls, 1)
            clock[0] = 401
            self.assertEqual(collector.snapshot().status, 'stale')
            self.assertIsNone(collector.snapshot().cpu_percent)
        finally:
            collector.close()
        self.assertTrue(closed.is_set())
        self.assertFalse(thread.is_alive())

    def test_collector_failure_is_safe_unavailable_and_can_recover(self):
        recover = threading.Event()
        class Broken:
            def sample(self):
                if not recover.is_set(): raise OSError('private credential should not appear')
                return ResourceSnapshot(status='ready', cpu_percent=0)
            def close(self): pass
        collector = ResourceCollector(Broken, interval=.01)
        collector.start()
        try:
            deadline = time.monotonic() + 1
            while collector.snapshot().status == 'warming_up' and time.monotonic() < deadline:
                time.sleep(.001)
            snapshot = collector.snapshot()
            self.assertEqual(snapshot.status, 'unavailable')
            self.assertIsNone(snapshot.cpu_percent)
            self.assertEqual(snapshot.unavailable, ['collector_unavailable'])
            self.assertNotIn('private', snapshot.model_dump_json())
            recover.set()
            deadline = time.monotonic() + 1
            while collector.snapshot().status != 'ready' and time.monotonic() < deadline:
                time.sleep(.001)
            self.assertEqual(collector.snapshot().status, 'ready')
            self.assertEqual(collector.snapshot().cpu_percent, 0)
        finally:
            collector.close()

    def test_failed_native_counter_collection_is_unavailable_not_warming(self):
        class Memory(ctypes.Structure):
            _fields_ = [('length', ctypes.c_ulong)]
        reader = WindowsResources.__new__(WindowsResources)
        reader.cpu_supported = False
        reader.Memory = Memory
        reader.kernel = SimpleNamespace(GlobalMemoryStatusEx=lambda _: 0)
        reader.adapter = {'luid': '00000000:000000ab', 'name': 'NVIDIA test'}
        reader.pdh = SimpleNamespace(collect_status=0x800007d5, handles={},
            sample=lambda: ({'engines': [], 'dedicated': [], 'shared': []}, False))
        sample = reader.sample()
        self.assertIn('gpu_counters_unavailable', sample.unavailable)
        self.assertNotIn('gpu_utilization_warming_up', sample.unavailable)
        self.assertIsNone(sample.gpus[0].utilization_percent)
        self.assertIsNone(sample.gpus[0].shared_used_bytes)


if __name__ == '__main__':
    unittest.main()

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from genesis.storage.result_naming import (build_result_basename, reserve_sequence,
    result_task_kind, safe_project_name, sequence_lock, utf16_length)
from genesis.storage.projects import ProjectStore


class NamingTests(unittest.TestCase):
    def test_windows_safe_unicode_names_keep_original_text_where_possible(self):
        self.assertEqual(safe_project_name('  여행 사진. '), '여행 사진')
        self.assertEqual(safe_project_name('a<>:"/\\|?*\x00\x1fb'), 'a' + '_' * 11 + 'b')
        for name in ('CON', 'nul.txt', 'COM¹', 'LPT³.log', 'aux'):
            self.assertTrue(safe_project_name(name).startswith('_'), name)
        self.assertEqual(safe_project_name(' .. '), '프로젝트')
        self.assertEqual(safe_project_name('a\ud800b'), 'a_b')
        self.assertEqual(safe_project_name('🎬' * 100), '🎬' * 40)

    def test_five_kinds_are_classified_from_actual_output_and_cut_is_excluded(self):
        for media, operation, expected in (
            ('image/png', None, '이미지생성'), ('video/mp4', None, '영상생성'),
            ('image/png', 'image', '이미지업스케일'), ('video/mp4', 'interpolate', '영상보간'),
            ('video/mp4', 'video', '영상업스케일')):
            artifact = SimpleNamespace(media_type=media, metadata={} if operation is None else {'operation':operation})
            self.assertEqual(result_task_kind(artifact), expected)
        self.assertIsNone(result_task_kind(SimpleNamespace(media_type='video/mp4', metadata={'kind':'cut'})))
        with self.assertRaises(ValueError):
            result_task_kind(SimpleNamespace(media_type='image/png', metadata={'operation':'video'}))

    def test_real_local_stamp_format_and_sequence_above_999(self):
        stamp = datetime(2026, 10, 12, 9, 1, 2, tzinfo=timezone(timedelta(hours=9)))
        self.assertEqual(build_result_basename('여행', '영상보간', 1000, stamp, '.mp4'),
                         'Genesis_Interp_1000.mp4')
        with self.assertRaises(ValueError):
            build_result_basename('여행', '영상보간', 1, stamp.replace(tzinfo=None), '.mp4')

    def test_long_names_fit_actual_destinations_without_splitting_emoji(self):
        stamp = datetime.now().astimezone()
        long_folder = Path('D:/' + 'f' * 218)
        name = build_result_basename('🎬' * 100, '이미지업스케일', 1, stamp, '.png', [long_folder])
        self.assertLessEqual(utf16_length(str(long_folder.absolute() / name)), 259)
        self.assertNotIn('\ud83c', name)
        with self.assertRaises(ValueError):
            build_result_basename('여행', '영상생성', 1, stamp, '.mp4', [Path('D:/' + 'f' * 250)])

    def test_persistent_reservations_survive_reopen_and_old_schema_save(self):
        with TemporaryDirectory() as temporary:
            projects = ProjectStore(Path(temporary)); project = projects.create('old')
            folder = projects.directory(project.id)
            before = (folder / 'project.json').read_bytes()
            self.assertFalse((folder / 'result-naming.json').exists())
            self.assertEqual(reserve_sequence(folder), 1)
            self.assertEqual(reserve_sequence(folder), 2)
            self.assertEqual((folder / 'project.json').read_bytes(), before)
            ProjectStore(Path(temporary)).save(project)
            self.assertEqual(reserve_sequence(folder), 3)
            manifest = folder / 'result-naming.json'; manifest.write_text('{broken', encoding='utf-8')
            with self.assertRaises(ValueError): reserve_sequence(folder)
            self.assertEqual(manifest.read_text(encoding='utf-8'), '{broken')

    def test_lock_releases_after_exception(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            with self.assertRaisesRegex(RuntimeError, 'abort'):
                with sequence_lock(folder): raise RuntimeError('abort')
            self.assertEqual(reserve_sequence(folder), 1)

    @unittest.skipUnless(os.name == 'nt', 'Windows byte-range lock')
    def test_lock_failure_never_creates_or_resets_counter(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            with patch('msvcrt.locking', side_effect=OSError('busy')):
                with self.assertRaisesRegex(OSError, 'busy'): reserve_sequence(folder)
            self.assertFalse((folder / 'result-naming.json').exists())
            self.assertEqual(reserve_sequence(folder), 1)

    def test_separate_processes_never_reserve_the_same_number(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            backend = str(Path(__file__).resolve().parents[1])
            code = ('import sys,json;from pathlib import Path;sys.path.insert(0,sys.argv[1]);'
                    'from genesis.storage.result_naming import reserve_sequence;'
                    'print(json.dumps([reserve_sequence(Path(sys.argv[2])) for _ in range(8)]))')
            processes = [subprocess.Popen([sys.executable, '-B', '-X', 'utf8', '-c', code, backend, str(folder)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8') for _ in range(3)]
            numbers = []
            try:
                for process in processes:
                    stdout, stderr = process.communicate(timeout=30)
                    self.assertEqual(process.returncode, 0, stderr)
                    numbers.extend(json.loads(stdout))
            finally:
                for process in processes:
                    if process.poll() is None:
                        process.kill(); process.communicate()
            self.assertEqual(sorted(numbers), list(range(1,25)))
            self.assertEqual(json.loads((folder/'result-naming.json').read_text(encoding='utf-8'))['high_water'], 24)


if __name__ == '__main__': unittest.main()

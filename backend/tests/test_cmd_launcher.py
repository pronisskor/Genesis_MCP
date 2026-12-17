"""Exercise Windows CMD parsing with an npm-style shim and real child argv."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from genesis.prompts.providers import executable_command, ProviderError


class CmdLauncherTests(unittest.TestCase):
    def test_cmd_shim_preserves_login_status_rpc_and_quoted_options(self):
        with TemporaryDirectory() as tmp:
            for name in ('plain', "Oppa's", "Oppa's Laptop"):
                folder = Path(tmp) / name
                folder.mkdir()
                capture = folder / 'capture.py'
                capture.write_text('import json,sys;print(json.dumps(sys.argv[1:]))', encoding='utf-8')
                shim = folder / 'codex.cmd'
                shim.write_text(f'@echo off\r\n"{sys.executable}" "{capture}" %*\r\n', encoding='utf-8')
                for args in (['login'], ['login', 'status'],
                             ['app-server', '--listen', 'stdio://', '-c', 'model_provider="openai"',
                              '-c', 'analytics.enabled=false', 'a b', '', 'bang!', 'end\\']):
                    result = subprocess.run(executable_command(str(shim), args), capture_output=True,
                                            timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
                    self.assertEqual(result.returncode, 0, (name, args, result.stderr.decode('cp949', errors='replace')))
                    self.assertEqual(json.loads(result.stdout), args)

    def test_cmd_rejects_shell_expansion_or_injected_arguments(self):
        with TemporaryDirectory() as tmp:
            shim = Path(tmp) / 'codex.cmd'
            shim.write_text('@echo off\r\nexit /b 0\r\n')
            for arg in ('x&echo injected', '%PATH%', 'x|more', 'x>out', 'x<input', 'x^y', 'x\ny', 'x\ry'):
                with self.subTest(arg=arg), self.assertRaises(ProviderError):
                    executable_command(str(shim), [arg])

    def test_native_exe_keeps_literal_arguments_without_shell(self):
        args = ['-c', 'import sys;print(sys.argv[1])', 'literal & % ! value']
        command = executable_command(sys.executable, args)
        self.assertIsInstance(command, list)
        result = subprocess.run(command, capture_output=True, timeout=10,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.decode().strip(), args[-1])


if __name__ == '__main__':
    unittest.main()

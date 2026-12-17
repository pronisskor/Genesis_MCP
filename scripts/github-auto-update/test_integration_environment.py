"""Windows PowerShell bootstrap must not inherit PowerShell 7 modules."""
import hashlib
import os
from pathlib import Path
import unittest
from uuid import uuid4

import integration
from integration import run


class IntegrationEnvironmentTests(unittest.TestCase):
    def test_isolated_private_python_can_import_sibling_updater_for_packaging(self):
        result = integration.run_packager(['--help'])
        self.assertIn(b'--track', result.stdout)
        self.assertIn(b'--seed-baseline', result.stdout)

    def test_windows_powershell_hash_works_with_an_incompatible_parent_module_path(self):
        root = Path(os.environ.get('GENESIS_REMOTE_SYNC_EVIDENCE', Path(__file__).resolve().parents[2] / 'workspace/verification/minimax-common-update/updater')) / 'environment-fixtures' / uuid4().hex
        root.mkdir(parents=True)
        owned = root / 'owned.txt'
        owned.write_bytes(b'owned hash fixture')
        modules = root / 'unrelated-parent-modules'
        utility = modules / 'Microsoft.PowerShell.Utility'
        utility.mkdir(parents=True)
        (utility / 'Microsoft.PowerShell.Utility.psd1').write_text("@{RootModule='Microsoft.PowerShell.Utility.psm1';ModuleVersion='7.0.0';FunctionsToExport=@('Get-FileHash')}\n")
        (utility / 'Microsoft.PowerShell.Utility.psm1').write_text("function Get-FileHash { throw 'Incompatible parent PowerShell module' };Export-ModuleMember -Function Get-FileHash\n")
        environment = {key: value for key, value in os.environ.items() if key not in {'GH_TOKEN', 'GITHUB_TOKEN', 'GENESIS_SESSION_TOKEN'}}
        environment['PSModulePath'] = str(modules) + ';' + str(Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/Modules')
        before = environment['PSModulePath']
        script = "$ErrorActionPreference='Stop'; if($PSVersionTable.PSVersion.Major -ne 5){throw 'Windows PowerShell required'}; (Get-FileHash -Algorithm SHA256 -LiteralPath '" + str(owned).replace("'", "''") + "').Hash"
        result = run(['powershell.exe', '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', script], environment)
        self.assertEqual(result.stdout.decode().strip().lower(), hashlib.sha256(b'owned hash fixture').hexdigest())
        self.assertEqual(environment['PSModulePath'], before, 'Only the bootstrap child environment may change')


if __name__ == '__main__': unittest.main(verbosity=2)

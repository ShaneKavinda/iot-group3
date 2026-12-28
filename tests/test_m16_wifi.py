"""Exercise the PowerShell trial's rollback with fake adapters and child runs."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == 'nt', 'Windows PowerShell adapter wrapper')
class WifiRollbackTests(unittest.TestCase):
    def run_trial(self, failure):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'pc').mkdir()
            shutil.copyfile(ROOT / 'pc/test_m16_wifi.ps1', root / 'pc/test_m16_wifi.ps1')
            harness = root / 'harness.ps1'
            harness.write_text("""
param([string]$TrialScript, [string]$Failure)
$global:mode = 'Auto SMPS'
$global:changes = 0
$global:runs = 0
function Get-NetAdapterAdvancedProperty {
    param($Name, $RegistryKeyword)
    [pscustomobject]@{DisplayValue=$global:mode; RegistryKeyword='MIMOPowerSaveMode';
        RegistryValue=@('0'); ValidDisplayValues=@('Auto SMPS','No SMPS')}
}
function Set-NetAdapterAdvancedProperty {
    param($Name, $RegistryKeyword, $DisplayValue, $RegistryValue)
    if ($Failure -eq 'apply' -and $DisplayValue) { throw 'Synthetic permission denial' }
    $global:changes++
    if ($DisplayValue) { $global:mode = $DisplayValue } else { $global:mode = 'Auto SMPS' }
}
function Get-NetIPAddress {
    param($InterfaceAlias, $AddressFamily, $ErrorAction)
    [pscustomobject]@{AddressState='Preferred'; IPAddress='192.0.2.2'}
}
function Start-Sleep { param($Seconds) }
function FakePython {
    $global:runs++
    $global:LASTEXITCODE = if ($Failure -eq 'stress') { 1 } else { 0 }
}
$failed = $false
try { & $TrialScript -ReferenceRun 'unused' -Python 'FakePython' | Out-Null }
catch { $failed = $true }
[pscustomobject]@{mode=$global:mode; changes=$global:changes; runs=$global:runs;
    failed=$failed} | ConvertTo-Json -Compress
""", encoding='utf-8')
            child = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass',
                                    '-File', str(harness), '-TrialScript', str(root / 'pc/test_m16_wifi.ps1'),
                                    '-Failure', failure], capture_output=True, text=True, timeout=20)
            self.assertEqual(child.returncode, 0, child.stderr)
            result = json.loads(child.stdout)
            records = list((root / 'data/m16-network-trials').glob('*.json'))
            self.assertEqual(len(records), 1)
            record = json.loads(records[0].read_text(encoding='utf-8-sig'))
            self.assertTrue(record['restored'])
            self.assertEqual(result['mode'], 'Auto SMPS')
            return result

    def test_success_collects_both_runs_and_restores_original(self):
        result = self.run_trial('none')
        self.assertEqual(result['runs'], 2)
        self.assertEqual(result['changes'], 2)
        self.assertFalse(result['failed'])

    def test_failed_stress_does_not_collect_healthy_and_still_restores(self):
        result = self.run_trial('stress')
        self.assertEqual(result['runs'], 1)
        self.assertTrue(result['failed'])

    def test_denied_apply_does_not_attempt_a_needless_restore_write(self):
        result = self.run_trial('apply')
        self.assertEqual(result['runs'], 0)
        self.assertEqual(result['changes'], 0)
        self.assertTrue(result['failed'])

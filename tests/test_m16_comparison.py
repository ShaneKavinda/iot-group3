"""Comparison-runner checks; these tests do not operate hardware or Wi-Fi."""
import importlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1] / 'pc'), *sys.path]):
    comparison = importlib.import_module('run_m16_comparison')


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        (self.folder / 'pcaps').mkdir()
        (self.folder / 'pcaps/capture-lifecycle.json').write_text(json.dumps({'config': {
            'interface': 'physical-wifi', 'pico_ip': '192.0.2.1', 'broker_ip': '192.0.2.2'}}))

    def test_comparison_retains_capture_endpoints_and_fixed_protocol(self):
        for workload, mode, duration in (('stress', 'm16-stress', 420), ('healthy', 'scheduled', 632)):
            settings = comparison.settings_from(self.folder, workload)
            self.assertEqual((settings.workload_mode, settings.defense_mode, settings.duration_s),
                             (mode, 'D2', duration))
            self.assertEqual(settings.capture_config.interface, 'physical-wifi')
            self.assertTrue(settings.manage_broker)
            self.assertTrue(settings.deploy_sources)

    def test_trial_is_linked_before_hardware_run_and_failure_is_retained(self):
        trial = self.folder / 'trial.json'
        trial.write_text(json.dumps({'original_value': 'Auto SMPS', 'trial_value': 'No SMPS'}))
        output = self.folder / 'run'
        output.mkdir()

        def controller(settings, notify):
            def run():
                notify('output', str(output))
                self.assertTrue((output / 'network-trial.json').is_file())
                (output / 'summary.json').write_text('{"ok": false}')
                return {'status': 'captured', 'm16_stress_ok': False}
            return SimpleNamespace(run=run, output=output)

        with patch.object(comparison, 'ExperimentController', side_effect=controller):
            code = comparison.main(['--reference-run', str(self.folder), '--network-trial', str(trial)])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(trial.read_text())['runs'], [str(output)])

    def test_invalid_workload_is_rejected(self):
        with self.assertRaises(ValueError):
            comparison.settings_from(self.folder, 'unknown')

    def test_healthy_trial_requires_both_capture_and_slot_audits(self):
        trial = self.folder / 'trial.json'
        trial.write_text(json.dumps({'original_value': 'Auto SMPS', 'trial_value': 'No SMPS'}))
        output = self.folder / 'healthy'
        output.mkdir()
        (output / 'summary.json').write_text('{"ok": true}')
        for capture_ok, slots_ok, expected in ((False, True, 1), (True, False, 1), (True, True, 0)):
            controller = SimpleNamespace(output=output, run=lambda: {
                'status': 'captured', 'm11_ok': capture_ok})
            with self.subTest(capture_ok=capture_ok, slots_ok=slots_ok), \
                    patch.object(comparison, 'ExperimentController', return_value=controller), \
                    patch.object(comparison.check_m16, 'assess', return_value={'ok': slots_ok}):
                code = comparison.main(['--reference-run', str(self.folder),
                                        '--network-trial', str(trial), '--workload', 'healthy'])
            self.assertEqual(code, expected)

"""Exercise GUI orchestration and real child-process cleanup without hardware."""
from dataclasses import replace
import importlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
    control = importlib.import_module('experiment_control')


class ExperimentControlTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.client = self.root / 'client.json'
        self.client.write_text('{}')
        self.config = self.root / 'mosquitto.conf'
        self.config.write_text('listener 8883\ntls_version tlsv1.3\nlog_dest file old.log\n')
        self.settings = control.ExperimentSettings(client_config=self.client,
            broker_config=self.config, broker_executable=sys.executable, deploy_sources=False)
        self.events = []
        self.controller = control.ExperimentController(self.settings,
            lambda kind, message: self.events.append((kind, message)))
        self.root_patch = patch.object(control, 'ROOT', self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)

    def test_invalid_settings_are_rejected_before_start(self):
        for changes in ({'port': ''}, {'duration_s': 9}, {'duration_s': 10.1},
                        {'on_c': float('nan')}, {'off_c': 23},
                        {'client_config': self.root / 'absent'},
                        {'broker_executable': 'missing-mosquitto-tool'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.settings, **changes).validate()
        replace(self.settings, duration_s=10).validate()
        replace(self.settings, manage_broker=False, broker_config=self.root / 'missing').validate()

    def test_d1_settings_are_recorded_and_forwarded_to_runner(self):
        self.controller.settings = replace(self.settings, defense_mode='D1', padding_target_bytes=384)
        with patch.object(self.controller, 'prepare'), \
                patch.object(control.run_m09, 'record') as record:
            result = self.controller.run()
        self.assertEqual(result['defense_mode'], 'D1')
        self.assertEqual(result['padding_target_bytes'], 384)
        self.assertEqual(record.call_args.args[0].defense_mode, 'D1')
        self.assertEqual(record.call_args.args[0].padding_target_bytes, 384)

    def test_replay_in_real_demo_is_rejected_before_hardware_or_output(self):
        self.controller.settings = replace(self.settings, schedule_file=self.root / 'replay.json')
        with patch.object(control.run_m09, 'record') as record, \
                patch.object(control.subprocess, 'Popen') as popen:
            with self.assertRaisesRegex(ValueError, 'Select scheduled workload mode'):
                self.controller.run()
        record.assert_not_called()
        popen.assert_not_called()
        self.assertIsNone(self.controller.output)
        self.assertFalse((self.root / 'data/experiments').exists())

    def test_runtime_config_preserves_tls_and_redirects_all_broker_output(self):
        original = self.config.read_bytes()
        self.controller.output = self.root
        child = Mock()
        child.poll.return_value = None
        with patch.object(control.subprocess, 'Popen', return_value=child) as popen, \
                patch.object(self.controller.stop_event, 'wait'):
            self.controller.start_broker()
        self.controller.broker_log.close()
        generated = (self.root / 'broker.runtime.private.conf').read_text()
        self.assertIn('tls_version tlsv1.3', generated)
        self.assertEqual(generated.count('log_dest'), 1)
        self.assertIn(
            'log_dest file ' + (self.root / 'broker.log').resolve().as_posix(),
            generated)
        self.assertEqual(self.config.read_bytes(), original)
        self.assertIn('-v', popen.call_args.args[0])
        self.assertEqual(popen.call_args.kwargs['cwd'], self.root)

    def test_unmanaged_logging_and_daemon_configurations_are_rejected(self):
        for directive in ('include_dir local', 'daemon true'):
            self.config.write_text(directive)
            with self.assertRaises(ValueError):
                self.settings.validate()

    def test_successful_capture_creates_dated_logs_but_does_not_invent_acceptance(self):
        with patch.object(self.controller, 'prepare'), \
                patch.object(control.run_m09, 'record') as record:
            result = self.controller.run()
        self.assertEqual(result['status'], 'captured')
        self.assertRegex(self.controller.output.name, r'^\d{8}T\d{6}_\d{6}Z$')
        self.assertEqual(record.call_args.args[0].output, self.controller.output)
        self.assertIs(record.call_args.args[1], self.controller.stop_event)
        self.assertTrue((self.controller.output / 'experiment.jsonl').is_file())
        self.assertEqual(json.loads((self.controller.output / 'session.json').read_text())['status'], 'captured')
        self.assertFalse(json.loads((self.controller.output / 'summary.json').read_text())['ok'])
        self.assertFalse((self.controller.output / 'led-observation.json').exists())
        self.assertTrue(self.controller.finished)
        with self.assertRaisesRegex(RuntimeError, 'new controller'):
            self.controller.run()

    def test_broker_failure_cleans_owned_process_and_never_touches_pico(self):
        child = Mock()
        child.poll.return_value = 1  # e.g. listener already owned by another broker
        with patch.object(control.subprocess, 'Popen', return_value=child), \
                patch.object(self.controller.stop_event, 'wait'), \
                patch.object(control.run_m09, 'record') as record:
            result = self.controller.run()
        self.assertEqual(result['status'], 'failed')
        self.assertIn('Broker could not start', result['error'])
        record.assert_not_called()
        child.wait.assert_called_once()
        child.terminate.assert_not_called()
        self.assertTrue(self.controller.broker_log.closed)

    def test_broker_check_failure_prevents_source_deployment(self):
        self.controller.settings = replace(self.settings, manage_broker=False, deploy_sources=True)
        self.controller.output = self.root
        with patch.object(self.controller, 'command', side_effect=RuntimeError('TLS failed')) as command:
            with self.assertRaisesRegex(RuntimeError, 'TLS failed'):
                self.controller.prepare()
        self.assertEqual(command.call_count, 1)
        self.assertIn('--evidence', command.call_args.args[0])

    def test_stop_before_start_keeps_partial_record_without_starting_hardware(self):
        self.controller.stop()
        with patch.object(control.run_m09, 'record') as record, \
                patch.object(control.subprocess, 'Popen') as popen:
            result = self.controller.run()
        self.assertEqual(result['status'], 'stopped')
        record.assert_not_called()
        popen.assert_not_called()
        self.assertTrue(self.controller.finished)

    def test_scheduled_run_stores_schedule_and_passes_total_duration_to_runner(self):
        import generate_schedule
        self.controller.settings = replace(self.settings, manage_broker=False,
            workload_mode='scheduled', duration_s=600, seed=99)
        with patch.object(generate_schedule, 'ROOT', self.root), \
                patch.object(self.controller, 'command'), \
                patch.object(control.run_m09, 'record') as record:
            result = self.controller.run()
        self.assertEqual(result['event_origin'], 'simulated')
        args = record.call_args.args[0]
        self.assertEqual(args.duration_s, 622)
        document = generate_schedule.load(args.schedule)
        self.assertEqual(document['seed'], 99)
        self.assertEqual(len(document['steps']), 31)
        self.assertFalse((self.controller.output / 'led-observation.json').exists())
        self.assertFalse(json.loads((self.controller.output / 'summary.json').read_text())['ok'])

    def test_capture_configuration_is_passed_to_runner_and_audited_separately(self):
        config = control.CaptureConfig('test', '192.0.2.1', '192.0.2.2')
        self.controller.settings = replace(self.settings, capture_config=config)
        capture = Mock()
        capture.export.return_value = {'ok': True, 'errors': []}
        with patch.object(control.CaptureConfig, 'validate'), \
                patch.object(control.CaptureConfig, 'validate_client'), \
                patch.object(self.controller, 'prepare'), \
                patch.object(control, 'CaptureSession', return_value=capture) as factory, \
                patch.object(control.run_m09, 'record') as record:
            result = self.controller.run()
        self.assertIs(record.call_args.args[0].packet_capture, capture)
        self.assertEqual(factory.call_args.args[2], self.settings.duration_s + 240)
        capture.stop.assert_called_once()
        capture.export.assert_called_once()
        self.assertTrue(result['m11_ok'])
        # A capture report cannot manufacture passing application evidence.
        self.assertFalse(json.loads((self.controller.output / 'summary.json').read_text())['ok'])

    def test_real_child_output_is_logged_and_nonzero_exit_is_reported(self):
        self.controller.output = self.root
        command = [sys.executable, '-u', '-c', 'print("child output")']
        self.controller.command(command, 'child.log', 5)
        self.assertIn('child output', (self.root / 'child.log').read_text())
        with self.assertRaisesRegex(RuntimeError, 'child.log'):
            self.controller.command([sys.executable, '-c', 'raise SystemExit(2)'], 'child.log', 5)

    def test_timeout_and_operator_stop_reap_real_children(self):
        self.controller.output = self.root
        real_popen = subprocess.Popen
        children = []

        def launch(*args, **kwargs):
            child = real_popen(*args, **kwargs)
            children.append(child)
            return child

        command = [sys.executable, '-u', '-c', 'import time; print("ready"); time.sleep(20)']
        with patch.object(control.subprocess, 'Popen', side_effect=launch):
            with self.assertRaises(TimeoutError):
                self.controller.command(command, 'timeout.log', 0.3)
            timer = threading.Timer(0.3, self.controller.stop)
            timer.start()
            try:
                with self.assertRaises(control.run_m09.RunCancelled):
                    self.controller.command(command, 'cancel.log', 10)
            finally:
                timer.cancel()
                timer.join()
        self.assertEqual(len(children), 2)
        self.assertTrue(all(child.poll() is not None for child in children))
        self.assertIn('ready', (self.root / 'cancel.log').read_text())

    def test_led_observation_requires_finished_matching_session_and_explicit_confirmation(self):
        self.controller.output = self.root
        with self.assertRaisesRegex(ValueError, 'Wait'):
            self.controller.save_observation('Observer', True, True)
        self.controller.finished = True
        for observer, led_on, led_off in (('', True, True), ('A', False, True), ('A', True, False)):
            with self.assertRaises(ValueError):
                self.controller.save_observation(observer, led_on, led_off)
        (self.root / 'device.log').write_text(
            'M07 publish_attempt session_id=physical-session seq=0 kind=telemetry event_id=none\n')
        # A saved human observation alone cannot pass the telemetry audit.
        report = self.controller.save_observation('Observer', True, True)
        self.assertFalse(report['ok'])
        observation = json.loads((self.root / 'led-observation.json').read_text())
        self.assertEqual(observation['session_id'], 'physical-session')
        self.assertEqual(observation['observer'], 'Observer')
        (self.root / 'device.log').write_text('')
        with self.assertRaisesRegex(ValueError, 'exactly one'):
            self.controller.save_observation('Observer', True, True)


if __name__ == '__main__':
    unittest.main()

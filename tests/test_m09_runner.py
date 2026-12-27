"""Exercise M09 capture termination and configuration recovery without hardware."""
import importlib.util
import hashlib
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


class StabilityRunnerTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('m09_runner', ROOT / 'pc/run_m09.py')
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name)

    def test_capture_stops_between_slots_and_interrupts_device(self):
        stream = Mock()
        stream.in_waiting = 4096
        stream.read.return_value = b'elapsed_s=0.01 valid=true\nelapsed_s=611.01 valid=true\n'
        with patch.object(self.module.serial, 'Serial', return_value=stream), \
                patch.object(self.module.time, 'sleep'):
            self.module.capture('COM8', self.out, 610)
        self.assertIn('M09 capture_complete=true', (self.out / 'device.log').read_text())
        self.assertEqual(stream.write.call_args.args[0], b'\r\x03\x03')
        stream.close.assert_called_once()

    def test_device_error_interrupts_and_never_completes_capture(self):
        stream = Mock()
        stream.in_waiting = 4096
        stream.read.return_value = b'M07 publish_callback=failed kind=telemetry\n'
        with patch.object(self.module.serial, 'Serial', return_value=stream), \
                patch.object(self.module.time, 'sleep'), self.assertRaises(RuntimeError):
            self.module.capture('COM8', self.out, 610)
        self.assertNotIn('capture_complete', (self.out / 'device.log').read_text())
        stream.close.assert_called_once()

    def test_capture_failure_still_restores_exact_config_and_stops_subscriber(self):
        backup = self.out / 'config.before.private.py'
        backup.write_text('ALARM_THRESHOLD_C = 30\n')
        digest = hashlib.sha256(backup.read_bytes()).hexdigest()
        (self.out / 'subscriber.log').write_text('M07 subscriber_ready')
        args = SimpleNamespace(port='COM8', output=self.out, config=self.out / 'config.json', duration_s=632)
        child = Mock()
        child.poll.return_value = None
        with patch.object(self.module, 'provision'), \
                patch.object(self.module.subprocess, 'Popen', return_value=child), \
                patch.object(self.module, 'capture', side_effect=RuntimeError('device failed')), \
                patch.object(self.module, 'remote', side_effect=['', digest, '']) as remote:
            # Opening the subscriber log truncates it; emulate on-subscribe output.
            child.poll.side_effect = lambda: (self.out / 'subscriber.log').write_text('M07 subscriber_ready') and None
            with patch.object(self.module.time, 'sleep'), self.assertRaisesRegex(RuntimeError, 'device failed'):
                self.module.record(args)
        self.assertEqual(remote.call_args_list[0].args, ('COM8', 'fs', 'cp', str(backup), ':config.py'))
        child.terminate.assert_called_once()
        child.wait.assert_called_once()

    def test_config_restore_mismatch_is_a_failure(self):
        (self.out / 'config.before.private.py').write_text('saved config')
        args = SimpleNamespace(port='COM8', output=self.out)
        with patch.object(self.module, 'provision', side_effect=RuntimeError('preflight failed')), \
                patch.object(self.module, 'remote', side_effect=['', 'incorrect hash']), \
                self.assertRaisesRegex(RuntimeError, 'exact configuration restoration'):
            self.module.record(args)
        self.assertFalse((self.out / 'device.log').exists())

    def test_partial_backup_is_never_used_for_restoration(self):
        args = SimpleNamespace(port='COM8', output=self.out)

        def interrupted_download(*args):
            (self.out / 'config.download.private.py').write_text('partial backup')
            raise RuntimeError('serial download failed')

        with patch.object(self.module, 'remote', side_effect=interrupted_download) as remote, \
                self.assertRaisesRegex(RuntimeError, 'serial download failed'):
            self.module.record(args)
        self.assertEqual(remote.call_count, 1)
        self.assertFalse((self.out / 'config.before.private.py').exists())

    def test_backup_mismatch_leaves_original_configuration_untouched(self):
        args = SimpleNamespace(port='COM8', output=self.out)
        (self.out / 'config.download.private.py').write_text('downloaded backup')
        with patch.object(self.module, 'remote', side_effect=['', 'different digest']) as remote, \
                self.assertRaisesRegex(RuntimeError, 'backup hash mismatch'):
            self.module.record(args)
        self.assertEqual(remote.call_count, 2)
        self.assertFalse((self.out / 'config.before.private.py').exists())

    def test_subscriber_stop_timeout_cannot_skip_configuration_restoration(self):
        backup = self.out / 'config.before.private.py'
        backup.write_text('saved config')
        digest = hashlib.sha256(backup.read_bytes()).hexdigest()
        args = SimpleNamespace(port='COM8', output=self.out, config=self.out / 'config.json', duration_s=632)
        child = Mock()
        child.poll.side_effect = lambda: (self.out / 'subscriber.log').write_text('M07 subscriber_ready') and None
        child.wait.side_effect = self.module.subprocess.TimeoutExpired('subscriber', 10)
        with patch.object(self.module, 'provision'), \
                patch.object(self.module.subprocess, 'Popen', return_value=child), \
                patch.object(self.module, 'capture'), patch.object(self.module.time, 'sleep'), \
                patch.object(self.module, 'remote', side_effect=['', digest, '']) as remote, \
                self.assertRaises(self.module.subprocess.TimeoutExpired):
            self.module.record(args)
        self.assertEqual(remote.call_count, 3)
        self.assertIn('restored_config=true', (self.out / 'device.log').read_text())

    def test_operator_stop_interrupts_serial_and_never_completes_capture(self):
        stream = Mock()
        event = threading.Event()
        event.set()
        with patch.object(self.module.serial, 'Serial', return_value=stream), \
                self.assertRaises(self.module.RunCancelled):
            self.module.capture('COM8', self.out, 632, event)
        self.assertEqual(stream.write.call_args.args[0], b'\r\x03\x03')
        stream.close.assert_called_once()
        self.assertFalse((self.out / 'device.log').exists())

    def test_operator_stop_during_capture_restores_config_before_subscriber_stop(self):
        backup = self.out / 'config.before.private.py'
        backup.write_text('saved config')
        digest = hashlib.sha256(backup.read_bytes()).hexdigest()
        args = SimpleNamespace(port='COM8', output=self.out, config=self.out / 'config.json', duration_s=632)
        child = Mock()
        child.poll.side_effect = lambda: (self.out / 'subscriber.log').write_text('M07 subscriber_ready') and None
        event = threading.Event()

        def cancel(*args):
            event.set()
            raise self.module.RunCancelled('Stopped by operator')

        with patch.object(self.module, 'provision'), \
                patch.object(self.module.subprocess, 'Popen', return_value=child), \
                patch.object(self.module, 'capture', side_effect=cancel), \
                patch.object(self.module, 'remote', side_effect=['', digest, '']) as remote, \
                patch.object(self.module.time, 'sleep'), self.assertRaises(self.module.RunCancelled):
            self.module.record(args, event)
        self.assertEqual(remote.call_count, 3)
        self.assertIn('restored_config=true', (self.out / 'device.log').read_text())
        child.terminate.assert_called_once()
        child.wait.assert_called_once()


if __name__ == '__main__':
    unittest.main()

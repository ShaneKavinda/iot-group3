"""M10 staging and serial ownership tests; no physical board is used."""
import ast
import hashlib
import importlib
import json
from pathlib import Path
import re
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
    runner = importlib.import_module('run_m09')
    schedules = importlib.import_module('generate_schedule')


class M10RunnerTests(unittest.TestCase):
    def setUp(self):
        # Match the script's normal import environment for its optional M10
        # modules, including when this test file is run on its own.
        search_path = patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path])
        search_path.start()
        self.addCleanup(search_path.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name)
        schedule = self.output / 'input-schedule.json'
        schedule.write_bytes(schedules.encode(schedules.generate(31)))
        self.args = SimpleNamespace(port='COM8', output=self.output, schedule=schedule,
            on_c=22.5, off_c=22.0, duration_s=622, config=self.output / 'client.json')
        self.original = b'ALARM_THRESHOLD_C=30\nALARM_CLEAR_C=28\n'
        self.board = {'config.py': self.original}
        self.board.update({name: (ROOT / 'pico' / name).read_bytes() for name in runner.SOURCES})
        self.bad_schedule_hash = False

    def remote(self, port, *arguments):
        if arguments[:2] == ('fs', 'cp'):
            source, target = arguments[2:]
            if source.startswith(':'):
                Path(target).write_bytes(self.board[source[1:]])
            else:
                self.board[target[1:]] = Path(source).read_bytes()
            return ''
        code = arguments[1]
        match = re.search(r'open\(([^,]+),', code)
        if match:
            name = ast.literal_eval(match[1])
            if name.startswith('m10_') and self.bad_schedule_hash:
                return 'incorrect-hash'
            return hashlib.sha256(self.board[name]).hexdigest()
        if 'os.remove(' in code:
            name = ast.literal_eval(code.split('os.remove(', 1)[1][:-1])
            del self.board[name]
        return 'provisioned test environment'

    def test_schedule_staging_verifies_hash_and_restores_config_on_cancel(self):
        child = Mock()
        child.poll.side_effect = lambda: (self.output / 'subscriber.log').write_text('M07 subscriber_ready') and None
        with patch.object(runner, 'remote', side_effect=self.remote), \
                patch.object(runner.subprocess, 'check_output', return_value='revision'), \
                patch.object(runner.subprocess, 'Popen', return_value=child), \
                patch.object(runner, 'capture', side_effect=runner.RunCancelled('stop')) as capture, \
                self.assertRaises(runner.RunCancelled):
            runner.record(self.args)
        self.assertEqual(self.board['config.py'], self.original)
        self.assertFalse(any(name.startswith('m10_') for name in self.board))
        self.assertTrue(self.args.m10_protocol.closed)
        self.assertIs(capture.call_args.args[4], self.args.m10_protocol)
        self.assertIn('EXPERIMENT_SCHEDULE_FILE', (self.output / 'config.run.private.py').read_text())
        self.assertIn('M09 restored_config=true', (self.output / 'device.log').read_text())
        child.terminate.assert_called_once()
        child.wait.assert_called_once()

    def test_deployed_schedule_hash_failure_restores_config_without_starting_client(self):
        self.bad_schedule_hash = True
        with patch.object(runner, 'remote', side_effect=self.remote), \
                patch.object(runner.subprocess, 'Popen') as popen, \
                self.assertRaisesRegex(RuntimeError, 'schedule hash mismatch'):
            runner.record(self.args)
        popen.assert_not_called()
        self.assertEqual(self.board['config.py'], self.original)
        self.assertFalse(any(name.startswith('m10_') for name in self.board))

    def test_d1_stages_settings_and_verifies_defense_dependency(self):
        self.args.defense_mode = 'D1'
        self.args.padding_target_bytes = 384
        with patch.object(runner, 'remote', side_effect=self.remote), \
                patch.object(runner.subprocess, 'check_output', return_value='revision'):
            runner.provision(self.args)
        staged = self.board['config.py'].decode()
        self.assertIn("DEFENSE_MODE = 'D1'", staged)
        self.assertIn('PADDING_TARGET_BYTES = 384', staged)
        manifest = json.loads((self.output / 'manifest.json').read_text())
        self.assertEqual(manifest['defense_mode'], 'D1')
        self.assertEqual(manifest['padding_target_bytes'], 384)
        self.assertEqual(manifest['deployed_sha256']['defense.py'],
                         hashlib.sha256(self.board['defense.py']).hexdigest())

    def test_invalid_defense_settings_fail_before_board_access(self):
        for mode, target in (('D2', 320), ('D3', 320), ('D1', 0), ('D1', True)):
            self.args.defense_mode, self.args.padding_target_bytes = mode, target
            with self.subTest(mode=mode, target=target), \
                    patch.object(runner, 'remote') as remote, self.assertRaises(ValueError):
                runner.provision(self.args)
            remote.assert_not_called()

    def test_stale_defense_dependency_prevents_config_change(self):
        self.board['defense.py'] = b'old firmware'
        with patch.object(runner, 'remote', side_effect=self.remote), \
                self.assertRaisesRegex(RuntimeError, 'defense.py'):
            runner.provision(self.args)
        self.assertEqual(self.board['config.py'], self.original)

    def test_capture_protocol_uses_existing_serial_stream_and_closes(self):
        stream = Mock()
        stream.in_waiting = 4096
        stream.read.return_value = b'M10_READY {}\nelapsed_s=0.01 valid=true\nelapsed_s=623.01 valid=true\n'
        protocol = Mock()
        with patch.object(runner.serial, 'Serial', return_value=stream) as serial, \
                patch.object(runner.time, 'sleep'):
            runner.capture('COM8', self.output, 622, protocol=protocol)
        serial.assert_called_once()
        protocol.service.assert_called_once_with(stream)
        protocol.line.assert_any_call('M10_READY {}')
        protocol.close.assert_called_once()
        stream.close.assert_called_once()

    def test_schedule_threshold_mismatch_is_rejected_before_board_access(self):
        self.args.on_c = 23
        with patch.object(runner, 'remote') as remote, self.assertRaisesRegex(ValueError, 'do not match'):
            runner.provision(self.args)
        remote.assert_not_called()


if __name__ == '__main__':
    unittest.main()

"""Threshold selection, real-reading calibration and restoration failure paths."""
import contextlib
import importlib.util
import io
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class AlarmDemoTests(unittest.TestCase):
    def setUp(self):
        self.config = types.SimpleNamespace(
            SENSOR_MODEL='BMP280', I2C_ID=0, I2C_SCL_PIN=1, I2C_SDA_PIN=0,
            I2C_ADDRESS=0x76, LED_PIN='LED', SAMPLING_MS=1000, FILTER_WINDOW=3,
            TEMP_MIN_C=-40, TEMP_MAX_C=85, PRESSURE_MIN_PA=30000,
            PRESSURE_MAX_PA=110000, ALARM_THRESHOLD_C=30, ALARM_CLEAR_C=28,
            PUBLISH_ENABLED=True, CHECK_BROKER_AT_BOOT=True)
        self.sensor = Mock()
        self.pin, self.i2c, self.sensor_factory = Mock(OUT=1), Mock(), Mock(return_value=self.sensor)
        self.loop = types.SimpleNamespace(main=Mock())
        self.app = types.SimpleNamespace(main=Mock())
        self.modules = patch.dict(sys.modules, {
            'events': load('alarm_events_test', 'pico/events.py'),
            'config': self.config, 'sensor_loop': self.loop, 'main': self.app,
            'machine': types.SimpleNamespace(Pin=self.pin, I2C=self.i2c),
            'bmp280': types.SimpleNamespace(BMP280=self.sensor_factory, BMP280_CASE_WEATHER=2)})
        self.modules.start()
        self.addCleanup(self.modules.stop)
        self.demo = load('alarm_demo_device_test', 'pico/alarm_demo.py')
        self.demo.time = types.SimpleNamespace(sleep_ms=Mock())
        self.output = contextlib.redirect_stdout(io.StringIO())
        self.output.__enter__()
        self.addCleanup(self.output.__exit__, None, None, None)

    def test_manual_run_uses_requested_thresholds_and_restores_on_exception(self):
        original = self.loop.main

        def application():
            self.assertEqual((self.config.ALARM_THRESHOLD_C, self.config.ALARM_CLEAR_C), (23.5, 23))
            self.assertFalse(self.config.PUBLISH_ENABLED)
            self.assertFalse(self.config.CHECK_BROKER_AT_BOOT)
            self.loop.main(publisher='publisher')
            raise RuntimeError('sensor loop interrupted')

        self.app.main.side_effect = application
        with self.assertRaisesRegex(RuntimeError, 'interrupted'):
            self.demo.run(23.5, 23, max_samples=4, local_only=True)
        original.assert_called_once_with(max_samples=4, publisher='publisher')
        self.assertIs(self.loop.main, original)
        self.assertEqual((self.config.ALARM_THRESHOLD_C, self.config.ALARM_CLEAR_C), (30, 28))
        self.assertTrue(self.config.PUBLISH_ENABLED)
        self.assertTrue(self.config.CHECK_BROKER_AT_BOOT)
        self.pin.return_value.value.assert_called_once_with(0)

    def test_ambient_uses_five_real_pairs_and_keeps_clearing_above_room_temperature(self):
        self.sensor.read.side_effect = [(20 + i / 10, 100000) for i in range(5)]

        def application():
            self.assertAlmostEqual(self.config.ALARM_THRESHOLD_C, 21.2)
            self.assertAlmostEqual(self.config.ALARM_CLEAR_C, 20.7)
            self.assertTrue(self.config.PUBLISH_ENABLED)

        self.app.main.side_effect = application
        self.demo.run(ambient_offset_c=1.0, hysteresis_c=0.5)
        self.assertEqual(self.sensor.read.call_count, 5)
        self.assertEqual(self.demo.time.sleep_ms.call_count, 4)
        self.sensor_factory.assert_called_once_with(self.i2c.return_value, addr=0x76, use_case=2)
        self.assertEqual(self.config.ALARM_THRESHOLD_C, 30)

    def test_bad_calibration_or_thresholds_never_start_the_application(self):
        for pair in ((float('nan'), 100000), (20, 20000), (20, float('inf'))):
            self.sensor.read.side_effect = None
            self.sensor.read.return_value = pair
            with self.subTest(pair=pair), self.assertRaisesRegex(ValueError, 'Invalid real sensor'):
                self.demo.run(ambient_offset_c=1)
        for kwargs in ({'on_c': 23, 'off_c': 23}, {'on_c': 85, 'off_c': 28},
                       {'ambient_offset_c': 0.5, 'hysteresis_c': 0.5},
                       {'on_c': 23, 'off_c': 22, 'max_samples': 0}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.demo.run(**kwargs)
        self.app.main.assert_not_called()
        self.assertEqual(self.config.ALARM_THRESHOLD_C, 30)

    def test_sensor_exception_aborts_calibration_and_missing_flags_stay_absent(self):
        self.sensor.read.side_effect = OSError('sensor unavailable')
        with self.assertRaises(OSError):
            self.demo.run(ambient_offset_c=1)
        self.app.main.assert_not_called()
        del self.config.PUBLISH_ENABLED
        del self.config.CHECK_BROKER_AT_BOOT
        self.demo.run(23.5, 23, local_only=True)
        self.assertFalse(hasattr(self.config, 'PUBLISH_ENABLED'))
        self.assertFalse(hasattr(self.config, 'CHECK_BROKER_AT_BOOT'))


class AlarmDemoCliTests(unittest.TestCase):
    def setUp(self):
        self.cli = load('alarm_demo_cli_test', 'pc/run_alarm_demo.py')

    def test_invalid_cli_rejected_before_serial_access(self):
        cases = (['--on-c', '23'], ['--on-c', '23', '--off-c', '24'],
                 ['--on-c', 'nan', '--off-c', '20'],
                 ['--ambient-offset-c', 'inf'],
                 ['--ambient-offset-c', '0.5', '--hysteresis-c', '0.5'],
                 ['--ambient-offset-c', '1', '--off-c', '20'],
                 ['--on-c', '23', '--off-c', '22', '--hysteresis-c', '0.5'],
                 ['--on-c', '23', '--off-c', '22', '--samples', '0'])
        with patch.object(self.cli.subprocess, 'run') as command:
            for args in cases:
                with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as error:
                        self.cli.main(args)
                    self.assertEqual(error.exception.code, 2)
            command.assert_not_called()

    def test_code_and_cleanup_for_a_successful_run(self):
        import ast
        result = types.SimpleNamespace(returncode=0, stdout='defaults reloaded')
        with patch.object(self.cli.subprocess, 'run', return_value=result) as command:
            with contextlib.redirect_stdout(io.StringIO()):
                code = self.cli.main(['--port', 'COM9', '--on-c', '23.5', '--off-c', '23',
                                      '--samples', '4', '--local-only'])
        self.assertEqual(code, 0)
        self.assertEqual(command.call_count, 2)
        args = command.call_args_list[0].args[0]
        self.assertEqual(args[1:6], ['-m', 'mpremote', 'connect', 'COM9', 'exec'])
        call = ast.parse(args[-1]).body[-1].value
        values = {k.arg: ast.literal_eval(k.value) for k in call.keywords}
        self.assertEqual((values['on_c'], values['off_c'], values['max_samples']), (23.5, 23, 4))
        self.assertTrue(values['local_only'])

    def test_ambient_cli_defaults_and_cleanup_failure(self):
        args = self.cli.parse_args(['--ambient-offset-c', '1'])
        self.assertEqual(args.hysteresis_c, 0.5)
        results = [types.SimpleNamespace(returncode=0), types.SimpleNamespace(returncode=1)]
        with patch.object(self.cli.subprocess, 'run', side_effect=results):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(self.cli.main(['--ambient-offset-c', '1']), 1)

    def test_interrupt_still_attempts_cleanup(self):
        results = [KeyboardInterrupt(), types.SimpleNamespace(returncode=0, stdout='restored')]
        with patch.object(self.cli.subprocess, 'run', side_effect=results) as command:
            with contextlib.redirect_stdout(io.StringIO()):
                result = self.cli.main(['--on-c', '23.5', '--off-c', '23'])
        self.assertEqual(result, 130)
        self.assertEqual(command.call_count, 2)

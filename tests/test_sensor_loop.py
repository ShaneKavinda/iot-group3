"""Host simulation checks for M06 scheduling, logging, and read recovery."""
import contextlib
import importlib.util
import io
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


def load_loop():
    """Load sensor_loop.py with its pure events dependency."""
    events_spec = importlib.util.spec_from_file_location(
        "loop_test_events", ROOT / "pico" / "events.py")
    events = importlib.util.module_from_spec(events_spec)
    events_spec.loader.exec_module(events)
    with patch.dict(sys.modules, {"events": events}):
        loop_spec = importlib.util.spec_from_file_location(
            "sensor_loop_test", ROOT / "pico" / "sensor_loop.py")
        loop = importlib.util.module_from_spec(loop_spec)
        loop_spec.loader.exec_module(loop)
    return loop


class FakeClock:
    """Small wrapping clock implementing the MicroPython ticks API."""

    def __init__(self):
        self.now = 250
        self.period = 256

    def ticks_ms(self):
        return self.now

    def ticks_add(self, ticks, delta):
        return (ticks + delta) % self.period

    def ticks_diff(self, first, second):
        return (first - second + self.period // 2) % self.period - self.period // 2

    def sleep_ms(self, duration):
        self.now = (self.now + duration) % self.period


class SensorLoopTests(unittest.TestCase):
    def test_elapsed_time_across_multiple_wraps(self):
        loop = load_loop()
        clock = FakeClock()
        settings = types.SimpleNamespace(
            SAMPLING_MS=20, FILTER_WINDOW=1,
            TEMP_MIN_C=-40, TEMP_MAX_C=85,
            PRESSURE_MIN_PA=30000, PRESSURE_MAX_PA=110000,
            ALARM_THRESHOLD_C=30, ALARM_CLEAR_C=28)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            loop.run_loop(
                types.SimpleNamespace(read=lambda: (25, 100000)),
                types.SimpleNamespace(value=lambda state: None), settings,
                max_samples=40, clock=clock,
                heap=types.SimpleNamespace(mem_free=lambda: 4096))
        samples = [line for line in output.getvalue().splitlines()
                   if line.startswith("elapsed_s=")]
        elapsed = [float(line.split()[0].split("=")[1]) for line in samples]
        self.assertEqual(elapsed, [index * 20 / 1000 for index in range(40)])
        self.assertEqual(output.getvalue().count("measurement_status=ready"), 1)

    def test_alarm_led_clear_and_recovery_with_filter(self):
        loop = load_loop()
        clock = FakeClock()
        readings = iter([(90, 100000), OSError("read failed"),
                         (33, 100000), (90, 100000), OSError("read failed"),
                         (29, 100000), (28, 100000), (24, 100000)])

        def read():
            reading = next(readings)
            if isinstance(reading, Exception):
                raise reading
            return reading

        led = Mock()
        settings = types.SimpleNamespace(
            SAMPLING_MS=20, FILTER_WINDOW=3,
            TEMP_MIN_C=-40, TEMP_MAX_C=85,
            PRESSURE_MIN_PA=30000, PRESSURE_MAX_PA=110000,
            ALARM_THRESHOLD_C=30, ALARM_CLEAR_C=28)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            loop.run_loop(types.SimpleNamespace(read=read), led, settings,
                          max_samples=8, clock=clock,
                          heap=types.SimpleNamespace(mem_free=lambda: 4096))
        text = output.getvalue()
        samples = [line for line in text.splitlines()
                   if line.startswith("elapsed_s=")]
        self.assertEqual([call.args[0] for call in led.value.call_args_list],
                         [0, 0, 0, 1, 1, 1, 1, 1, 0])
        self.assertEqual(text.count("alarm_transition=activated"), 1)
        self.assertEqual(text.count("alarm_transition=cleared"), 1)
        self.assertEqual(text.count("measurement_status=ready"), 1)
        self.assertLess(text.index("sensor_errors=1"),
                        text.index("measurement_status=ready"))
        self.assertIn("proc_temp_c=31.00", samples[5])
        self.assertIn("proc_temp_c=30.00", samples[6])
        self.assertIn("proc_temp_c=27.00", samples[7])
        self.assertIn("invalid_count=2 sensor_errors=2", samples[7])
        self.assertIn("valid=false alarm=true led=on", samples[3])
        self.assertIn("valid=false alarm=true led=on", samples[4])
        self.assertEqual([float(line.split()[0].split("=")[1])
                          for line in samples],
                         [index * 20 / 1000 for index in range(8)])

    def test_wrap_safe_schedule_logs_and_continues_after_read_error(self):
        loop = load_loop()
        clock = FakeClock()

        class Sensor:
            def __init__(self):
                self.calls = 0

            def read(self):
                self.calls += 1
                clock.now = (clock.now + 5) % clock.period
                if self.calls == 1:
                    return 31.0, 100000.0
                raise OSError("read failed")

        class Led:
            def __init__(self):
                self.values = []

            def value(self, state):
                self.values.append(state)

        settings = types.SimpleNamespace(
            SAMPLING_MS=20, FILTER_WINDOW=1,
            TEMP_MIN_C=-40, TEMP_MAX_C=85,
            PRESSURE_MIN_PA=30000, PRESSURE_MAX_PA=110000,
            ALARM_THRESHOLD_C=30, ALARM_CLEAR_C=28)
        output = io.StringIO()
        led = Led()
        with contextlib.redirect_stdout(output):
            loop.run_loop(Sensor(), led, settings, max_samples=2,
                          clock=clock,
                          heap=types.SimpleNamespace(mem_free=lambda: 4096))

        text = output.getvalue()
        self.assertEqual(text.count("raw_temp_c="), 2)
        self.assertIn("proc_pressure_pa=100000.00", text)
        self.assertIn("free_heap_bytes=4096", text)
        self.assertIn("pico_ticks_ms=", text)
        self.assertIn("alarm_transition=activated", text)
        self.assertIn("sensor_errors=1 error=read failed", text)
        self.assertEqual(led.values, [0, 1, 1])
        self.assertEqual(clock.now, 34)

    def test_m07_publishes_immediate_alarm_before_due_telemetry(self):
        loop = load_loop()
        clock = FakeClock()
        readings = iter([(25, 100000), (31, 100000), (31, 100000),
                         (27, 100000), (27, 100000)])
        calls = []

        class Publisher:
            def publish_alarm(self, result):
                calls.append(("alarm", result["alarm"]))

            def publish_telemetry(self, result):
                calls.append(("telemetry", result["alarm"]))

        settings = types.SimpleNamespace(
            SAMPLING_MS=20, FILTER_WINDOW=1, PUBLISH_MS=40,
            TEMP_MIN_C=-40, TEMP_MAX_C=85,
            PRESSURE_MIN_PA=30000, PRESSURE_MAX_PA=110000,
            ALARM_THRESHOLD_C=30, ALARM_CLEAR_C=28)
        with contextlib.redirect_stdout(io.StringIO()):
            loop.run_loop(
                types.SimpleNamespace(read=lambda: next(readings)),
                types.SimpleNamespace(value=lambda state: None), settings,
                max_samples=5, clock=clock,
                heap=types.SimpleNamespace(mem_free=lambda: 4096),
                publisher=Publisher(), publish_ms=40)

        self.assertEqual(calls, [
            ("alarm", True), ("telemetry", True),
            ("alarm", False), ("telemetry", False),
        ])

    def test_m07_skips_invalid_sample_publication_but_keeps_slot_schedule(self):
        loop = load_loop()
        clock = FakeClock()
        readings = iter([(90, 100000), (25, 100000), (26, 100000)])
        calls = []

        class Publisher:
            def publish_alarm(self, result):
                calls.append("alarm")

            def publish_telemetry(self, result):
                calls.append(result["proc_temp_c"])

        settings = types.SimpleNamespace(
            SAMPLING_MS=20, FILTER_WINDOW=1, PUBLISH_MS=40,
            TEMP_MIN_C=-40, TEMP_MAX_C=85,
            PRESSURE_MIN_PA=30000, PRESSURE_MAX_PA=110000,
            ALARM_THRESHOLD_C=30, ALARM_CLEAR_C=28)
        with contextlib.redirect_stdout(io.StringIO()):
            loop.run_loop(
                types.SimpleNamespace(read=lambda: next(readings)),
                types.SimpleNamespace(value=lambda state: None), settings,
                max_samples=3, clock=clock,
                heap=types.SimpleNamespace(mem_free=lambda: 4096),
                publisher=Publisher(), publish_ms=40)

        self.assertEqual(calls, [26])

    def test_m07_callback_errors_do_not_stop_sensor_or_led_processing(self):
        loop = load_loop()
        clock = FakeClock()

        class BrokenPublisher:
            def publish_alarm(self, result):
                raise OSError("alarm publish failed")

            def publish_telemetry(self, result):
                raise OSError("telemetry publish failed")

        settings = types.SimpleNamespace(
            SAMPLING_MS=20, FILTER_WINDOW=1, PUBLISH_MS=20,
            TEMP_MIN_C=-40, TEMP_MAX_C=85,
            PRESSURE_MIN_PA=30000, PRESSURE_MAX_PA=110000,
            ALARM_THRESHOLD_C=30, ALARM_CLEAR_C=28)
        led = Mock()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            loop.run_loop(
                types.SimpleNamespace(read=lambda: (31, 100000)), led, settings,
                max_samples=3, clock=clock,
                heap=types.SimpleNamespace(mem_free=lambda: 4096),
                publisher=BrokenPublisher(), publish_ms=20)

        sample_lines = [line for line in output.getvalue().splitlines()
                if line.startswith("elapsed_s=")]
        self.assertEqual(len(sample_lines), 3)
        self.assertIn("publish_callback=failed kind=alarm", output.getvalue())
        self.assertIn("publish_callback=failed kind=telemetry", output.getvalue())
        self.assertEqual([call.args[0] for call in led.value.call_args_list],
                         [0, 1, 1, 1])


class SensorStartupTests(unittest.TestCase):
    def setUp(self):
        self.loop = load_loop()
        self.config = types.SimpleNamespace(
            SENSOR_MODEL="BMP280", I2C_ID=0, I2C_SCL_PIN=1,
            I2C_SDA_PIN=0, I2C_ADDRESS=0x76, LED_PIN="LED",
            SAMPLING_MS=1000, FILTER_WINDOW=3,
            TEMP_MIN_C=-40, TEMP_MAX_C=85,
            PRESSURE_MIN_PA=30000, PRESSURE_MAX_PA=110000,
            ALARM_THRESHOLD_C=30, ALARM_CLEAR_C=28)
        self.pin = Mock(OUT=1)
        self.i2c = Mock()
        self.sensor = Mock(chip_id=bytes([0x58]))
        self.bmp280 = Mock(return_value=self.sensor)
        self.modules = patch.dict(sys.modules, {
            "config": self.config,
            "machine": types.SimpleNamespace(I2C=self.i2c, Pin=self.pin),
            "bmp280": types.SimpleNamespace(
                BMP280=self.bmp280, BMP280_CASE_WEATHER=2)})
        self.modules.start()
        self.addCleanup(self.modules.stop)

    def test_invalid_config_does_not_initialize_hardware(self):
        for field, value in (("ALARM_THRESHOLD_C", 85),
                             ("ALARM_CLEAR_C", -40), ("SAMPLING_MS", 0),
                             ("FILTER_WINDOW", 2), ("SENSOR_MODEL", "BME280")):
            with self.subTest(field=field), patch.object(self.config, field, value):
                with patch.object(self.loop, "run_loop") as run_loop:
                    with self.assertRaises(ValueError):
                        self.loop.main(max_samples=1)
                    run_loop.assert_not_called()
            self.pin.assert_not_called()
            self.i2c.assert_not_called()
            self.bmp280.assert_not_called()

    def test_invalid_m07_publish_interval_does_not_initialize_hardware(self):
        with patch.object(self.config, "PUBLISH_MS", 0, create=True):
            with self.assertRaisesRegex(ValueError, "PUBLISH_MS"):
                self.loop.main(max_samples=1, publisher=object())
        self.pin.assert_not_called()
        self.i2c.assert_not_called()
        self.bmp280.assert_not_called()

    def test_invalid_watchdog_settings_fail_before_hardware_initialization(self):
        for timeout in (True, 0, -1, 8389, 8000.0, 1000):
            with self.subTest(timeout=timeout):
                with patch.object(self.config, "WATCHDOG_MS", timeout, create=True):
                    with self.assertRaisesRegex(ValueError, "WATCHDOG_MS"):
                        self.loop.main(max_samples=1)
        self.pin.assert_not_called()

    def test_watchdog_shorter_than_reconnect_is_rejected(self):
        with patch.object(self.config, "WATCHDOG_MS", 5000, create=True):
            with patch.object(self.config, "PUBLISH_MS", 5000, create=True):
                with self.assertRaisesRegex(ValueError, "reconnect timeout"):
                    self.loop.main(max_samples=1, publisher=object())
        self.pin.assert_not_called()

    def test_startup_initializes_led_off_and_reports_calibration(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            with patch.object(self.loop, "run_loop") as run_loop:
                self.loop.main(max_samples=2)
        self.assertEqual(self.pin.call_args_list[0].args, ("LED", self.pin.OUT))
        self.assertEqual(self.pin.call_args_list[0].kwargs, {"value": 0})
        self.i2c.assert_called_once_with(
            0, scl=self.pin.return_value, sda=self.pin.return_value)
        self.bmp280.assert_called_once_with(
            self.i2c.return_value, addr=0x76, use_case=2)
        run_loop.assert_called_once_with(
            self.sensor, self.pin.return_value, self.config, max_samples=2)
        text = output.getvalue()
        self.assertIn("chip_id=0x58 address=0x76", text)
        self.assertIn("sensor_init=ok calibration_status=loaded", text)
        self.assertIn("calibration_check=p1_nonzero", text)
        self.assertIn("measurement_status=awaiting_first_valid_sample", text)
        self.assertNotIn("measurement_status=ready", text)

    def test_failed_sensor_initialization_does_not_report_success(self):
        for factory in (self.i2c, self.bmp280):
            with self.subTest(factory=factory):
                factory.side_effect = OSError("sensor unavailable")
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    with patch.object(self.loop, "run_loop") as run_loop:
                        with self.assertRaisesRegex(OSError, "sensor unavailable"):
                            self.loop.main(max_samples=1)
                        run_loop.assert_not_called()
                factory.side_effect = None
                self.assertIn("sensor_init=failed calibration_status=not_confirmed",
                              output.getvalue())
                self.assertNotIn("sensor_init=ok", output.getvalue())
                self.assertNotIn("measurement_status=ready", output.getvalue())


class M08DiagnosticsTests(unittest.TestCase):
    def test_watchdog_is_fed_between_slow_alarm_and_telemetry(self):
        loop, clock = load_loop(), FakeClock()
        actions, last_feed = [], [clock.ticks_ms()]

        def feed():
            self.assertLess(clock.ticks_diff(clock.ticks_ms(), last_feed[0]), 50)
            last_feed[0] = clock.ticks_ms()
            actions.append("feed")

        def publish(kind):
            self.assertLess(clock.ticks_diff(clock.ticks_ms(), last_feed[0]), 50)
            actions.append(kind)
            clock.sleep_ms(40)

        readings = iter([(25, 100000), (31, 100000)])
        settings = types.SimpleNamespace(
            SAMPLING_MS=20, FILTER_WINDOW=1, PUBLISH_MS=20,
            TEMP_MIN_C=-40, TEMP_MAX_C=85, PRESSURE_MIN_PA=30000,
            PRESSURE_MAX_PA=110000, ALARM_THRESHOLD_C=30, ALARM_CLEAR_C=28)
        publisher = types.SimpleNamespace(
            publish_alarm=lambda result: publish("alarm"),
            publish_telemetry=lambda result: publish("telemetry"))
        with contextlib.redirect_stdout(io.StringIO()):
            loop.run_loop(types.SimpleNamespace(read=lambda: next(readings)), Mock(),
                          settings, max_samples=2, clock=clock,
                          heap=types.SimpleNamespace(mem_free=lambda: 4096),
                          publisher=publisher, watchdog=types.SimpleNamespace(feed=feed))
        index = actions.index("alarm")
        self.assertEqual(actions[index:index + 3], ["alarm", "feed", "telemetry"])

    def test_watchdog_fed_and_diag_line_printed_each_publish_slot(self):
        loop = load_loop()
        clock = FakeClock()
        feeds = []
        watchdog = types.SimpleNamespace(feed=lambda: feeds.append(1))
        publisher = types.SimpleNamespace(
            session_id="s1", reconnect_count=2, connected=False,
            publish_alarm=lambda result: None, publish_telemetry=lambda result: None)
        settings = types.SimpleNamespace(
            SAMPLING_MS=20, FILTER_WINDOW=1, PUBLISH_MS=20,
            TEMP_MIN_C=-40, TEMP_MAX_C=85,
            PRESSURE_MIN_PA=30000, PRESSURE_MAX_PA=110000,
            ALARM_THRESHOLD_C=30, ALARM_CLEAR_C=28)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            loop.run_loop(
                types.SimpleNamespace(read=lambda: (25, 100000)), Mock(), settings,
                max_samples=3, clock=clock,
                heap=types.SimpleNamespace(mem_free=lambda: 4096),
                publisher=publisher, publish_ms=20, watchdog=watchdog)

        diag = [line for line in output.getvalue().splitlines()
                if line.startswith("M08 diag")]
        self.assertTrue(diag)
        self.assertIn("session_id=s1", diag[0])
        self.assertIn("reconnect_count=2 connected=0 led_state=0", diag[0])
        self.assertIn("free_heap_bytes=4096 queued_events=0", diag[0])
        self.assertGreaterEqual(len(feeds), 3)  # At least once per sample.

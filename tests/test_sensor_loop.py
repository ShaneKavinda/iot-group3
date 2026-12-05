"""Host simulation checks for M06 scheduling, logging, and read recovery."""
import contextlib
import importlib.util
import io
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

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

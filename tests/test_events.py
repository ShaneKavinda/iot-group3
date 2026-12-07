"""Host-only unit tests for pico/events.py; no MicroPython hardware imports."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load_events():
    """Load events.py directly without importing the Pico package."""
    spec = importlib.util.spec_from_file_location("m06_events", ROOT / "pico" / "events.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class EventLogicTests(unittest.TestCase):
    def test_range_rejects_invalid_without_filtering_or_alarm(self):
        events = load_events()
        processor = events.SensorProcessor(
            -40, 85, 30000, 110000, 30, 28, 3)
        first = processor.process(29, 100000)
        rejected = processor.process(90, 100000)
        self.assertTrue(first["valid"])
        self.assertFalse(rejected["valid"])
        self.assertIsNone(rejected["proc_temp_c"])
        self.assertEqual(len(processor.temp_filter.values), 1)
        self.assertEqual(len(processor.pressure_filter.values), 1)
        self.assertFalse(processor.alarm_detector.alarm)
        self.assertEqual(processor.invalid_count, 1)
        for invalid in ((float("nan"), 100000), (25, float("inf")),
                        (25, 20000), ("bad", 100000)):
            self.assertFalse(events.is_valid_reading(
                invalid[0], invalid[1], -40, 85, 30000, 110000))
        self.assertFalse(processor.process("bad", 100000)["valid"])
        self.assertEqual(processor.invalid_count, 2)
        self.assertEqual(len(processor.temp_filter.values), 1)

    def test_filter_warmup_uses_available_samples(self):
        average = load_events().MovingAverage(3)
        self.assertEqual(average.add(3), 3)
        self.assertEqual(average.add(6), 4.5)
        self.assertEqual(average.add(9), 6)
        self.assertEqual(average.add(12), 9)
        self.assertEqual(average.values, [6, 9, 12])

    def test_alarm_hysteresis_does_not_toggle_between_thresholds(self):
        detector = load_events().AlarmDetector(30, 28)
        self.assertEqual(detector.update(30), (False, False))
        self.assertEqual(detector.update(30.1), (True, True))
        for temp_c in (28, 28.5, 29.9, 30):
            self.assertEqual(detector.update(temp_c), (True, False))
        self.assertEqual(detector.update(27.9), (False, True))
        self.assertEqual(detector.update(28), (False, False))

    def test_invalid_configuration_is_rejected(self):
        events = load_events()
        valid = (1000, 3, -40, 85, 30000, 110000, 30, 28)
        events.validate_config(*valid)
        invalid_configs = (
            (0,) + valid[1:],
            (valid[0], 0) + valid[2:],
            (valid[0], 2) + valid[2:],
            (valid[0], 6) + valid[2:],
            valid[:6] + (28, 30),
            valid[:4] + (110000, 30000) + valid[6:],
            valid[:2] + (85, 85) + valid[4:],
            valid[:2] + (float("inf"),) + valid[3:],
        )
        for config in invalid_configs:
            with self.subTest(config=config):
                with self.assertRaises(ValueError):
                    events.validate_config(*config)
        with self.assertRaises(ValueError):
            events.AlarmDetector(float("inf"), 28)

    def test_alarm_thresholds_must_be_reachable_with_valid_readings(self):
        events = load_events()
        for threshold, clear in ((85, 28), (30, -40), (86, 28), (30, -41)):
            with self.subTest(threshold=threshold, clear=clear):
                with self.assertRaisesRegex(ValueError, "TEMP_MIN_C <"):
                    events.validate_config(
                        1000, 3, -40, 85, 30000, 110000, threshold, clear)
        processor = events.SensorProcessor(-40, 85, 30000, 110000, 30, 28, 1)
        self.assertTrue(processor.process(85, 100000)["alarm"])
        self.assertFalse(processor.process(-40, 100000)["alarm"])

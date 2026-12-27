"""Host checks for the M15 padding evidence helper."""
import importlib
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(ROOT / "pc"), *sys.path]):
    check_m15 = importlib.import_module("check_m15")
with patch.object(sys, "path", [str(ROOT / "tests"), *sys.path]):
    loop_tests = importlib.import_module("test_sensor_loop")
    telemetry_tests = importlib.import_module("test_telemetry")
    subscriber_tests = importlib.import_module("test_subscribe_telemetry")


class M15EvidenceTests(unittest.TestCase):
    def test_summary_marks_exact_d1_sizes_and_wire_distinction(self):
        defense = check_m15.load_defense()
        summary = check_m15.build_summary(defense)
        self.assertEqual(summary["padding_target_bytes"], 320)
        self.assertEqual(
            summary["host_encoded_application_bytes"]["d1_padded"]["telemetry"], 320)
        self.assertEqual(
            summary["host_encoded_application_bytes"]["d1_padded"]["alarm"], 320)
        natural = summary["host_encoded_application_bytes"]["b0_natural"]
        self.assertNotEqual(natural["telemetry"], natural["alarm"])
        wire = summary["published_b0_wire_vs_application"]["observed_ipv4_length_bytes"]
        self.assertGreater(wire["alarm_typical"], natural["alarm"])

    def test_cli_writes_summary(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "m15_summary.json"
            self.assertEqual(check_m15.main(["--output", str(output)]), 0)
            self.assertTrue(output.is_file())


class M15RuntimeTests(unittest.TestCase):
    def test_real_publisher_retains_b0_schedule_and_subscriber_accepts_all_messages(self):
        subscriber = subscriber_tests.load_subscriber()
        telemetry = telemetry_tests.load_publisher()
        settings = SimpleNamespace(SAMPLING_MS=20, FILTER_WINDOW=1, PUBLISH_MS=40,
            TEMP_MIN_C=-40, TEMP_MAX_C=85, PRESSURE_MIN_PA=30000, PRESSURE_MAX_PA=110000,
            ALARM_THRESHOLD_C=30, ALARM_CLEAR_C=28)
        for temperatures in ([25, 31, 31, 27, 27], [25, 25, 31, 31, 27]):
            histories = {}
            for mode in ('B0', 'D1'):
                clock = loop_tests.FakeClock()
                values = iter(temperatures)
                published = []

                def publish(topic, payload, qos, retain):
                    message = subscriber.decode_message(payload)
                    pad = message.pop('pad', None)
                    self.assertEqual(pad is not None, mode == 'D1')
                    if mode == 'D1':
                        self.assertEqual(len(payload), 320)
                    published.append((clock.ticks_ms(), topic, qos, retain, message))

                publisher = telemetry.TelemetryPublisher(SimpleNamespace(publish=publish),
                    'iot/group3/sensor', 0, 'pico-test', 'session', defense_mode=mode)
                with contextlib.redirect_stdout(io.StringIO()):
                    loop_tests.load_loop().run_loop(
                        SimpleNamespace(read=lambda: (next(values), 100000)),
                        SimpleNamespace(value=lambda state: None), settings,
                        max_samples=5, clock=clock, heap=SimpleNamespace(mem_free=lambda: 4096),
                        publisher=publisher, publish_ms=40)
                self.assertEqual(len(published), 4)
                self.assertEqual([row[4]['kind'] for row in published],
                                 ['alarm', 'telemetry', 'alarm', 'telemetry'])
                self.assertEqual([row[0] for row in published if row[4]['kind'] == 'telemetry'],
                                 [34, 74])
                self.assertEqual([row[4]['event_state'] for row in published
                                  if row[4]['kind'] == 'alarm'], ['active', 'cleared'])
                histories[mode] = published
            self.assertEqual(histories['B0'], histories['D1'])


if __name__ == "__main__":
    unittest.main()

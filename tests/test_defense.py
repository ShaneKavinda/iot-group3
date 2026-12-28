"""Host tests for M15 D1 MQTT application-payload padding."""
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load_defense():
    spec = importlib.util.spec_from_file_location(
        "defense_test", ROOT / "pico" / "defense.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sample_message(kind="telemetry"):
    message = {
        "schema_version": 1,
        "device_id": "pico-w-sensor-01",
        "session_id": "0123456789abcdef",
        "seq": 12,
        "kind": kind,
        "temp_c": 23.5,
        "pressure_pa": 100200.0,
        "alarm": kind == "alarm",
    }
    if kind == "alarm":
        message["event_id"] = "0123456789abcdef-e000001"
        message["event_state"] = "active"
    return message


class DefensePaddingTests(unittest.TestCase):
    def setUp(self):
        self.defense = load_defense()

    def test_b0_keeps_natural_serialized_length(self):
        message = sample_message()
        payload = self.defense.encode_payload(message, mode="B0")
        self.assertEqual(payload, json.dumps(message).encode("utf-8"))
        self.assertNotIn(b'"pad"', payload)

    def test_d1_pads_telemetry_and_alarm_to_exact_target(self):
        target = self.defense.DEFAULT_PADDING_TARGET_BYTES
        for kind in ("telemetry", "alarm"):
            with self.subTest(kind=kind):
                payload = self.defense.encode_payload(
                    sample_message(kind), mode="D1",
                    padding_target_bytes=target)
                self.assertEqual(len(payload), target)
                decoded = json.loads(payload.decode("utf-8"))
                self.assertIsInstance(decoded["pad"], str)
                self.assertTrue(set(decoded["pad"]) <= {"x"})
                logical = dict(decoded)
                logical.pop("pad")
                self.assertEqual(logical, sample_message(kind))

    def test_overflow_is_reported_instead_of_truncating(self):
        message = sample_message("alarm")
        minimum = self.defense.minimum_padded_bytes(message)
        with self.assertRaisesRegex(ValueError, "padding overflow"):
            self.defense.pad_message(message, minimum - 1)

    def test_utf8_escaping_and_empty_object_at_exact_boundary(self):
        serializers = (json.dumps,
                       lambda value: json.dumps(value, ensure_ascii=False,
                                                separators=(",", ":")))
        for message in ({}, {"label": 'Helsinki \u00b0C \U0001f321 "quoted" \\ line\n'}):
            original = message.copy()
            for dumps in serializers:
                with self.subTest(message=message, dumps=dumps):
                    # Calculate the boundary independently of the size helper.
                    empty = dict(message, pad="")
                    minimum = len(dumps(empty).encode("utf-8"))
                    if dumps is json.dumps:
                        minimum -= 2 if message else 1  # Appended field is compact.
                    self.assertEqual(self.defense.minimum_padded_bytes(message, dumps), minimum)
                    for target in (minimum, minimum + 7):
                        payload = self.defense.pad_message(message, target, dumps)
                        decoded = json.loads(payload)
                        self.assertEqual(len(payload), target)
                        self.assertEqual(decoded.pop("pad"), "x" * (target - minimum))
                        self.assertEqual(decoded, original)
                    with self.assertRaisesRegex(ValueError, "padding overflow"):
                        self.defense.pad_message(message, minimum - 1, dumps)
            self.assertEqual(message, original)

    def test_invalid_targets_messages_and_serializers_are_rejected(self):
        for target in (True, False, 0, -1, 320.0, "320", None):
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, "positive integer"):
                self.defense.pad_message({}, target)
        for message in ([], None, "object", {"pad": "reserved"}):
            with self.subTest(message=message), self.assertRaises(ValueError):
                self.defense.pad_message(message, 320)
        for encoded in (b"{}", "[]", "null", "broken}"):
            with self.subTest(encoded=encoded), self.assertRaises(ValueError):
                self.defense.pad_message({}, 320, lambda value: encoded)

    def test_mode_validation_and_b0_ignores_padding_target(self):
        self.assertEqual(self.defense.validate_mode(" d1 "), "D1")
        for mode in (None, "", "unknown", 1):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                self.defense.validate_mode(mode)
        self.assertEqual(self.defense.encode_payload({}, "B0", -1), b"{}")

    def test_target_fits_longest_observed_class_of_alarm(self):
        # Phase-2 B0 alarms were 241-247 B before the pad field. Empty-pad
        # overhead must still fit inside the shared M15 target.
        observed = {
            "schema_version": 1,
            "device_id": "pico-w-sensor-01",
            "session_id": "459109488641ded4",
            "seq": 999,
            "kind": "alarm",
            "temp_c": -40.123456789,
            "pressure_pa": 110000.123456,
            "alarm": False,
            "event_id": "459109488641ded4-e000099",
            "event_state": "cleared",
        }
        minimum = self.defense.minimum_padded_bytes(observed)
        self.assertLessEqual(minimum, self.defense.DEFAULT_PADDING_TARGET_BYTES)
        payload = self.defense.pad_message(
            observed, self.defense.DEFAULT_PADDING_TARGET_BYTES)
        self.assertEqual(len(payload), self.defense.DEFAULT_PADDING_TARGET_BYTES)

    def test_d3_combines_shared_padding_and_fixed_rate_contracts(self):
        self.assertTrue(self.defense.mode_uses_fixed_rate('D3'))
        for kind in ('telemetry', 'alarm'):
            message = sample_message(kind)
            self.assertEqual(self.defense.encode_payload(message, 'D3'),
                             self.defense.encode_payload(message, 'D1'))
        with self.assertRaisesRegex(ValueError, 'padding overflow'):
            self.defense.encode_payload(sample_message(), 'D3', 16)

    def test_application_size_is_distinct_from_recorded_wire_sizes(self):
        # Published M07/M14 evidence: app payloads ~178-247 B, IP lengths
        # ~343/407 B under TLS. Padding equalizes application bytes only.
        telemetry = self.defense.encode_payload(sample_message(), mode="B0")
        alarm = self.defense.encode_payload(sample_message("alarm"), mode="B0")
        self.assertNotEqual(len(telemetry), len(alarm))
        self.assertLess(len(alarm), 343)
        self.assertLess(len(alarm), 407)
        padded = [
            self.defense.encode_payload(sample_message(kind), mode="D1",
                                        padding_target_bytes=320)
            for kind in ("telemetry", "alarm")]
        self.assertEqual(len(padded[0]), len(padded[1]))
        self.assertEqual(len(padded[0]), 320)


if __name__ == "__main__":
    unittest.main()

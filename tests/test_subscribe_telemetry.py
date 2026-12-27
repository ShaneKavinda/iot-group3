"""Host tests for M07 subscriber schema validation."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load_subscriber():
	spec = importlib.util.spec_from_file_location(
		"subscribe_telemetry_test", ROOT / "pc" / "subscribe_telemetry.py")
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


class SubscriberSchemaTests(unittest.TestCase):
	def setUp(self):
		self.subscriber = load_subscriber()

	def payload(self, kind="telemetry", **overrides):
		message = {
			"schema_version": 1, "device_id": "pico-test",
			"session_id": "session-test", "seq": 4, "kind": kind,
			"temp_c": 23.5, "pressure_pa": 100200.0, "alarm": False,
		}
		if kind == "alarm":
			message.update(event_id="session-test-e000001",
						   event_state="cleared")
		message.update(overrides)
		return json.dumps(message).encode("utf-8")

	def test_m08_receipt_records_for_valid_and_invalid_messages(self):
		good = self.subscriber.receipt_record("t0", "iot/group3/sensor", self.payload(), False)
		self.assertTrue(good["valid"])
		self.assertEqual((good["session_id"], good["seq"], good["kind"]),
						 ("session-test", 4, "telemetry"))
		bad = self.subscriber.receipt_record("t1", "iot/group3/sensor", b"not json", False)
		self.assertFalse(bad["valid"])
		self.assertEqual(bad["payload_bytes"], 8)
		self.assertNotIn("payload", bad)  # Only the size of unknown data is stored.

	def test_m08_append_record_writes_one_flushed_json_line(self):
		with tempfile.TemporaryDirectory() as directory:
			path = Path(directory) / "receipts.jsonl"
			with path.open("a", encoding="utf-8") as handle:
				self.subscriber.append_record(handle, {"seq": 1})
				self.subscriber.append_record(handle, {"seq": 2})
				# Readable before close: each line is flushed immediately.
				lines = path.read_text(encoding="utf-8").splitlines()
			self.assertEqual([json.loads(line)["seq"] for line in lines], [1, 2])

	def test_accepts_telemetry_and_alarm_messages(self):
		telemetry = self.subscriber.decode_message(self.payload())
		alarm = self.subscriber.decode_message(self.payload("alarm"))
		self.assertEqual(telemetry["kind"], "telemetry")
		self.assertEqual(alarm["event_state"], "cleared")

	def test_accepts_optional_m15_pad_field(self):
		padded = self.payload(pad="x" * 40)
		message = self.subscriber.decode_message(padded)
		self.assertEqual(message["pad"], "x" * 40)
		receipt = self.subscriber.receipt_record(
			"t0", "iot/group3/sensor", padded, False)
		self.assertTrue(receipt["valid"])
		self.assertEqual(receipt["payload_bytes"], len(padded))

	def test_rejects_malformed_and_invalid_schema_messages(self):
		cases = (
			b"not json", b"[]", self.payload(schema_version=True),
			self.payload(seq=-1), self.payload(temp_c=float("nan")),
			self.payload("alarm", alarm=True),
			self.payload("alarm", event_id=""),
			self.payload(event_id="unexpected"),
			self.payload(pad=12),
		)
		for payload in cases:
			with self.subTest(payload=payload), self.assertRaises(ValueError):
				self.subscriber.decode_message(payload)

	def test_loads_pc_mqtt_settings_and_resolves_ca(self):
		with tempfile.TemporaryDirectory() as directory:
			root = Path(directory)
			ca = root / "ca.crt"
			ca.write_bytes(b"not parsed by this config test")
			config_path = root / "config.json"
			config_path.write_text(json.dumps({"mqtt": {
				"host": "broker.test", "port": 8883,
				"username": "test-user", "password": "test-password",
				"topic": "iot/group3/sensor", "qos": 0,
				"ca_file": str(ca), "verify_server_identity": True,
			}}), encoding="utf-8")
			config = self.subscriber.load_config(config_path)
			self.assertEqual(config["topic"], "iot/group3/sensor")
			self.assertEqual(config["ca_file"], str(ca.resolve()))

	def test_missing_ca_is_rejected(self):
		with tempfile.TemporaryDirectory() as directory:
			config_path = Path(directory) / "config.json"
			config_path.write_text(json.dumps({"mqtt": {
				"host": "broker.test", "port": 8883,
				"username": "u", "password": "p",
				"topic": "iot/group3/sensor", "qos": 0,
				"ca_file": "missing.crt", "verify_server_identity": True,
			}}), encoding="utf-8")
			with self.assertRaisesRegex(ValueError, "CA file is missing"):
				self.subscriber.load_config(config_path)


if __name__ == "__main__":
	unittest.main()
# End of test module.


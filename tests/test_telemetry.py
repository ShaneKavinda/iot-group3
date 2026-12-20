"""Host tests for the MicroPython-compatible M07 telemetry publisher."""
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load_publisher():
	spec = importlib.util.spec_from_file_location(
		"telemetry_test", ROOT / "pico" / "telemetry.py")
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


class FakeClient:
	def __init__(self):
		self.calls = []
		self.failure = None

	def publish(self, topic, payload, qos, retain=False):
		self.calls.append((topic, payload, qos, retain))
		if self.failure is not None:
			raise self.failure


def reading(alarm=False, changed=False):
	return {"valid": True, "proc_temp_c": 31.25,
			"proc_pressure_pa": 100123.5, "alarm": alarm,
			"changed": changed}


class TelemetryPublisherTests(unittest.TestCase):
	def setUp(self):
		self.module = load_publisher()
		self.client = FakeClient()
		self.publisher = self.module.TelemetryPublisher(
			self.client, "iot/group3/sensor", 0, "pico-test", "session-test")

	def messages(self):
		return [json.loads(payload.decode("utf-8"))
				for _, payload, _, _ in self.client.calls]

	def test_telemetry_schema_and_nonretained_default_publish(self):
		self.assertTrue(self.publisher.publish_telemetry(reading()))
		topic, payload, qos, retain = self.client.calls[0]
		message = json.loads(payload.decode("utf-8"))
		self.assertEqual(topic, b"iot/group3/sensor")
		self.assertFalse(retain)
		self.assertEqual(qos, 0)
		self.assertEqual(message, {
			"schema_version": 1, "device_id": "pico-test",
			"session_id": "session-test", "seq": 0, "kind": "telemetry",
			"temp_c": 31.25, "pressure_pa": 100123.5, "alarm": False,
		})

	def test_alarm_events_have_unique_ids_and_share_sequence_space(self):
		self.publisher.publish_alarm(reading(alarm=True, changed=True))
		self.publisher.publish_alarm(reading(alarm=False, changed=True))
		self.publisher.publish_telemetry(reading())
		messages = self.messages()
		self.assertEqual([message["seq"] for message in messages], [0, 1, 2])
		self.assertEqual([message["event_state"] for message in messages[:2]],
						 ["active", "cleared"])
		self.assertEqual(messages[0]["event_id"], "session-test-e000001")
		self.assertEqual(messages[1]["event_id"], "session-test-e000002")
		self.assertTrue(messages[0]["alarm"])
		self.assertFalse(messages[1]["alarm"])

	def test_invalid_or_nontransition_readings_are_not_published(self):
		invalid = dict(reading(), valid=False)
		self.assertFalse(self.publisher.publish_telemetry(invalid))
		with self.assertRaisesRegex(ValueError, "state transition"):
			self.publisher.publish_alarm(reading())
		self.assertEqual(self.client.calls, [])

	def test_failed_publish_consumes_sequence_without_raising(self):
		self.client.failure = OSError("connection lost")
		self.assertFalse(self.publisher.publish_telemetry(reading()))
		self.client.failure = None
		self.assertTrue(self.publisher.publish_telemetry(reading()))
		self.assertEqual([message["seq"] for message in self.messages()], [0, 1])

	def test_invalid_topic_and_qos_are_rejected(self):
		for topic, qos in (("iot/+/sensor", 0), ("iot/sensor", 2)):
			with self.subTest(topic=topic, qos=qos), self.assertRaises(ValueError):
				self.module.TelemetryPublisher(
					self.client, topic, qos, "pico-test", "session-test")


if __name__ == "__main__":
	unittest.main()
# End of test module.


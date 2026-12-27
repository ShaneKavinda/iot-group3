"""Host tests for the MicroPython-compatible M07 telemetry publisher."""
import importlib.util
import json
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


def load_publisher():
	defense_spec = importlib.util.spec_from_file_location(
		"defense", ROOT / "pico" / "defense.py")
	defense = importlib.util.module_from_spec(defense_spec)
	defense_spec.loader.exec_module(defense)
	with patch.dict(sys.modules, {"defense": defense}):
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


class CheckedWriteTests(unittest.TestCase):
    def test_partial_or_missing_count_is_an_error(self):
        module = load_publisher()
        for result in (None, 0, 2):
            with self.subTest(written=result):
                stream = Mock()
                stream.write.return_value = result
                with self.assertRaisesRegex(OSError, 'Incomplete MQTT socket write'):
                    module.CheckedWrites(stream).write(b'frame')

    def test_size_limited_write_and_other_stream_methods_are_preserved(self):
        module = load_publisher()
        stream = Mock()
        stream.write.return_value = 3
        checked = module.CheckedWrites(stream)
        self.assertEqual(checked.write(b'frame', 3), 3)
        stream.write.assert_called_once_with(b'frame', 3)
        checked.read(4)
        stream.read.assert_called_once_with(4)
        checked.close()
        stream.close.assert_called_once_with()

    def test_incomplete_frame_fails_and_reconnect_checks_the_new_socket(self):
        module = load_publisher()
        broken, healthy = Mock(), Mock()
        broken.write.return_value = None
        healthy.write.side_effect = lambda data: len(data)

        def client(stream):
            result = SimpleNamespace(sock=stream)
            result.publish = lambda topic, payload, **kwargs: result.sock.write(payload)
            return result

        publisher = module.TelemetryPublisher(client(broken), 'iot/group3/sensor',
                                              0, 'test', 'session', reconnect=lambda: client(healthy))
        self.assertFalse(publisher.publish_telemetry(reading()))
        self.assertFalse(publisher.connected)
        broken.close.assert_called_once_with()
        self.assertTrue(publisher.publish_telemetry(reading()))
        self.assertTrue(publisher.connected)
        self.assertEqual(publisher.reconnect_count, 1)
        self.assertIsInstance(publisher.client.sock, module.CheckedWrites)
        self.assertEqual(publisher.sequence, 2)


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

	def test_d1_pads_published_payloads_without_changing_timing_api(self):
		publisher = self.module.TelemetryPublisher(
			self.client, "iot/group3/sensor", 0, "pico-test", "session-test",
			defense_mode="D1", padding_target_bytes=320)
		self.assertTrue(publisher.publish_telemetry(reading()))
		self.assertTrue(publisher.publish_alarm(reading(alarm=True, changed=True)))
		sizes = [len(payload) for _, payload, _, _ in self.client.calls]
		self.assertEqual(sizes, [320, 320])
		for _, payload, _, _ in self.client.calls:
			message = json.loads(payload.decode("utf-8"))
			self.assertIn("pad", message)
			self.assertEqual(len(payload), 320)

	def test_d1_overflow_fails_closed_and_still_consumes_sequence(self):
		publisher = self.module.TelemetryPublisher(
			self.client, "iot/group3/sensor", 0, "pico-test", "session-test",
			defense_mode="D1", padding_target_bytes=16)
		self.assertFalse(publisher.publish_telemetry(reading()))
		self.assertEqual(self.client.calls, [])
		self.assertEqual(publisher.sequence, 1)

	def test_unsupported_modes_fail_during_publisher_initialization(self):
		for mode in ('D2', 'D3'):
			with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, 'not implemented'):
				self.module.TelemetryPublisher(self.client, 'iot/group3/sensor', 0,
					'pico-test', 'session', defense_mode=mode)

	def test_overflow_keeps_connection_and_next_valid_alarm_is_deliverable(self):
		reconnect = Mock()
		publisher = self.module.TelemetryPublisher(
			self.client, 'iot/group3/sensor', 1, 'pico-\u00b0C', 'session',
			reconnect=reconnect, defense_mode='D1', padding_target_bytes=16)
		self.assertFalse(publisher.publish_alarm(reading(alarm=True, changed=True)))
		self.assertTrue(publisher.connected)
		self.assertEqual(self.client.calls, [])
		reconnect.assert_not_called()
		publisher.padding_target_bytes = 320
		self.assertTrue(publisher.publish_alarm(reading(alarm=False, changed=True)))
		_, payload, qos, retain = self.client.calls[0]
		self.assertEqual((len(payload), qos, retain), (320, 1, False))
		message = json.loads(payload)
		self.assertEqual(message['seq'], 1)
		self.assertEqual(message['event_id'], 'session-e000002')
		self.assertEqual(message['device_id'], 'pico-\u00b0C')
		self.assertEqual(message['event_state'], 'cleared')


class ReconnectTests(unittest.TestCase):
	"""M08: a failed publish drops the connection; the next slot reconnects."""

	def setUp(self):
		self.module = load_publisher()
		self.broken = FakeClient()
		self.broken.failure = OSError(32)
		self.fresh = FakeClient()
		self.reconnects = []

		def reconnect():
			self.reconnects.append(1)
			return self.fresh

		self.publisher = self.module.TelemetryPublisher(
			self.broken, "iot/group3/sensor", 0, "pico-test", "session-test",
			reconnect=reconnect)

	def test_failure_then_reconnect_on_next_publish(self):
		self.assertFalse(self.publisher.publish_telemetry(reading()))  # seq 0 lost
		self.assertFalse(self.publisher.connected)
		self.assertTrue(self.publisher.publish_telemetry(reading()))   # seq 1 via new client
		self.assertEqual(len(self.reconnects), 1)
		self.assertEqual(self.publisher.reconnect_count, 1)
		self.assertIs(self.publisher.client, self.fresh)
		self.assertEqual([json.loads(p)["seq"] for _, p, _, _ in self.fresh.calls], [1])

	def test_failed_reconnect_reports_disconnected_and_retries_later(self):
		self.publisher.publish_telemetry(reading())

		def down():
			raise OSError("Wi-Fi not connected")

		self.publisher.reconnect = down
		self.assertFalse(self.publisher.publish_telemetry(reading()))
		self.assertFalse(self.publisher.connected)
		self.assertEqual(self.publisher.sequence, 2)  # IDs still consumed for reconciliation

	def test_starts_disconnected_when_boot_connect_failed(self):
		publisher = self.module.TelemetryPublisher(
			None, "iot/group3/sensor", 0, "pico-test", "session-test",
			reconnect=lambda: self.fresh)
		self.assertFalse(publisher.connected)
		self.assertTrue(publisher.publish_telemetry(reading()))
		self.assertEqual(publisher.reconnect_count, 1)


if __name__ == "__main__":
	unittest.main()
# End of test module.


"""M07 B0 telemetry schema and MQTT publisher helpers."""
import binascii
import os

try:
    import ujson as json
except ImportError:
    import json


class TelemetryPublisher:
    def __init__(self, client, topic, qos, device_id, session_id=None):
        if (not isinstance(topic, str) or not topic or "+" in topic
            or "#" in topic or "\x00" in topic):
            raise ValueError("MQTT_TOPIC must be a concrete topic")
        if type(qos) is not int or qos not in (0, 1):
            raise ValueError("MQTT_QOS must be 0 or 1 for the Pico publisher")
        if not isinstance(device_id, str) or not device_id:
            raise ValueError("MQTT_CLIENT_ID must be a non-empty string")
        self.client = client
        self.topic = topic
        self.qos = qos
        self.device_id = device_id
        self.session_id = session_id or binascii.hexlify(os.urandom(8)).decode()
        self.sequence = 0
        self.event_sequence = 0

    def publish_telemetry(self, result):
        return self._publish("telemetry", result)

    def publish_alarm(self, result):
        if not result.get("changed"):
            raise ValueError("alarm publication requires a state transition")
        self.event_sequence += 1
        event_state = "active" if result["alarm"] else "cleared"
        event_id = "{}-e{:06d}".format(self.session_id, self.event_sequence)
        return self._publish("alarm", result, event_state, event_id)

    def _publish(self, kind, result, event_state=None, event_id=None):
        if not result.get("valid"):
            return False
        temp_c = result.get("proc_temp_c")
        pressure_pa = result.get("proc_pressure_pa")
        if (type(temp_c) not in (int, float)
                or type(pressure_pa) not in (int, float)):
            return False

        sequence = self.sequence
        self.sequence += 1  # Consume IDs on failures too; QoS 0 has no delivery ack.
        message = {
            "schema_version": 1,
            "device_id": self.device_id,
            "session_id": self.session_id,
            "seq": sequence,
            "kind": kind,
            "temp_c": temp_c,
            "pressure_pa": pressure_pa,
            "alarm": bool(result["alarm"]),
        }
        if kind == "alarm":
            message["event_id"] = event_id
            message["event_state"] = event_state
        payload = json.dumps(message).encode("utf-8")
        event_label = event_id if event_id is not None else "none"
        print("M07 publish_attempt session_id={} seq={} kind={} event_id={} "
              "topic={} qos={} payload_bytes={}".format(
                  self.session_id, sequence, kind, event_label, self.topic,
                  self.qos, len(payload)))
        try:
            self.client.publish(self.topic.encode("utf-8"), payload,
                                retain=False, qos=self.qos)
        except Exception as error:
            print("M07 publish_result=failed session_id={} seq={} error={}".format(
                self.session_id, sequence,
                str(error).replace("\n", " ").replace("\r", " ")))
            return False
        print("M07 publish_result=call_returned session_id={} seq={}".format(
            self.session_id, sequence))
        return True

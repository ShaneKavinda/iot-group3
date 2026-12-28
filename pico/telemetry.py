"""M07 B0 telemetry schema and MQTT publisher helpers."""
import binascii
import errno
import os
import time

try:
    import ujson as json
except ImportError:
    import json

import defense

MAX_QUEUED_ALARMS = 8  # D2: at one alarm per slot, 8 alarms need 8 slots (40 s).


class CheckedWrites:
    """Preserve the MQTT client while rejecting incomplete stream writes.

    umqtt.simple ignores socket.write() return values. With a timed/nonblocking
    stream, None or a short count must fail the publication, not silently omit
    part of the MQTT frame and keep using that connection.
    """

    def __init__(self, stream):
        self.stream = stream

    def write(self, data, size=None):
        if size is None:
            expected = len(data)
            written = self.stream.write(data)
        else:
            expected = size
            written = self.stream.write(data, size)
        if written != expected:
            raise OSError('Incomplete MQTT socket write: expected={} written={}'.format(
                expected, written))
        return written

    def __getattr__(self, name):
        return getattr(self.stream, name)


def check_client_writes(client):
    stream = getattr(client, 'sock', None)
    if stream is not None and not isinstance(stream, CheckedWrites):
        client.sock = CheckedWrites(stream)


class TelemetryPublisher:
    def __init__(self, client, topic, qos, device_id, session_id=None,
                 reconnect=None, defense_mode="B0", padding_target_bytes=None, clock=None):
        if (not isinstance(topic, str) or not topic or "+" in topic
            or "#" in topic or "\x00" in topic):
            raise ValueError("MQTT_TOPIC must be a concrete topic")
        if type(qos) is not int or qos not in (0, 1):
            raise ValueError("MQTT_QOS must be 0 or 1 for the Pico publisher")
        if not isinstance(device_id, str) or not device_id:
            raise ValueError("MQTT_CLIENT_ID must be a non-empty string")
        self.client = client
        if client is not None:
            check_client_writes(client)
        self.topic = topic
        self.qos = qos
        self.device_id = device_id
        self.session_id = session_id or binascii.hexlify(os.urandom(8)).decode()
        self.sequence = 0
        self.event_sequence = 0
        # M08: reconnect() returns a new connected client. Without it, a failed
        # publish keeps using the same client (M07 behaviour).
        self.reconnect = reconnect
        self.connected = client is not None
        self.reconnect_count = 0
        self.clock = clock if clock is not None else time
        self.defense_mode = defense.validate_mode(defense_mode)
        if defense.mode_uses_padding(self.defense_mode):
            if padding_target_bytes is None:
                padding_target_bytes = defense.DEFAULT_PADDING_TARGET_BYTES
            self.padding_target_bytes = defense.validate_padding_target(
                padding_target_bytes)
        else:
            self.padding_target_bytes = None
        # M16: alarms wait here for the next slot, oldest first.
        self.fixed_rate = defense.mode_uses_fixed_rate(self.defense_mode)
        self.alarm_queue = []
        self.slot = 0

    def _drop_connection(self):
        """Close the broken socket so the next publish slot reconnects."""
        sock = getattr(self.client, "sock", None)
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        self.connected = False
        print("M08 connection=lost session_id={}".format(self.session_id))

    def _try_reconnect(self):
        """One reconnect attempt; called at most once per publish attempt."""
        ticks = getattr(self.clock, 'ticks_ms', None)
        if ticks is not None:
            print('M18 reconnect_start session_id={} pico_ticks_ms={}'.format(
                self.session_id, ticks()))
        try:
            self.client = self.reconnect()
            check_client_writes(self.client)
        except Exception as error:
            if ticks is not None:
                timeout = 'ETIMEDOUT' in str(error) or error.args == (errno.ETIMEDOUT,)
                print('M18 reconnect_finish session_id={} pico_ticks_ms={} outcome=failed timeout={}'.format(
                    self.session_id, ticks(), int(timeout)))
            print("M08 reconnect=failed session_id={} error={}".format(
                self.session_id, str(error).replace("\n", " ").replace("\r", " ")))
            return False
        self.connected = True
        if ticks is not None:
            print('M18 reconnect_finish session_id={} pico_ticks_ms={} outcome=ok timeout=0'.format(
                self.session_id, ticks()))
        self.reconnect_count += 1
        print("M08 reconnect=ok session_id={} reconnect_count={}".format(
            self.session_id, self.reconnect_count))
        return True

    def publish_telemetry(self, result):
        return self._publish("telemetry", result)

    def publish_alarm(self, result):
        if not result.get("changed"):
            raise ValueError("alarm publication requires a state transition")
        self.event_sequence += 1
        event_state = "active" if result["alarm"] else "cleared"
        event_id = "{}-e{:06d}".format(self.session_id, self.event_sequence)
        if self.fixed_rate:
            return self._queue_alarm(result, event_state, event_id)
        return self._publish("alarm", result, event_state, event_id)

    @property
    def queued_events(self):
        return len(self.alarm_queue)

    def _queue_alarm(self, result, event_state, event_id):
        """Keep the reading that caused the alarm until a slot can carry it."""
        if len(self.alarm_queue) >= MAX_QUEUED_ALARMS:
            # Keep the newest alarms, so the receiver ends with the right state.
            print("M16 event=dropped session_id={} event_id={} reason=queue_full".format(
                self.session_id, self.alarm_queue.pop(0)[2]))
        reading = {key: result[key] for key in (
            "valid", "proc_temp_c", "proc_pressure_pa", "alarm")}
        self.alarm_queue.append((reading, event_state, event_id, self.slot))
        print("M16 event=queued session_id={} event_id={} after_slot={} queued_events={}".format(
            self.session_id, event_id, self.slot, len(self.alarm_queue)))
        return True

    def skip_slots(self, count, tick_ms):
        """Count slots that passed while the loop was busy; never catch up."""
        print("M16 slots_missed session_id={} first_slot={} count={} "
              "pico_ticks_ms={}".format(
                  self.session_id, self.slot + 1, count, tick_ms))
        self.slot += count

    def publish_slot(self, result, fresh, tick_ms):
        """M16: send one message for this slot: the oldest alarm, else telemetry.

        result is the latest valid reading or None; fresh is False when newer
        sensor reads failed; tick_ms is when the slot started. A slot that has
        to reconnect sends no message, so the next message is on a slot again. A
        failed alarm stays queued.
        """
        self.slot += 1
        content, event_id, waited, sent = "none", "none", 0, False
        if not self.connected:
            reconnected = self.reconnect is not None and self._try_reconnect()
            outcome = "reconnected" if reconnected else "disconnected"
        elif self.alarm_queue:
            reading, event_state, event_id, queued_slot = self.alarm_queue[0]
            content, waited = "alarm", self.slot - queued_slot
            sent = self._publish("alarm", reading, event_state, event_id)
            if sent:
                self.alarm_queue.pop(0)
            outcome = "sent" if sent else "failed"
        elif result is None:
            outcome = "no_reading"
        else:
            content = "telemetry" if fresh else "last_valid_telemetry"
            sent = self._publish("telemetry", result)
            outcome = "sent" if sent else "failed"
        print("M16 slot={} session_id={} outcome={} content={} event_id={} "
              "waited_slots={} queued_events={} pico_ticks_ms={}".format(
                  self.slot, self.session_id, outcome, content, event_id, waited,
                  len(self.alarm_queue), tick_ms))
        return sent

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
        try:
            payload = defense.encode_payload(
                message, mode=self.defense_mode,
                padding_target_bytes=self.padding_target_bytes,
                dumps=json.dumps)
        except ValueError as error:
            print("M07 publish_result=failed session_id={} seq={} error={}".format(
                self.session_id, sequence,
                str(error).replace("\n", " ").replace("\r", " ")))
            return False
        event_label = event_id if event_id is not None else "none"
        print("M07 publish_attempt session_id={} seq={} kind={} event_id={} "
              "topic={} qos={} payload_bytes={} defense_mode={}".format(
                  self.session_id, sequence, kind, event_label, self.topic,
                  self.qos, len(payload), self.defense_mode))
        if not self.connected and (self.reconnect is None or not self._try_reconnect()):
            print("M07 publish_result=failed session_id={} seq={} error=disconnected".format(
                self.session_id, sequence))
            return False
        try:
            self.client.publish(self.topic.encode("utf-8"), payload,
                                retain=False, qos=self.qos)
        except Exception as error:
            print("M07 publish_result=failed session_id={} seq={} error={}".format(
                self.session_id, sequence,
                str(error).replace("\n", " ").replace("\r", " ")))
            if self.reconnect is not None:
                self._drop_connection()
            return False
        print("M07 publish_result=call_returned session_id={} seq={}".format(
            self.session_id, sequence))
        return True

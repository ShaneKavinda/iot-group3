"""Receive and display M07 telemetry over verified MQTT/TLS."""
import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import ssl
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
SETUP_TOPIC = "iot/group3/setup-test"

def decode_message(payload):
    """Decode the shared M07 schema or raise ValueError for malformed data."""
    try:
        message = json.loads(payload.decode("utf-8"))
    except (AttributeError, UnicodeError, ValueError):
        raise ValueError("payload is not valid UTF-8 JSON") from None
    if not isinstance(message, dict):
        raise ValueError("message must be a JSON object")
    if (type(message.get("schema_version")) is not int
            or message["schema_version"] != 1
            or type(message.get("seq")) is not int or message["seq"] < 0
            or message.get("kind") not in ("telemetry", "alarm")
            or not isinstance(message.get("device_id"), str)
            or not message["device_id"]
            or not isinstance(message.get("session_id"), str)
            or not message["session_id"]
            or type(message.get("alarm")) is not bool):
        raise ValueError("message does not match the M07 envelope")
    for key in ("temp_c", "pressure_pa"):
        value = message.get(key)
        if (type(value) not in (int, float)
                or not math.isfinite(float(value))):
            raise ValueError("{} must be a finite number".format(key))
    if message["kind"] == "alarm":
        if (not isinstance(message.get("event_id"), str)
                or not message["event_id"]
                or message.get("event_state") not in ("active", "cleared")
                or message["alarm"] != (message["event_state"] == "active")):
            raise ValueError("alarm message requires a matching event_id and event_state")
    elif "event_id" in message or "event_state" in message:
        raise ValueError("telemetry messages must not contain alarm event fields")
    return message


def load_config(path):
    """Load the local PC MQTT settings and require a readable CA file."""
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        config = document["mqtt"]
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError("cannot load a JSON config with an mqtt object") from None
    for key in ("host", "username", "password", "topic", "ca_file"):
        if not isinstance(config.get(key), str) or not config[key].strip():
            raise ValueError("mqtt.{} must be a non-empty string".format(key))
    if ("REPLACE_WITH" in config["host"] or "example.invalid" in config["host"]
            or "REPLACE_WITH" in config["username"]
            or "REPLACE_WITH" in config["password"]
            or type(config.get("port")) is not int
            or not 1 <= config["port"] <= 65535
            or type(config.get("qos", 0)) is not int
            or config.get("qos", 0) not in (0, 1)
            or config["topic"] == SETUP_TOPIC
            or any(character in config["topic"] for character in "+#\x00")
            or config.get("verify_server_identity") is not True):
        raise ValueError("MQTT host, port, QoS, or TLS identity setting is invalid")
    ca_file = Path(config["ca_file"])
    if not ca_file.is_absolute():
        ca_file = ROOT / ca_file
    if not ca_file.is_file():
        raise ValueError("MQTT CA file is missing: {}".format(ca_file))
    config = config.copy()
    config["ca_file"] = str(ca_file.resolve())
    return config


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "pc/config.local.json")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
    except ValueError as error:
        print("M07 subscriber_config=failed error={}".format(error), file=sys.stderr)
        return 2

    import paho.mqtt.client as mqtt

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.hostname_checks_common_name = False
    context.load_verify_locations(cafile=config["ca_file"])
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id="m07-subscriber-{}".format(uuid.uuid4().hex[:12]),
        protocol=mqtt.MQTTv311,
    )
    client.tls_set_context(context)
    client.tls_insecure_set(False)
    client.username_pw_set(config["username"], config["password"])

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            print("M07 subscriber_connection=failed reason={}".format(reason_code))
            return
        result, _ = client.subscribe(config["topic"], qos=config.get("qos", 0))
        if result != mqtt.MQTT_ERR_SUCCESS:
            print("M07 subscriber_subscribe=failed rc={}".format(result))
        else:
            print("M07 subscriber_subscribe=sent topic={} qos={}".format(
                config["topic"], config.get("qos", 0)))

    def on_subscribe(client, userdata, mid, reason_code_list, properties):
        if not reason_code_list or any(reason.is_failure for reason in reason_code_list):
            print("M07 subscriber_subscribe=failed reason={}".format(reason_code_list))
            return
        print("M07 subscriber_ready topic={} qos={}".format(
            config["topic"], config.get("qos", 0)))

    def on_message(client, userdata, mqtt_message):
        received_at = datetime.now(timezone.utc).isoformat()
        try:
            message = decode_message(mqtt_message.payload)
        except ValueError as error:
            print("M07 received_at_utc={} message=invalid topic={} error={}".format(
                received_at, mqtt_message.topic, error))
            return
        print("M07 received_at_utc={} topic={} device_id={} session_id={} seq={} "
              "kind={} event_id={} alarm={} temp_c={} pressure_pa={} retained={}".format(
                  received_at, mqtt_message.topic, message["device_id"],
                  message["session_id"], message["seq"], message["kind"],
                  message.get("event_id", "none"), message["alarm"],
                  message["temp_c"], message["pressure_pa"],
                  bool(mqtt_message.retain)))

    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_message = on_message
    try:
        client.connect(config["host"], config["port"], keepalive=30)
        print("M07 subscriber_tls=verified host={} port={}".format(
            config["host"], config["port"]))
        client.loop_forever()
    except KeyboardInterrupt:
        print("M07 subscriber=stopped")
    except (OSError, ssl.SSLError) as error:
        print("M07 subscriber_connection=failed error={}".format(error), file=sys.stderr)
        return 1
    finally:
        try:
            client.disconnect()
        except (OSError, ValueError):
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

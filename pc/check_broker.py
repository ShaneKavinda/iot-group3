"""Bounded M03 authenticated MQTT/TLS exchange; not a telemetry subscriber.

Paho API reference: https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html
Uses the installed 2.2.0 VERSION2 callbacks and manual network loop.
"""

import argparse
from datetime import datetime, timezone
import ipaddress
import json
import math
import multiprocessing
from pathlib import Path
import platform
import ssl
import sys
import time
import uuid

import paho.mqtt
import paho.mqtt.client as mqtt

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TOPIC = "iot/group3/setup-test"


class CheckFailure(Exception):
    def __init__(self, category, message):
        super().__init__(message)
        self.category = category


def load_config(path, topic=DEFAULT_TOPIC, qos=None):
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        config = document["mqtt"].copy()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise CheckFailure("configuration", "Cannot read a JSON config with an mqtt object.") from None
    for key in ("host", "username", "password", "ca_file"):
        value = config.get(key)
        if (not isinstance(value, str) or not value.strip()
                or "REPLACE_WITH" in value or "example.invalid" in value):
            raise CheckFailure("configuration", f"Set a non-placeholder mqtt.{key}.")
    host = config["host"]
    try:
        ipaddress.ip_address(host)
    except ValueError:
        try:
            labels = host.rstrip(".").encode("idna").decode("ascii").split(".")
            if (len(host) > 253 or any(not label or len(label) > 63
                    or label.startswith("-") or label.endswith("-")
                    or not all(c.isalnum() or c == "-" for c in label)
                    for label in labels)):
                raise ValueError
        except (UnicodeError, ValueError):
            raise CheckFailure("configuration", "MQTT host must be a hostname or IP address.") from None
    if ":" in config["username"]:
        raise CheckFailure("configuration", "MQTT username must not contain a colon.")
    port = config.get("port")
    if type(port) is not int or not 1 <= port <= 65535:
        raise CheckFailure("configuration", "MQTT port must be an integer from 1 to 65535.")
    if config.get("verify_server_identity") is not True:
        raise CheckFailure("configuration", "Server identity verification must be enabled.")
    configured_qos = config.get("qos", 0)
    if type(configured_qos) is not int or configured_qos not in (0, 1, 2):
        raise CheckFailure("configuration", "Configured QoS must be 0, 1 or 2.")
    config["qos"] = configured_qos if qos is None else qos
    if type(config["qos"]) is not int or config["qos"] not in (0, 1, 2):
        raise CheckFailure("configuration", "QoS must be 0, 1 or 2.")
    if (not isinstance(topic, str) or not topic or any(c in topic for c in "+#\x00")
            or topic == config.get("topic")):
        raise CheckFailure("configuration", "Use a concrete setup topic separate from telemetry.")
    try:
        if len(topic.encode("utf-8")) > 65535:
            raise ValueError
    except (UnicodeError, ValueError):
        raise CheckFailure("configuration", "Setup topic is not valid MQTT UTF-8.") from None
    config["topic"] = topic
    ca = Path(config["ca_file"])
    # Keep the configured path spelling stable on macOS, where /var is a
    # symlink to /private/var; the SSL layer opens and validates the CA itself.
    config["ca_file"] = str((ROOT / ca).absolute())
    try:
        with Path(config["ca_file"]).open("rb") as cert:
            cert.read(1)
    except OSError:
        raise CheckFailure("configuration", "CA file is missing or unreadable.") from None
    return config


class Exchange:
    def __init__(self, config, timeout, client_factory=mqtt.Client):
        self.config = config
        self.deadline = time.monotonic() + timeout
        self.client_factory = client_factory
        self.clients = []
        self.connected = set()
        self.subscribed = False
        self.received = False
        self.failure = None
        self.subscription_mid = None
        self.payload = ("m03-" + uuid.uuid4().hex).encode("ascii")
        self.closing = False

    def make_client(self, role, context):
        client = self.client_factory(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"m03-{role}-{uuid.uuid4().hex[:12]}",
            protocol=mqtt.MQTTv311, reconnect_on_failure=False,
        )
        self.clients.append(client)

        def on_connect(client, userdata, flags, reason, properties):
            if reason.is_failure:
                category = "authentication" if reason.value in (134, 135) else "connection"
                self.failure = CheckFailure(category, "Broker refused the MQTT connection.")
            else:
                self.connected.add(role)

        def on_disconnect(client, userdata, flags, reason, properties):
            if not self.closing and self.failure is None:
                self.failure = CheckFailure("exchange", "Broker disconnected during the check.")

        def on_subscribe(client, userdata, mid, reasons, properties):
            if mid != self.subscription_mid or not reasons or any(r.is_failure for r in reasons):
                self.failure = CheckFailure("exchange", "Subscription acknowledgement rejected.")
            else:
                self.subscribed = True

        def on_message(client, userdata, message):
            if (message.topic == self.config["topic"] and message.payload == self.payload
                    and not message.retain):
                self.received = True

        client.on_connect = on_connect
        client.on_disconnect = on_disconnect
        client.on_subscribe = on_subscribe
        client.on_message = on_message
        client.tls_set_context(context)
        client.username_pw_set(self.config["username"], self.config["password"])
        client.connect_timeout = max(0.01, self.deadline - time.monotonic())
        rc = client.connect(self.config["host"], self.config["port"], keepalive=30)
        if rc != mqtt.MQTT_ERR_SUCCESS:
            raise CheckFailure("connection", "Could not send MQTT connection request.")
        return client

    def wait(self, predicate, stage):
        while True:
            if self.failure:
                raise self.failure
            if predicate():
                return
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                raise CheckFailure("timeout", f"Timed out waiting for {stage}.")
            for client in self.clients:
                rc = client.loop(timeout=min(0.05, remaining))
                if self.failure:
                    raise self.failure
                if rc != mqtt.MQTT_ERR_SUCCESS:
                    raise CheckFailure("exchange", f"Network processing failed during {stage}.")

    def run(self):
        try:
            # Explicit CA trust only; no OS roots and no verification bypass.
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.minimum_version = ssl.TLSVersion.TLSv1_3
            context.hostname_checks_common_name = False
            context.load_verify_locations(cafile=self.config["ca_file"])
            subscriber = self.make_client("subscriber", context)
            publisher = self.make_client("publisher", context)
            self.wait(lambda: len(self.connected) == 2, "MQTT connection acknowledgements")
            rc, self.subscription_mid = subscriber.subscribe(
                self.config["topic"], qos=self.config["qos"]
            )
            if rc != mqtt.MQTT_ERR_SUCCESS:
                raise CheckFailure("exchange", "Could not send subscription request.")
            self.wait(lambda: self.subscribed, "subscription acknowledgement")
            publication = publisher.publish(
                self.config["topic"], self.payload, qos=self.config["qos"], retain=False
            )
            if publication.rc != mqtt.MQTT_ERR_SUCCESS:
                raise CheckFailure("exchange", "Could not queue test publication.")
            self.wait(lambda: publication.is_published() and self.received, "test message delivery")
            return {"ok": True, "category": "success", "message": "Authenticated MQTT exchange passed.",
                    "tls_peer_verified": True, "message_received": True}
        finally:
            self.closing = True
            # No background loop or automatic reconnection is started.
            for client in self.clients:
                try:
                    client.disconnect()
                except (OSError, ValueError):
                    pass


def worker(config, timeout, connection):
    try:
        result = Exchange(config, timeout).run()
    except CheckFailure as error:
        result = {"ok": False, "category": error.category, "message": str(error)}
    except KeyboardInterrupt:
        result = {"ok": False, "category": "interrupted", "message": "Broker check interrupted."}
    except ssl.SSLError:
        result = {"ok": False, "category": "tls", "message": "TLS certificate or handshake failed."}
    except (OSError, TimeoutError):
        result = {"ok": False, "category": "connection", "message": "Broker connection failed."}
    except Exception:
        # Do not expose exceptions containing config values or credentials.
        result = {"ok": False, "category": "internal", "message": "Unexpected client failure."}
    try:
        connection.send(result)
    finally:
        connection.close()


def bounded_exchange(config, timeout):
    # A separate process bounds DNS and TLS calls as well as network-loop waits.
    context = multiprocessing.get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(target=worker, args=(config, timeout, sender))
    try:
        process.start()
        sender.close()
        if receiver.poll(timeout):
            try:
                return receiver.recv()
            except EOFError:
                return {"ok": False, "category": "internal", "message": "Client worker exited unexpectedly."}
        return {"ok": False, "category": "timeout", "message": "Broker check exceeded its timeout."}
    finally:
        sender.close()
        receiver.close()
        if process.pid is not None:
            # Give a worker that sent its result time to finish normal cleanup.
            process.join(timeout=0.2)
            if process.is_alive():
                process.terminate()
            process.join(timeout=1)
            if process.is_alive():
                process.kill()
                process.join()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "pc/config.local.json")
    parser.add_argument("--topic", default=DEFAULT_TOPIC)
    parser.add_argument("--qos", type=int, choices=(0, 1, 2))
    parser.add_argument("--timeout", type=float, default=15, help="Total network check timeout in seconds (default: 15).")
    parser.add_argument("--evidence", type=Path, help="Optional JSON evidence file under repository data/.")
    args = parser.parse_args(argv)
    started = datetime.now(timezone.utc).isoformat()
    summary = {"started_utc": started, "python": platform.python_version(),
               "paho_mqtt": paho.mqtt.__version__, "tls_peer_verified": False,
               "message_received": False}
    evidence = None
    try:
        if not math.isfinite(args.timeout) or args.timeout <= 0:
            raise CheckFailure("configuration", "Timeout must be finite and greater than zero seconds.")
        if args.evidence:
            evidence = args.evidence.resolve()
            if not evidence.is_relative_to((ROOT / "data").resolve()):
                evidence = None
                raise CheckFailure("configuration", "Evidence must be saved under repository data/.")
        config = load_config(args.config, args.topic, args.qos)
        summary.update(host=config["host"], port=config["port"], topic=config["topic"],
                       qos=config["qos"], timeout_seconds=args.timeout,
                       invocation={"script": "pc/check_broker.py", "topic": config["topic"],
                                   "qos": config["qos"], "timeout_seconds": args.timeout,
                                   "command": [sys.executable, "-B", "pc/check_broker.py",
                                               "--config", "<private-config-path>",
                                               "--topic", config["topic"], "--qos", str(config["qos"]),
                                               "--timeout", str(args.timeout)]})
        summary.update(bounded_exchange(config, args.timeout))
    except CheckFailure as error:
        summary.update(ok=False, category=error.category, message=str(error))
    except KeyboardInterrupt:
        summary.update(ok=False, category="interrupted", message="Broker check interrupted.")
    except (OSError, RuntimeError):
        summary.update(ok=False, category="internal", message="Could not run the client worker.")
    summary["finished_utc"] = datetime.now(timezone.utc).isoformat()
    if evidence:
        try:
            evidence.parent.mkdir(parents=True, exist_ok=True)
            evidence.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        except OSError:
            summary.update(ok=False, category="evidence", message="Could not save evidence file.")
    print(json.dumps(summary, indent=2))
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

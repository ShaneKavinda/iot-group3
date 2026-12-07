"""Host tests with simulated MQTT callbacks; live results are recorded separately."""

import contextlib
import io
import json
from pathlib import Path
import ssl
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from pc import check_broker as broker


class FakeClient:
    def __init__(self, peers, events, **kwargs):
        self.peers = peers
        self.events = events
        self.role = "subscriber" if "subscriber" in kwargs["client_id"] else "publisher"
        self.client_id = kwargs["client_id"]
        self.pending = []
        self.closed = False
        self.refusal = 0
        self.reject_subscription = False
        self.drop_message = False
        self.stale_only = False
        self.disconnect_early = False
        self.connection_error = None
        self.interrupt = False
        peers.append(self)

    def tls_set_context(self, context):
        self.context = context

    def username_pw_set(self, username, password):
        self.credentials = (username, password)

    def connect(self, host, port, keepalive):
        if self.connection_error:
            raise self.connection_error
        reason = SimpleNamespace(is_failure=self.refusal != 0, value=self.refusal)
        self.pending.append(lambda: self.on_connect(self, None, None, reason, None))
        return broker.mqtt.MQTT_ERR_SUCCESS

    def loop(self, timeout):
        if self.interrupt:
            raise KeyboardInterrupt
        if self.disconnect_early:
            self.on_disconnect(self, None, None, SimpleNamespace(is_failure=True), None)
        elif self.pending:
            self.pending.pop(0)()
            if self.refusal:
                # Paho reports a refusal and then invokes disconnect handling.
                self.on_disconnect(self, None, None, SimpleNamespace(is_failure=True), None)
                return broker.mqtt.MQTT_ERR_CONN_REFUSED
        return broker.mqtt.MQTT_ERR_SUCCESS

    def subscribe(self, topic, qos):
        reason = SimpleNamespace(is_failure=self.reject_subscription)
        def acknowledge():
            self.events.append("suback")
            self.on_subscribe(self, None, 7, [reason], None)
        self.pending.append(acknowledge)
        return broker.mqtt.MQTT_ERR_SUCCESS, 7

    def publish(self, topic, payload, qos, retain):
        self.events.append("publish")
        assert not retain
        subscriber = self.peers[0]
        if not self.drop_message:
            # Unrelated and retained messages must not satisfy the exchange.
            for value, retained in ((b"old", False), (payload, True), (payload, False)):
                if self.stale_only and value == payload and not retained:
                    continue
                message = SimpleNamespace(topic=topic, payload=value, retain=retained)
                subscriber.pending.append(lambda msg=message: subscriber.on_message(subscriber, None, msg))
        return SimpleNamespace(rc=broker.mqtt.MQTT_ERR_SUCCESS, is_published=lambda: True)

    def disconnect(self):
        self.closed = True
        self.on_disconnect(self, None, None, SimpleNamespace(is_failure=False), None)
        return broker.mqtt.MQTT_ERR_SUCCESS


class ConfigTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "ca.crt").write_text("test public CA placeholder")
        self.config = dict(host="localhost", port=8883, username="test", password="secret",
                           ca_file="ca.crt", verify_server_identity=True, qos=0,
                           topic="iot/group3/sensor")

    def load(self, **changes):
        config = {**self.config, **changes}
        path = self.root / "config.json"
        path.write_text(json.dumps({"mqtt": config}))
        with patch.object(broker, "ROOT", self.root):
            return broker.load_config(path)

    def test_paths_and_dedicated_topic(self):
        config = self.load()
        self.assertEqual(config["ca_file"], str(self.root / "ca.crt"))
        self.assertEqual(config["topic"], "iot/group3/setup-test")

    def test_invalid_configuration(self):
        for changes in ({"host": "broker.example.invalid"}, {"username": "REPLACE_WITH_USER"},
                        {"password": ""}, {"port": True}, {"port": 70000},
                        {"qos": True}, {"qos": 3}, {"verify_server_identity": False},
                        {"host": "https://localhost"}, {"host": "bad host"},
                        {"host": "localhost\n"}, {"host": "-invalid.test"},
                        {"ca_file": "missing.crt"}, {"username": "bad:user"}):
            with self.subTest(changes=changes), self.assertRaises(broker.CheckFailure):
                self.load(**changes)

    def test_invalid_json_does_not_expose_contents(self):
        path = self.root / "bad.json"
        path.write_text('{"password":"do-not-log"')
        with self.assertRaises(broker.CheckFailure) as caught:
            broker.load_config(path)
        self.assertNotIn("do-not-log", str(caught.exception))


class ExchangeTests(unittest.TestCase):
    def setUp(self):
        self.peers = []
        self.events = []
        self.configure = lambda client: None
        self.config = dict(host="localhost", port=8883, username="test", password="secret",
                           ca_file="unused.crt", topic="test/setup", qos=0)

    def run_exchange(self, timeout=1):
        def factory(**kwargs):
            client = FakeClient(self.peers, self.events, **kwargs)
            self.configure(client)
            return client
        with patch.object(broker.ssl, "SSLContext") as context:
            result = broker.Exchange(self.config, timeout, factory).run()
            self.assertEqual(context.call_args.args, (ssl.PROTOCOL_TLS_CLIENT,))
            self.assertEqual(context.return_value.minimum_version, ssl.TLSVersion.TLSv1_3)
            self.assertFalse(context.return_value.hostname_checks_common_name)
            return result

    def assert_closed(self):
        self.assertTrue(self.peers)
        self.assertTrue(all(client.closed for client in self.peers))

    def test_exchange_waits_for_suback_and_cleans_up(self):
        result = self.run_exchange()
        self.assertTrue(result["ok"])
        self.assertLess(self.events.index("suback"), self.events.index("publish"))
        self.assertNotEqual(self.peers[0].client_id, self.peers[1].client_id)
        self.assert_closed()

    def test_authentication_refusal(self):
        self.configure = lambda c: setattr(c, "refusal", 135)
        with self.assertRaises(broker.CheckFailure) as caught:
            self.run_exchange()
        self.assertEqual(caught.exception.category, "authentication")
        self.assertNotIn("publish", self.events)
        self.assert_closed()

    def test_rejected_subscription_never_publishes(self):
        self.configure = lambda c: setattr(c, "reject_subscription", True)
        with self.assertRaisesRegex(broker.CheckFailure, "Subscription"):
            self.run_exchange()
        self.assertNotIn("publish", self.events)
        self.assert_closed()

    def test_missing_delivery_times_out(self):
        self.configure = lambda c: setattr(c, "drop_message", True)
        with self.assertRaises(broker.CheckFailure) as caught:
            self.run_exchange(timeout=0.02)
        self.assertEqual(caught.exception.category, "timeout")
        self.assert_closed()

    def test_unrelated_and_retained_messages_cannot_pass(self):
        self.configure = lambda c: setattr(c, "stale_only", True)
        with self.assertRaises(broker.CheckFailure) as caught:
            self.run_exchange(timeout=0.02)
        self.assertEqual(caught.exception.category, "timeout")
        self.assert_closed()

    def test_connection_refusal_and_tls_error_cleanup(self):
        for error in (ConnectionRefusedError(), ssl.SSLError("test")):
            self.peers.clear()
            self.configure = lambda c: setattr(c, "connection_error", error)
            with self.assertRaises(type(error)):
                self.run_exchange()
            self.assert_closed()

    def test_unexpected_disconnect(self):
        self.configure = lambda c: setattr(c, "disconnect_early", True)
        with self.assertRaisesRegex(broker.CheckFailure, "disconnected"):
            self.run_exchange()
        self.assert_closed()

    def test_publisher_connection_failure_closes_both_clients(self):
        def configure(client):
            if client.role == "publisher":
                client.connection_error = ConnectionRefusedError()
        self.configure = configure
        with self.assertRaises(ConnectionRefusedError):
            self.run_exchange()
        self.assertEqual(len(self.peers), 2)
        self.assert_closed()

    def test_absent_connack_times_out_without_publishing(self):
        with patch.object(FakeClient, "loop", return_value=broker.mqtt.MQTT_ERR_SUCCESS):
            with self.assertRaisesRegex(broker.CheckFailure, "connection acknowledgements"):
                self.run_exchange(timeout=0.02)
        self.assertNotIn("publish", self.events)
        self.assert_closed()

    def test_ctrl_c_cleans_up(self):
        self.configure = lambda c: setattr(c, "interrupt", True)
        with self.assertRaises(KeyboardInterrupt):
            self.run_exchange()
        self.assert_closed()


class CliTests(unittest.TestCase):
    def test_timeout_validation(self):
        for value in ("nan", "inf", "0", "-1"):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                rc = broker.main(["--timeout", value])
            self.assertEqual(rc, 1)
            self.assertEqual(json.loads(output.getvalue())["category"], "configuration")

    def test_cli_summary_omits_secrets(self):
        config = dict(host="localhost", port=8883, topic="setup", qos=0, password="do-not-log")
        result = dict(ok=True, category="success", tls_peer_verified=True, message_received=True)
        with patch.object(broker, "load_config", return_value=config), \
                patch.object(broker, "bounded_exchange", return_value=result), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(broker.main([]), 0)
        self.assertNotIn("do-not-log", output.getvalue())
        self.assertTrue(json.loads(output.getvalue())["message_received"])

    def test_evidence_outside_data_is_rejected(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(broker.main(["--evidence", str(broker.ROOT / "leak.json")]), 1)
        self.assertEqual(json.loads(output.getvalue())["category"], "configuration")

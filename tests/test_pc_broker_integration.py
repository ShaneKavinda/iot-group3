"""Opt-in real TLS/MQTT tests with a temporary loopback Mosquitto broker.

Set MQTT_INTEGRATION_TESTS=1 to run; requires OpenSSL and Mosquitto tools.
Does not use or change the lab broker's config, passwords or certificates.
"""

import json
import importlib
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.environ.get("MQTT_INTEGRATION_TESTS") == "1", "opt-in live broker tests")
class BrokerIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.openssl = shutil.which("openssl")
        install = Path(r"C:\Program Files\Mosquitto")
        cls.tools = {name: shutil.which(name) or str(install / (name + ".exe"))
                     for name in ("mosquitto", "mosquitto_passwd", "mosquitto_pub")}
        if not cls.openssl or not all(Path(p).is_file() for p in cls.tools.values()):
            raise unittest.SkipTest("OpenSSL and Mosquitto tools required")
        temp = tempfile.TemporaryDirectory(prefix="m03-client-tests-")
        cls.addClassCleanup(temp.cleanup)
        cls.directory = Path(temp.name)
        cls.start_fixture()

    @classmethod
    def start_fixture(cls):
        def openssl(*args):
            subprocess.run([cls.openssl, *args], cwd=cls.directory, check=True,
                           capture_output=True, timeout=15)
        openssl("req", "-x509", "-newkey", "rsa:2048", "-noenc", "-days", "1",
                "-keyout", "ca.key", "-out", "ca.crt", "-subj", "/CN=M03-test-CA",
                "-addext", "basicConstraints=critical,CA:TRUE",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign")
        openssl("req", "-new", "-newkey", "rsa:2048", "-noenc", "-keyout", "server.key",
                "-out", "server.csr", "-subj", "/CN=localhost")
        (cls.directory / "san.txt").write_text(
            "subjectAltName=DNS:localhost\nextendedKeyUsage=serverAuth\n"
            "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
        )
        openssl("x509", "-req", "-in", "server.csr", "-CA", "ca.crt", "-CAkey", "ca.key",
                "-CAcreateserial", "-days", "1", "-out", "server.crt", "-extfile", "san.txt")
        openssl("req", "-x509", "-newkey", "rsa:2048", "-noenc", "-days", "1",
                "-keyout", "wrong.key", "-out", "wrong.crt", "-subj", "/CN=Unrelated-CA",
                "-addext", "basicConstraints=critical,CA:TRUE")
        subprocess.run([cls.tools["mosquitto_passwd"], "-b", "-c", "passwd",
                        "fixture-user", "fixture-only-password"], cwd=cls.directory,
                       capture_output=True, check=True, timeout=10)
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            cls.port = reservation.getsockname()[1]
        config = (f"listener {cls.port} 127.0.0.1\nallow_anonymous false\n"
                  "password_file passwd\ncertfile server.crt\nkeyfile server.key\n"
                  "tls_version tlsv1.2\npersistence false\nlog_dest stdout\n")
        (cls.directory / "mosquitto.conf").write_text(config)
        cls.log = (cls.directory / "broker.log").open("w")
        cls.addClassCleanup(cls.log.close)
        cls.process = subprocess.Popen(
            [cls.tools["mosquitto"], "-c", "mosquitto.conf"], cwd=cls.directory,
            stdout=cls.log, stderr=cls.log,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        def stop():
            if cls.process.poll() is None:
                cls.process.terminate()
            cls.process.wait(timeout=5)
        cls.addClassCleanup(stop)
        deadline = time.monotonic() + 5
        while True:
            try:
                with socket.create_connection(("127.0.0.1", cls.port), timeout=0.2):
                    break
            except OSError:
                if cls.process.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("Temporary TLS broker failed to start")
                time.sleep(0.05)

    def run_client(self, changes=None, timeout=5):
        config = dict(host="localhost", port=self.port, username="fixture-user",
                      password="fixture-only-password", ca_file=str(self.directory / "ca.crt"),
                      verify_server_identity=True, qos=0, topic="iot/group3/sensor")
        config.update(changes or {})
        path = self.directory / "client.json"
        path.write_text(json.dumps({"mqtt": config}))
        result = subprocess.run(
            [sys.executable, str(ROOT / "pc/check_broker.py"), "--config", str(path),
             "--timeout", str(timeout)], capture_output=True, text=True, timeout=timeout + 4,
        )
        self.assertNotIn("fixture-only-password", result.stdout + result.stderr)
        summary = json.loads(result.stdout)
        self.assertEqual(result.returncode == 0, summary["ok"])
        return summary

    def test_exchange_and_negative_connections(self):
        self.assertTrue(self.run_client()["message_received"])
        for changes, expected in (
            ({"password": "wrong-fixture-password"}, "authentication"),
            ({"ca_file": str(self.directory / "wrong.crt")}, "tls"),
            ({"host": "127.0.0.1"}, "tls"),  # Cert has only DNS:localhost.
        ):
            with self.subTest(expected=expected):
                result = self.run_client(changes)
                self.assertFalse(result["ok"])
                self.assertEqual(result["category"], expected)
        # Explicit empty CLI config prevents saved credentials affecting this test.
        empty = self.directory / "empty-client.conf"
        empty.write_text("")
        anonymous = subprocess.run(
            [self.tools["mosquitto_pub"], "-o", str(empty), "-h", "localhost",
             "-p", str(self.port), "--cafile", str(self.directory / "ca.crt"),
             "-t", "iot/group3/setup-test", "-m", "must-not-arrive"],
            capture_output=True, text=True, timeout=5,
        )
        self.assertNotEqual(anonymous.returncode, 0)
        self.assertIn("author", anonymous.stderr.lower())
        self.assertTrue(self.run_client()["ok"])

    def test_qos_one_and_two(self):
        for qos in (1, 2):
            with self.subTest(qos=qos):
                self.assertTrue(self.run_client({"qos": qos})["ok"])

    def test_m15_publisher_delivery_and_subscriber_parsing_over_tls(self):
        """Use actual firmware encoding and subscriber validation through Mosquitto."""
        import ssl
        import threading
        import paho.mqtt.client as mqtt

        def load(name, path):
            spec = importlib.util.spec_from_file_location(name, ROOT / path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module

        defense = load('defense', 'pico/defense.py')
        with patch.dict(sys.modules, {'defense': defense}):
            telemetry = load('m15_telemetry', 'pico/telemetry.py')
        subscriber = load('m15_subscriber', 'pc/subscribe_telemetry.py')
        ready, arrived = threading.Event(), threading.Event()
        received = []
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        context = ssl.create_default_context(cafile=str(self.directory / 'ca.crt'))
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        client.tls_set_context(context)
        client.username_pw_set('fixture-user', 'fixture-only-password')
        topic = 'iot/group3/m15'

        def connected(client, userdata, flags, reason, properties):
            if not reason.is_failure:
                client.subscribe(topic, qos=1)

        def subscribed(client, userdata, mid, reasons, properties):
            if reasons and not any(reason.is_failure for reason in reasons):
                ready.set()

        def on_message(client, userdata, message):
            received.append((message.topic, message.payload, message.retain))
            arrived.set()

        def publish(topic_bytes, payload, qos, retain):
            info = client.publish(topic_bytes.decode('utf-8'), payload, qos=qos, retain=retain)
            info.wait_for_publish(timeout=5)
            self.assertTrue(info.is_published())

        client.on_connect, client.on_subscribe = connected, subscribed
        client.on_message = on_message
        client.connect('localhost', self.port)
        try:
            client.loop_start()
            self.assertTrue(ready.wait(5), 'TLS subscriber did not become ready')
            for mode in ('B0', 'D1'):
                for qos in (0, 1):
                    with self.subTest(mode=mode, qos=qos):
                        publisher = telemetry.TelemetryPublisher(
                            type('Bridge', (), {'publish': staticmethod(publish)})(),
                            topic, qos, 'pico-host-test', 'session', defense_mode=mode)
                        for kind, alarm in (('telemetry', False), ('alarm', True), ('alarm', False)):
                            arrived.clear()
                            result = dict(valid=True, proc_temp_c=23.5, proc_pressure_pa=100000,
                                          alarm=alarm, changed=kind == 'alarm')
                            self.assertTrue(getattr(publisher, 'publish_' + kind)(result))
                            self.assertTrue(arrived.wait(5), 'MQTT receipt timed out')
                            received_topic, payload, retained = received[-1]
                            decoded = subscriber.decode_message(payload)
                            self.assertEqual(received_topic, topic)
                            self.assertFalse(retained)
                            self.assertEqual(decoded['kind'], kind)
                            self.assertEqual(decoded['alarm'], alarm)
                            self.assertEqual('pad' in decoded, mode == 'D1')
                            if mode == 'D1':
                                self.assertEqual(len(payload), 320)
            self.assertEqual(len(received), 12)
        finally:
            client.disconnect()
            client.loop_stop()

    def test_unresponsive_tls_peer_is_bounded(self):
        # A listening socket that never completes TLS exercises the hard deadline.
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(2)
            start = time.monotonic()
            summary = self.run_client({"port": listener.getsockname()[1]}, timeout=1)
            self.assertFalse(summary["ok"])
            self.assertIn(summary["category"], ("timeout", "connection", "tls"))
            self.assertLess(time.monotonic() - start, 3.5)
        self.assertTrue(self.run_client()["ok"])

    def test_gui_managed_broker_and_client_logs(self):
        # Exercise the actual GUI backend with an isolated broker, without a Pico.
        with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
            control = importlib.import_module('experiment_control')
        with socket.socket() as reservation:
            reservation.bind(('127.0.0.1', 0))
            port = reservation.getsockname()[1]
        config = self.directory / 'gui-broker.conf'
        config.write_text(
            f'listener {port} 127.0.0.1\nallow_anonymous false\n'
            f'password_file {(self.directory / "passwd").as_posix()}\n'
            f'certfile {(self.directory / "server.crt").as_posix()}\n'
            f'keyfile {(self.directory / "server.key").as_posix()}\n'
            'tls_version tlsv1.3\npersistence false\nlog_dest file unused.log\n')
        client = self.directory / 'gui-client.json'
        client.write_text(json.dumps({'mqtt': {
            'host': 'localhost', 'port': port, 'username': 'fixture-user',
            'password': 'fixture-only-password', 'ca_file': str(self.directory / 'ca.crt'),
            'verify_server_identity': True, 'qos': 0, 'topic': 'iot/group3/sensor'}}))
        (ROOT / 'data').mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(prefix='gui-broker-test-', dir=ROOT / 'data')
        self.addCleanup(temp.cleanup)
        controller = control.ExperimentController(control.ExperimentSettings(
            broker_executable=self.tools['mosquitto'], broker_config=config,
            client_config=client, deploy_sources=False))
        controller.output = Path(temp.name)

        def cleanup():
            if controller.broker is not None:
                if controller.broker.poll() is None:
                    controller.broker.terminate()
                controller.broker.wait(timeout=5)
            if controller.broker_log is not None:
                controller.broker_log.close()

        self.addCleanup(cleanup)
        controller.prepare()
        evidence = json.loads((controller.output / 'broker-check.json').read_text())
        self.assertTrue(evidence['ok'])
        self.assertTrue(evidence['tls_peer_verified'])
        self.assertTrue(evidence['message_received'])
        self.assertGreater((controller.output / 'broker.log').stat().st_size, 0)
        self.assertIn('fixture-only-password', client.read_text())
        self.assertNotIn('fixture-only-password', (controller.output / 'broker-check.log').read_text())
        self.assertFalse((controller.output / 'device.log').exists())

    @unittest.skipUnless(os.environ.get('IOT_CAPTURE_TESTS') == '1', 'opt-in live packet capture')
    def test_m11_live_tls_capture_excludes_pc_local_client(self):
        import ssl
        import threading
        import paho.mqtt.client as mqtt
        with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
            capture_module = importlib.import_module('capture_session')
            metadata = importlib.import_module('extract_metadata')
        interface = os.environ.get('IOT_CAPTURE_INTERFACE',
                                   r'\Device\NPF_Loopback' if os.name == 'nt' else 'lo')
        (ROOT / 'data').mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(prefix='m11-live-test-', dir=ROOT / 'data')
        self.addCleanup(temp.cleanup)
        output = Path(temp.name)
        config = capture_module.CaptureConfig(interface, '127.0.0.2', '127.0.0.1', self.port)
        capture = capture_module.CaptureSession(output, config, 45)
        self.addCleanup(capture.stop)
        clients = []
        try:
            capture.start()
            for source in ('127.0.0.2', '127.0.0.1'):
                connected = threading.Event()
                client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
                context = ssl.create_default_context(cafile=str(self.directory / 'ca.crt'))
                context.minimum_version = ssl.TLSVersion.TLSv1_3
                client.tls_set_context(context)
                client.username_pw_set('fixture-user', 'fixture-only-password')
                client.on_connect = lambda *args, event=connected: event.set()
                clients.append(client)
                client.connect('localhost', self.port, bind_address=source)
                client.loop_start()
                self.assertTrue(connected.wait(5))
                self.assertTrue(client.is_connected())
                message = client.publish('iot/group3/capture-test', b'not-a-feature-marker', qos=1)
                message.wait_for_publish(timeout=5)
                self.assertTrue(message.is_published())
            time.sleep(0.3)
            capture.lifecycle['recording_complete'] = True
        finally:
            for client in clients:
                client.disconnect()
                client.loop_stop()
            capture.stop()
        report = capture.export()
        self.assertTrue(report['ok'], report['errors'])
        self.assertEqual(report['excluded_frames'], 0)
        self.assertEqual(report['flow_count'], 1)
        self.assertEqual(report['packets_dropped'], 0)
        self.assertEqual(report['tls']['decoded_mqtt_packets'], 0)
        rows = metadata.read_metadata(output / 'metadata_only/packets.csv')
        self.assertTrue(rows)
        text = (output / 'metadata_only/packets.csv').read_text()
        for forbidden in ('127.0.0.', 'fixture-user', 'fixture-only-password', 'not-a-feature-marker', 'event_id'):
            self.assertNotIn(forbidden, text)

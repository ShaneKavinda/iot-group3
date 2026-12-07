"""Host regression tests for M04 provisioning and clock failures; no hardware."""

import contextlib
import errno
import importlib.util
import io
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


class MQTTTLSStartupTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.ca = Path(directory.name) / "ca.der"
        self.ca.write_bytes(b"mock CA; not a real certificate")
        self.config = types.SimpleNamespace(
            TLS_VERIFY_REQUIRED=True, TLS_SERVER_HOSTNAME="broker.test",
            MQTT_HOST="broker.test", MQTT_PORT=8883, TLS_CA_FILE=str(self.ca),
            MQTT_CLIENT_ID="test-pico", MQTT_USERNAME="test", MQTT_PASSWORD="test",
            TIME_SOURCE="ntp",
        )
        self.ssl = types.SimpleNamespace(
            SSLContext=Mock(), PROTOCOL_TLS_CLIENT=object(), CERT_REQUIRED=object(),
        )
        self.mqtt = types.ModuleType("umqtt.simple")
        self.mqtt.MQTTClient = Mock()
        self.mqtt.MQTTException = type("MQTTException", (Exception,), {})
        self.ntptime = types.SimpleNamespace(settime=Mock())
        self.clock = types.SimpleNamespace(gmtime=Mock(return_value=(2026, 12, 5, 12, 0, 0)))
        modules = {
            "config": self.config, "ssl": self.ssl, "ntptime": self.ntptime,
            "time": self.clock,
            "umqtt": types.SimpleNamespace(simple=self.mqtt), "umqtt.simple": self.mqtt,
            "wifi": types.SimpleNamespace(connect_to_lab_wifi=Mock()),
        }
        module_patch = patch.dict(sys.modules, modules)
        module_patch.start()
        self.addCleanup(module_patch.stop)
        spec = importlib.util.spec_from_file_location("m04_client", ROOT / "pico/mqtt_tls.py")
        self.client = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.client)
        # Host-only APIs are replaced explicitly; these tests exercise startup control flow.
        self.client.report_versions = Mock()
        self.client.heap_free = Mock(return_value=100000)

    def run_main(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertFalse(self.client.main())
        self.assertIn("M04 result=FAIL", output.getvalue())
        return output.getvalue()

    def test_missing_ca_is_config_failure_before_connection(self):
        self.ca.unlink()
        output = self.run_main()
        self.assertIn("M04 category=config", output)
        self.assertIn("TLS_CA_FILE", output)
        self.ssl.SSLContext.assert_not_called()
        self.mqtt.MQTTClient.assert_not_called()

    def test_unreadable_ca_is_config_failure(self):
        with patch("builtins.open", side_effect=OSError(errno.EACCES)):
            output = self.run_main()
        self.assertIn("M04 category=config", output)
        self.ssl.SSLContext.assert_not_called()
        self.mqtt.MQTTClient.assert_not_called()

    def test_readable_ca_requires_certificate_verification(self):
        context = self.client.make_tls_context()
        self.ssl.SSLContext.assert_called_once_with(self.ssl.PROTOCOL_TLS_CLIENT)
        self.assertIs(context.verify_mode, self.ssl.CERT_REQUIRED)
        context.load_verify_locations.assert_called_once_with(cafile=str(self.ca))

    def test_invalid_ca_remains_tls_failure(self):
        self.ssl.SSLContext.return_value.load_verify_locations.side_effect = ValueError("bad CA")
        self.assertIn("M04 category=tls", self.run_main())
        self.mqtt.MQTTClient.assert_not_called()

    def test_ntp_failures_are_time_failures_before_connection(self):
        self.client.ON_PICO = True
        for error in (OSError(errno.ETIMEDOUT), OSError(errno.EHOSTUNREACH),
                      ValueError("invalid NTP response")):
            with self.subTest(error=error):
                self.ntptime.settime.side_effect = error
                output = self.run_main()
                self.assertIn("M04 category=time", output)
                self.assertIn("NTP clock synchronization failed", output)
                self.ssl.SSLContext.assert_not_called()
                self.mqtt.MQTTClient.assert_not_called()
                self.clock.gmtime.assert_not_called()

    def test_successful_ntp_checks_utc_clock(self):
        self.client.ON_PICO = True
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.client.sync_time()
        self.ntptime.settime.assert_called_once_with()
        self.clock.gmtime.assert_called_once_with()
        self.assertIn("M04 time_source=ntp", output.getvalue())
        self.assertIn("M04 utc_time=2026-12-05T12:00:00Z", output.getvalue())

    def test_connection_timeout_remains_timeout(self):
        mqtt_client = self.mqtt.MQTTClient.return_value
        mqtt_client.connect.side_effect = OSError(errno.ETIMEDOUT)
        self.assertIn("M04 category=timeout", self.run_main())
        mqtt_client.connect.assert_called_once_with(timeout=self.client.CONNECT_TIMEOUT_S)
        mqtt_client.sock.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()

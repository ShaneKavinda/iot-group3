"""Host tests for the Pico entry point's optional M07 boot check."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


def load_main(config, sensor_loop, wifi, check_broker):
    """Load main.py with mocked device-side dependencies."""
    modules = {
        "config": config,
        "sensor_loop": sensor_loop,
        "wifi": wifi,
        "check_broker": check_broker,
    }
    with patch.dict(sys.modules, modules):
        spec = importlib.util.spec_from_file_location(
            "m06_main_test", ROOT / "pico" / "main.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


class MainBootFlagTests(unittest.TestCase):
    def test_default_off_runs_sensor_loop_without_network_calls(self):
        sensor_loop = types.SimpleNamespace(main=Mock())
        wifi = types.SimpleNamespace(connect_to_lab_wifi=Mock())
        broker = types.SimpleNamespace(check_broker_reachability=Mock())
        config = types.SimpleNamespace(CHECK_BROKER_AT_BOOT=False)
        main = load_main(config, sensor_loop, wifi, broker)

        main.main()

        sensor_loop.main.assert_called_once_with()
        wifi.connect_to_lab_wifi.assert_not_called()
        broker.check_broker_reachability.assert_not_called()

    def test_enabled_unreachable_broker_still_runs_sensor_loop(self):
        sensor_loop = types.SimpleNamespace(main=Mock())
        wifi = types.SimpleNamespace(connect_to_lab_wifi=Mock())
        broker = types.SimpleNamespace(
            check_broker_reachability=Mock(return_value=False))
        config = types.SimpleNamespace(CHECK_BROKER_AT_BOOT=True)
        main = load_main(config, sensor_loop, wifi, broker)

        with patch.dict(sys.modules, {"wifi": wifi, "check_broker": broker}):
            main.main()

        wifi.connect_to_lab_wifi.assert_called_once_with()
        broker.check_broker_reachability.assert_called_once_with()
        sensor_loop.main.assert_called_once_with()

    def test_m07_publisher_uses_verified_client_and_disconnects(self):
        sensor_loop = types.SimpleNamespace(main=Mock())
        wifi = types.SimpleNamespace(connect_to_lab_wifi=Mock())
        broker = types.SimpleNamespace(check_broker_reachability=Mock())
        client = Mock()
        publisher = object()
        tls = types.SimpleNamespace(
            sync_time=Mock(), make_client=Mock(return_value=client),
            CONNECT_TIMEOUT_S=10)
        telemetry = types.SimpleNamespace(
            TelemetryPublisher=Mock(return_value=publisher))
        config = types.SimpleNamespace(
            CHECK_BROKER_AT_BOOT=False, PUBLISH_ENABLED=True, PUBLISH_MS=5000,
            MQTT_TOPIC="iot/group3/sensor", MQTT_QOS=0,
            MQTT_CLIENT_ID="pico-test")
        with patch.dict(sys.modules, {
            "wifi": wifi, "check_broker": broker,
            "mqtt_tls": tls, "telemetry": telemetry}):
            main = load_main(config, sensor_loop, wifi, broker)
            main.main()

        wifi.connect_to_lab_wifi.assert_called_once_with()
        tls.sync_time.assert_called_once_with()
        tls.make_client.assert_called_once_with()
        client.connect.assert_called_once_with(timeout=10)
        telemetry.TelemetryPublisher.assert_called_once_with(
            client, "iot/group3/sensor", 0, "pico-test")
        sensor_loop.main.assert_called_once_with(publisher=publisher)
        client.disconnect.assert_called_once_with()

    def test_m07_tls_startup_failure_falls_back_to_local_sensor_loop(self):
        sensor_loop = types.SimpleNamespace(main=Mock())
        wifi = types.SimpleNamespace(connect_to_lab_wifi=Mock())
        broker = types.SimpleNamespace(check_broker_reachability=Mock())
        client = Mock()
        client.connect.side_effect = OSError("TLS connection failed")
        tls = types.SimpleNamespace(
            sync_time=Mock(), make_client=Mock(return_value=client),
            CONNECT_TIMEOUT_S=10)
        telemetry = types.SimpleNamespace(TelemetryPublisher=Mock())
        config = types.SimpleNamespace(
            CHECK_BROKER_AT_BOOT=False, PUBLISH_ENABLED=True, PUBLISH_MS=5000,
            MQTT_TOPIC="iot/group3/sensor", MQTT_QOS=0,
            MQTT_CLIENT_ID="pico-test")
        with patch.dict(sys.modules, {
            "wifi": wifi, "check_broker": broker,
            "mqtt_tls": tls, "telemetry": telemetry}):
            main = load_main(config, sensor_loop, wifi, broker)
            main.main()

        telemetry.TelemetryPublisher.assert_not_called()
        sensor_loop.main.assert_called_once_with()

    def test_invalid_m07_config_falls_back_before_network_startup(self):
        sensor_loop = types.SimpleNamespace(main=Mock())
        wifi = types.SimpleNamespace(connect_to_lab_wifi=Mock())
        broker = types.SimpleNamespace(check_broker_reachability=Mock())
        config = types.SimpleNamespace(
            CHECK_BROKER_AT_BOOT=False, PUBLISH_ENABLED=True, PUBLISH_MS=0)
        main = load_main(config, sensor_loop, wifi, broker)

        main.main()

        wifi.connect_to_lab_wifi.assert_not_called()
        sensor_loop.main.assert_called_once_with()

    def test_m08_boot_connect_failure_starts_publisher_disconnected(self):
        sensor_loop = types.SimpleNamespace(main=Mock())
        wifi = types.SimpleNamespace(connect_to_lab_wifi=Mock())
        broker = types.SimpleNamespace(check_broker_reachability=Mock())
        client = Mock()
        client.sock = None
        client.connect.side_effect = OSError("broker down")
        tls = types.SimpleNamespace(
            sync_time=Mock(), make_client=Mock(return_value=client),
            CONNECT_TIMEOUT_S=10)
        publisher = types.SimpleNamespace(client=None)
        telemetry = types.SimpleNamespace(
            TelemetryPublisher=Mock(return_value=publisher))
        config = types.SimpleNamespace(
            CHECK_BROKER_AT_BOOT=False, PUBLISH_ENABLED=True, PUBLISH_MS=5000,
            MQTT_TOPIC="iot/group3/sensor", MQTT_QOS=0,
            MQTT_CLIENT_ID="pico-test", RECONNECT_ENABLED=True)
        with patch.dict(sys.modules, {
            "wifi": wifi, "check_broker": broker,
            "mqtt_tls": tls, "telemetry": telemetry}):
            main = load_main(config, sensor_loop, wifi, broker)
            main.main()

        args, kwargs = telemetry.TelemetryPublisher.call_args
        self.assertEqual(args, (None, "iot/group3/sensor", 0, "pico-test"))
        self.assertTrue(callable(kwargs["reconnect"]))
        sensor_loop.main.assert_called_once_with(publisher=publisher)

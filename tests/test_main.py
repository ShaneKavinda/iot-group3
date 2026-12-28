"""Host tests for the Pico entry point's optional M07 boot check."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


def load_defense():
    spec = importlib.util.spec_from_file_location(
        "defense", ROOT / "pico" / "defense.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_main(config, sensor_loop, wifi, check_broker):
    """Load main.py with mocked device-side dependencies."""
    modules = {
        "config": config,
        "sensor_loop": sensor_loop,
        "wifi": wifi,
        "check_broker": check_broker,
        "defense": load_defense(),
        "machine": types.SimpleNamespace(reset_cause=lambda: 1, WDT_RESET=3),
        "time": types.SimpleNamespace(ticks_ms=lambda: 0, ticks_diff=lambda a, b: a - b),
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
            "mqtt_tls": tls, "telemetry": telemetry,
            "defense": load_defense()}):
            main = load_main(config, sensor_loop, wifi, broker)
            main.main()

        wifi.connect_to_lab_wifi.assert_called_once_with()
        tls.sync_time.assert_called_once_with()
        tls.make_client.assert_called_once_with()
        client.connect.assert_called_once_with(timeout=10)
        telemetry.TelemetryPublisher.assert_called_once_with(
            client, "iot/group3/sensor", 0, "pico-test",
            defense_mode="B0", padding_target_bytes=None)
        sensor_loop.main.assert_called_once_with(publisher=publisher)
        client.disconnect.assert_called_once_with()


class WifiReconnectTests(unittest.TestCase):
    def setUp(self):
        self.config = types.SimpleNamespace(WIFI_SSID="lab", WIFI_PASSWORD="private")
        self.main = load_main(self.config, Mock(), Mock(), Mock())
        self.wlan = Mock()
        self.wlan.active.return_value = True
        self.wlan.status.return_value = 0
        self.network = types.SimpleNamespace(WLAN=Mock(return_value=self.wlan),
                                             STAT_CONNECTING=1)
        self.tls = types.SimpleNamespace(make_client=Mock())

    def test_existing_join_is_not_restarted(self):
        self.wlan.isconnected.return_value = False
        self.wlan.status.return_value = 1
        with patch.dict(sys.modules, {"network": self.network}):
            with self.assertRaisesRegex(OSError, "Wi-Fi not connected"):
                self.main._make_reconnect(self.tls)()
        self.wlan.connect.assert_not_called()
        self.wlan.active.assert_called_once_with()
        self.tls.make_client.assert_not_called()

    def test_idle_or_failed_join_is_started_without_waiting(self):
        self.wlan.isconnected.return_value = False
        for status in (0, -1, -2, -3):
            with self.subTest(status=status):
                self.wlan.status.return_value = status
                self.wlan.connect.reset_mock()
                with patch.dict(sys.modules, {"network": self.network}):
                    with self.assertRaises(OSError):
                        self.main._make_reconnect(self.tls)()
                self.wlan.connect.assert_called_once_with("lab", "private")
        self.tls.make_client.assert_not_called()

    def test_rejoined_wifi_opens_fresh_tls_client_with_timeout(self):
        self.wlan.isconnected.return_value = True
        with patch.dict(sys.modules, {"network": self.network}):
            client = self.main._make_reconnect(self.tls)()
        self.assertIs(client, self.tls.make_client.return_value)
        client.connect.assert_called_once_with(timeout=5)
        self.wlan.connect.assert_not_called()

    def test_failed_tls_reconnect_closes_socket(self):
        self.wlan.isconnected.return_value = True
        client = self.tls.make_client.return_value
        client.connect.side_effect = OSError("timeout")
        with patch.dict(sys.modules, {"network": self.network}):
            with self.assertRaises(OSError):
                self.main._make_reconnect(self.tls)()
        client.sock.close.assert_called_once_with()

    def test_reconnect_reclaims_garbage_before_each_tls_allocation(self):
        """A constrained allocator must recover after a failed connection attempt."""
        self.wlan.isconnected.return_value = True
        memory = {'reclaimed': False}
        first, second = Mock(), Mock()
        first.connect.side_effect = OSError('ETIMEDOUT')
        clients = iter((first, second))

        def allocate():
            if not memory['reclaimed']:
                raise MemoryError('synthetic fragmented heap')
            memory['reclaimed'] = False
            return next(clients)

        self.tls.make_client.side_effect = allocate
        reconnect = self.main._make_reconnect(self.tls)
        with patch.dict(sys.modules, {'network': self.network}), \
                patch.object(self.main.gc, 'collect', side_effect=lambda: memory.update(reclaimed=True)):
            with self.assertRaisesRegex(OSError, 'ETIMEDOUT'):
                reconnect()
            self.assertIs(reconnect(), second)
        first.sock.close.assert_called_once_with()
        first.connect.assert_called_once_with(timeout=5)
        second.connect.assert_called_once_with(timeout=5)

    def test_inactive_radio_does_not_trust_stale_connected_status(self):
        self.wlan.active.return_value = False
        self.wlan.isconnected.return_value = True
        with patch.dict(sys.modules, {"network": self.network}):
            with self.assertRaises(OSError):
                self.main._make_reconnect(self.tls)()
        self.wlan.active.assert_any_call(True)
        self.wlan.connect.assert_called_once_with("lab", "private")
        self.tls.make_client.assert_not_called()

    def test_clock_failure_blocks_tls_until_a_later_successful_sync(self):
        self.wlan.isconnected.return_value = True
        self.tls.sync_time = Mock(side_effect=[OSError("NTP timeout"), None])
        reconnect = self.main._make_reconnect(self.tls, time_ready=False)
        with patch.dict(sys.modules, {"network": self.network}):
            with self.assertRaisesRegex(OSError, "NTP timeout"):
                reconnect()
            self.tls.make_client.assert_not_called()
            reconnect()
            reconnect()
        self.assertEqual(self.tls.sync_time.call_count, 2)
        self.assertEqual(self.tls.make_client.call_count, 2)

    def test_stalled_pending_join_retries_only_after_deadline(self):
        self.wlan.isconnected.return_value = False
        self.wlan.status.return_value = 1
        self.main.time.ticks_ms = Mock(side_effect=[0, 14999, 15000])
        reconnect = self.main._make_reconnect(self.tls)
        with patch.dict(sys.modules, {"network": self.network}):
            for _ in range(2):
                with self.assertRaises(OSError):
                    reconnect()
            self.wlan.connect.assert_not_called()
            self.wlan.disconnect.assert_not_called()
            with self.assertRaises(OSError):
                reconnect()
        self.wlan.disconnect.assert_called_once_with()
        self.wlan.connect.assert_called_once_with("lab", "private")


class MainFailureTests(unittest.TestCase):
    def test_reconnect_recovers_initial_wifi_or_clock_failure_without_skipping_time(self):
        for failed_stage in ("wifi", "clock"):
            with self.subTest(stage=failed_stage):
                config = types.SimpleNamespace(
                    CHECK_BROKER_AT_BOOT=False, PUBLISH_ENABLED=True, PUBLISH_MS=5000,
                    MQTT_TOPIC="iot/group3/sensor", MQTT_QOS=0,
                    MQTT_CLIENT_ID="pico-test", RECONNECT_ENABLED=True)
                wifi = types.SimpleNamespace(connect_to_lab_wifi=Mock())
                tls = types.SimpleNamespace(sync_time=Mock(), make_client=Mock(), CONNECT_TIMEOUT_S=10)
                failing = wifi.connect_to_lab_wifi if failed_stage == "wifi" else tls.sync_time
                failing.side_effect = OSError("temporary startup outage")
                telemetry = types.SimpleNamespace(TelemetryPublisher=Mock(return_value=types.SimpleNamespace(client=None)))
                loop = types.SimpleNamespace(main=Mock())
                with patch.dict(sys.modules, {
                        "wifi": wifi, "mqtt_tls": tls, "telemetry": telemetry,
                        "defense": load_defense()}):
                    main = load_main(config, loop, wifi, Mock())
                    main.main()
                tls.make_client.assert_not_called()
                self.assertIsNone(telemetry.TelemetryPublisher.call_args.args[0])
                reconnect = telemetry.TelemetryPublisher.call_args.kwargs["reconnect"]
                self.assertEqual(
                    telemetry.TelemetryPublisher.call_args.kwargs["defense_mode"], "B0")
                tls.sync_time.reset_mock(side_effect=True)
                wlan = Mock()
                wlan.active.return_value = wlan.isconnected.return_value = True
                network = types.SimpleNamespace(WLAN=lambda: wlan, STAT_CONNECTING=1)
                with patch.dict(sys.modules, {"network": network}):
                    self.assertIs(reconnect(), tls.make_client.return_value)
                tls.sync_time.assert_called_once_with()
                tls.make_client.return_value.connect.assert_called_once_with(timeout=5)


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
            "mqtt_tls": tls, "telemetry": telemetry,
            "defense": load_defense()}):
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
            "mqtt_tls": tls, "telemetry": telemetry,
            "defense": load_defense()}):
            main = load_main(config, sensor_loop, wifi, broker)
            main.main()

        args, kwargs = telemetry.TelemetryPublisher.call_args
        self.assertEqual(args, (None, "iot/group3/sensor", 0, "pico-test"))
        self.assertTrue(callable(kwargs["reconnect"]))
        self.assertEqual(kwargs["defense_mode"], "B0")
        self.assertIsNone(kwargs["padding_target_bytes"])
        sensor_loop.main.assert_called_once_with(publisher=publisher)

    def test_d1_mode_passes_padding_target_to_publisher(self):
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
            MQTT_CLIENT_ID="pico-test", DEFENSE_MODE="D1",
            PADDING_TARGET_BYTES=320)
        with patch.dict(sys.modules, {
            "wifi": wifi, "check_broker": broker,
            "mqtt_tls": tls, "telemetry": telemetry,
            "defense": load_defense()}):
            main = load_main(config, sensor_loop, wifi, broker)
            main.main()
        telemetry.TelemetryPublisher.assert_called_once_with(
            client, "iot/group3/sensor", 0, "pico-test",
            defense_mode="D1", padding_target_bytes=320)
        sensor_loop.main.assert_called_once_with(publisher=publisher)

    def test_unimplemented_defense_modes_preserve_local_processing_without_connecting(self):
        for mode in ('D3',):
            sensor_loop = types.SimpleNamespace(main=Mock())
            wifi = types.SimpleNamespace(connect_to_lab_wifi=Mock())
            broker = types.SimpleNamespace(check_broker_reachability=Mock())
            tls = types.SimpleNamespace(sync_time=Mock(), make_client=Mock())
            telemetry = types.SimpleNamespace(TelemetryPublisher=Mock())
            config = types.SimpleNamespace(
                CHECK_BROKER_AT_BOOT=False, PUBLISH_ENABLED=True, PUBLISH_MS=5000,
                MQTT_TOPIC='iot/group3/sensor', MQTT_QOS=0,
                MQTT_CLIENT_ID='pico-test', DEFENSE_MODE=mode)
            with self.subTest(mode=mode), patch.dict(sys.modules, {
                'wifi': wifi, 'mqtt_tls': tls, 'telemetry': telemetry,
                'defense': load_defense()}):
                main = load_main(config, sensor_loop, wifi, broker)
                main.main()
            wifi.connect_to_lab_wifi.assert_not_called()
            tls.make_client.assert_not_called()
            telemetry.TelemetryPublisher.assert_not_called()
            sensor_loop.main.assert_called_once_with()

"""Host-side startup checks with simulated MicroPython networking; no hardware."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


def load_module(name, modules):
    spec = importlib.util.spec_from_file_location(name, ROOT / "pico" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(module)
    return module


class WifiTests(unittest.TestCase):
    def setUp(self):
        self.elapsed = 0
        period = 65536
        self.clock = types.SimpleNamespace(
            ticks_ms=lambda: (60000 + self.elapsed) % period,
            ticks_add=lambda value, delta: (value + delta) % period,
            ticks_diff=lambda end, start: (end - start + period // 2) % period - period // 2,
            sleep_ms=self.advance,
        )
        self.net = Mock()
        self.net.ifconfig.return_value = ("192.0.2.2", "", "", "")
        self.network = types.SimpleNamespace(WLAN=Mock(return_value=self.net))
        self.wifi = load_module("wifi", {
            "time": self.clock, "network": self.network,
            "config": types.SimpleNamespace(WIFI_SSID="test", WIFI_PASSWORD="test"),
        })

    def advance(self, duration):
        self.elapsed += duration

    def test_existing_connection(self):
        self.net.isconnected.return_value = True
        self.assertIs(self.wifi.connect_to_lab_wifi(), self.net)
        self.net.active.assert_called_once_with(True)
        self.net.connect.assert_not_called()
        self.assertEqual(self.elapsed, 0)

    def test_bench_default_disables_power_save_on_existing_connection(self):
        self.net.isconnected.return_value = True
        self.wifi.connect_to_lab_wifi()
        self.net.config.assert_called_once_with(pm=self.net.PM_NONE)

    def test_power_save_opt_in_keeps_driver_setting(self):
        self.wifi.config.WIFI_POWER_SAVE = True
        self.net.isconnected.return_value = True
        self.wifi.connect_to_lab_wifi()
        self.net.config.assert_not_called()

    def test_delayed_connection_across_tick_wrap(self):
        self.net.isconnected.side_effect = lambda: self.elapsed >= 7000
        self.assertIs(self.wifi.connect_to_lab_wifi(), self.net)
        self.assertEqual(self.elapsed, 7000)
        self.net.connect.assert_called_once_with("test", "test")
        self.net.active.assert_called_once_with(True)

    def test_timeout_disables_retries(self):
        self.net.isconnected.return_value = False
        with self.assertRaisesRegex(RuntimeError, "15 s"):
            self.wifi.connect_to_lab_wifi()
        self.assertEqual(self.elapsed, 15000)
        self.assertEqual(self.net.active.call_args_list, [((True,),), ((False,),)])


class BrokerTests(unittest.TestCase):
    def setUp(self):
        self.sock = Mock()
        self.socket = types.SimpleNamespace(
            AF_INET=2, SOCK_STREAM=1, socket=Mock(return_value=self.sock),
            getaddrinfo=Mock(return_value=[(2, 1, 6, "", ("192.0.2.1", 8883))]),
        )
        self.broker = load_module("check_broker", {
            "socket": self.socket, "wifi": types.SimpleNamespace(),
            "config": types.SimpleNamespace(MQTT_HOST="broker.test", MQTT_PORT=8883),
        })

    def test_resolved_address_and_socket_closed(self):
        self.assertTrue(self.broker.check_broker_reachability())
        self.socket.getaddrinfo.assert_called_once_with("broker.test", 8883, 2, 1)
        self.sock.connect.assert_called_once_with(("192.0.2.1", 8883))
        self.sock.settimeout.assert_called_once_with(5)
        self.sock.close.assert_called_once_with()

    def test_connection_failure_closes_socket(self):
        self.sock.connect.side_effect = OSError("refused")
        self.assertFalse(self.broker.check_broker_reachability())
        self.sock.close.assert_called_once_with()

    def test_dns_failure(self):
        self.socket.getaddrinfo.side_effect = OSError("DNS failed")
        self.assertFalse(self.broker.check_broker_reachability())
        self.socket.socket.assert_not_called()


if __name__ == "__main__":
    unittest.main()

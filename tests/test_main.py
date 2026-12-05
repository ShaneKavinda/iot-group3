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

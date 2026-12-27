"""Opt-in physical fault checks; run with pc/check_m08_recovery.py, never at boot."""
import time
import network
import config
import sensor_loop
import main


class CheckFinished(Exception):
    pass


def run(case):
    if case not in ("wifi", "watchdog"):
        raise ValueError("M08_RECOVERY_CASE must be wifi or watchdog")
    if not getattr(config, "PUBLISH_ENABLED", False):
        raise ValueError("Provision PUBLISH_ENABLED=True before checking recovery")
    if not getattr(config, "RECONNECT_ENABLED", False):
        raise ValueError("Provision RECONNECT_ENABLED=True before checking recovery")
    if config.SAMPLING_MS != 1000 or config.PUBLISH_MS != 5000:
        raise ValueError("Recovery checks require 1000 ms samples / 5000 ms publishes")
    config.WATCHDOG_MS = 8000  # RAM only; reboot restores the provisioned setting.
    original_diag = sensor_loop._print_diagnostics
    original_ssid = config.WIFI_SSID
    state = {"slots": 0, "started": None, "restored": False, "healthy": 0}

    def diagnostic(publisher, tick_ms, free_heap_bytes, led_state):
        original_diag(publisher, tick_ms, free_heap_bytes, led_state)
        state["slots"] += 1
        if state["started"] is None and state["slots"] >= 3:
            state["started"] = time.ticks_ms()
            if case == "watchdog":
                print("M08_CHECK fault=watchdog_starvation timeout_ms=8000")
                while True:
                    time.sleep_ms(100)  # Deliberately do not feed machine.WDT.
            else:
                # This affects only the Pico; the PC/broker stay on their Wi-Fi.
                network.WLAN().disconnect()
                config.WIFI_SSID = "m08-unavailable"  # Valid SSID length (15 bytes).
                print("M08_CHECK fault=wifi_down duration_ms=20000")
        elif case == "wifi" and state["started"] is not None:
            if not state["restored"]:
                if time.ticks_diff(time.ticks_ms(), state["started"]) >= 20000:
                    config.WIFI_SSID = original_ssid
                    network.WLAN().disconnect()  # Cancel the unavailable-SSID join.
                    state["restored"] = True
                    print("M08_CHECK wifi=available")
            elif publisher.connected and network.WLAN().isconnected():
                state["healthy"] += 1
                if state["healthy"] >= 3:
                    raise CheckFinished()

    sensor_loop._print_diagnostics = diagnostic
    try:
        main.main()
    except CheckFinished:
        print("M08_CHECK result=pass case=wifi")
    finally:
        config.WIFI_SSID = original_ssid
        sensor_loop._print_diagnostics = original_diag


run(config.M08_RECOVERY_CASE)

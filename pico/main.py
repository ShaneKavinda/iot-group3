# pico/main.py — Pico W entry point (runs on boot or when executed in Thonny).
import sensor_loop
import config  # pyright: ignore[reportMissingImports]
import machine  # pyright: ignore[reportMissingImports]
import time
import gc

RECONNECT_TIMEOUT_S = 5  # Keep below the RP2040 watchdog limit (about 8.3 s).
WIFI_JOIN_TIMEOUT_MS = 15000  # Retry a stalled association without blocking samples.


def _make_reconnect(mqtt_tls, time_ready=True):
    """M08: return a function that opens a fresh verified MQTT/TLS client."""
    join_started_ms = None
    def reconnect():
        nonlocal time_ready, join_started_ms
        import network  # pyright: ignore[reportMissingImports]
        wlan = network.WLAN()
        active = wlan.active()
        connected = wlan.isconnected()
        print("M08 wifi active={} connected={} status={}".format(
            int(bool(active)), int(bool(connected)), wlan.status()))
        if not active or not connected:
            # Start a non-blocking Wi-Fi join and try MQTT again next slot.
            if not active:
                wlan.active(True)
                if not getattr(config, 'WIFI_POWER_SAVE', False):
                    wlan.config(pm=wlan.PM_NONE)
            now_ms = time.ticks_ms()
            pending = wlan.status() == network.STAT_CONNECTING
            if pending and join_started_ms is None:
                join_started_ms = now_ms
            expired = (join_started_ms is not None
                       and time.ticks_diff(now_ms, join_started_ms) >= WIFI_JOIN_TIMEOUT_MS)
            if not pending or expired:
                if pending:
                    wlan.disconnect()
                    print("M08 wifi=rejoin_restart timeout_ms={}".format(WIFI_JOIN_TIMEOUT_MS))
                wlan.connect(config.WIFI_SSID, config.WIFI_PASSWORD)
                join_started_ms = now_ms
                print("M08 wifi=rejoin_started")
            else:
                print("M08 wifi=rejoin_pending")
            raise OSError("Wi-Fi not connected; retry next publish slot")
        join_started_ms = None
        if not time_ready:
            mqtt_tls.sync_time()  # Never skip trusted UTC setup after a failed boot.
            time_ready = True
        # A failed attempt leaves temporary TLS objects for the collector. Reclaim
        # them before allocating the next context/handshake on the small Pico heap.
        gc.collect()
        client = mqtt_tls.make_client()
        try:
            client.connect(timeout=RECONNECT_TIMEOUT_S)
        except Exception:
            sock = getattr(client, "sock", None)
            if sock is not None:
                sock.close()
            raise
        return client
    return reconnect


def main():
    cause = machine.reset_cause()
    print("M08 boot reset_cause={} watchdog_reset={}".format(
        cause, int(cause == machine.WDT_RESET)))
    # M06 local processing continues even when optional networking fails.
    network_ready = False
    if getattr(config, "CHECK_BROKER_AT_BOOT", False):
        import wifi
        import check_broker
        wifi.connect_to_lab_wifi()
        network_ready = True
        if not check_broker.check_broker_reachability():
            print("Broker not reachable; continuing with local sensor loop.")
    publisher = None
    client = None
    if getattr(config, "PUBLISH_ENABLED", False):
        try:
            publish_ms = getattr(config, "PUBLISH_MS", None)
            if type(publish_ms) is not int or publish_ms <= 0:
                raise ValueError("PUBLISH_MS must be a positive integer in ms")
            topic = config.MQTT_TOPIC
            qos = config.MQTT_QOS
            device_id = config.MQTT_CLIENT_ID
            if (not isinstance(topic, str) or not topic
                    or "+" in topic or "#" in topic or "\x00" in topic
                    or type(qos) is not int or qos not in (0, 1)
                    or not isinstance(device_id, str) or not device_id):
                raise ValueError("M07 MQTT topic, QoS, or client ID is invalid")
            import wifi
            import mqtt_tls
            import defense
            from telemetry import TelemetryPublisher
            defense_mode = defense.validate_mode(
                getattr(config, "DEFENSE_MODE", "B0"))
            padding_target_bytes = getattr(
                config, "PADDING_TARGET_BYTES",
                defense.DEFAULT_PADDING_TARGET_BYTES)
            if defense.mode_uses_padding(defense_mode):
                padding_target_bytes = defense.validate_padding_target(
                    padding_target_bytes)
            else:
                padding_target_bytes = None
            reconnect = None
            if getattr(config, "RECONNECT_ENABLED", False):
                reconnect = _make_reconnect(mqtt_tls, time_ready=False)
            try:
                if not network_ready:
                    wifi.connect_to_lab_wifi()
                mqtt_tls.sync_time()
                if reconnect is not None:
                    reconnect = _make_reconnect(mqtt_tls, time_ready=True)
                client = mqtt_tls.make_client()
                client.connect(timeout=mqtt_tls.CONNECT_TIMEOUT_S)
            except Exception as error:
                if reconnect is None:
                    raise
                # M08: start disconnected; the publisher retries each slot.
                print("M08 publisher=disconnected_at_boot error={}".format(
                    str(error).replace("\n", " ").replace("\r", " ")))
                sock = getattr(client, "sock", None) if client is not None else None
                if sock is not None:
                    sock.close()
                client = None
            publisher_kwargs = dict(
                defense_mode=defense_mode,
                padding_target_bytes=padding_target_bytes)
            if reconnect is None:
                publisher = TelemetryPublisher(
                    client, topic, qos, device_id, **publisher_kwargs)
                print("M07 publisher=connected tls_peer_verified=true "
                      "defense_mode={}".format(defense_mode))
            else:
                publisher = TelemetryPublisher(
                    client, topic, qos, device_id, reconnect=reconnect,
                    **publisher_kwargs)
                print("M08 publisher=ready reconnect=enabled connected={} "
                      "defense_mode={}".format(
                          int(client is not None), defense_mode))
        except Exception as error:
            print("M07 publisher=unavailable; local sensor processing continues: {}".format(
                str(error).replace("\n", " ").replace("\r", " ")))
            if client is not None:
                sock = getattr(client, "sock", None)
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass
            client = None
    try:
        if publisher is None:
            sensor_loop.main()
        else:
            sensor_loop.main(publisher=publisher)
    finally:
        # After a reconnect the publisher holds a newer client than `client`.
        client = getattr(publisher, "client", client)
        if client is not None:
            try:
                client.disconnect()
            except (OSError, ValueError):
                pass

if __name__ == "__main__":
    main()

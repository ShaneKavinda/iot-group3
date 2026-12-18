# pico/main.py — Pico W entry point (runs on boot or when executed in Thonny).
import sensor_loop
import config  # pyright: ignore[reportMissingImports]

RECONNECT_TIMEOUT_S = 5  # Keep below the RP2040 watchdog limit (about 8.3 s).


def _make_reconnect(mqtt_tls):
    """M08: return a function that opens a fresh verified MQTT/TLS client."""
    def reconnect():
        import network  # pyright: ignore[reportMissingImports]
        wlan = network.WLAN()
        if not wlan.isconnected():
            # Start a non-blocking Wi-Fi join and try MQTT again next slot.
            wlan.active(True)
            wlan.connect(config.WIFI_SSID, config.WIFI_PASSWORD)
            raise OSError("Wi-Fi not connected; join started")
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
            from telemetry import TelemetryPublisher
            if not network_ready:
                wifi.connect_to_lab_wifi()
            mqtt_tls.sync_time()
            reconnect = None
            if getattr(config, "RECONNECT_ENABLED", False):
                reconnect = _make_reconnect(mqtt_tls)
            try:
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
            if reconnect is None:
                publisher = TelemetryPublisher(
                    client, topic, qos, device_id)
                print("M07 publisher=connected tls_peer_verified=true")
            else:
                publisher = TelemetryPublisher(
                    client, topic, qos, device_id, reconnect=reconnect)
                print("M08 publisher=ready reconnect=enabled connected={}".format(
                    int(client is not None)))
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

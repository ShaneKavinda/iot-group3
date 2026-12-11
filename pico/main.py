# pico/main.py — Pico W entry point (runs on boot or when executed in Thonny).
import sensor_loop
import config  # pyright: ignore[reportMissingImports]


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
            client = mqtt_tls.make_client()
            client.connect(timeout=mqtt_tls.CONNECT_TIMEOUT_S)
            publisher = TelemetryPublisher(
                client, topic, qos, device_id)
            print("M07 publisher=connected tls_peer_verified=true")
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
        if client is not None:
            try:
                client.disconnect()
            except (OSError, ValueError):
                pass

if __name__ == "__main__":
    main()

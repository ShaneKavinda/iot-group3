# pico/check_broker.py — verify the MQTT broker (the PC) is reachable from the
# Pico W over the lab Wi-Fi network, not just loopback.
#
# Usage (M03): run this on the Pico W via Thonny once it is connected to the
# lab AP. It records the Pico's own IP, resolves the broker host, and opens a
# plain TCP connection to the broker port. No MQTT/TLS logic is involved — this
# is a reachability check only.
import socket

import wifi
import config


def _is_loopback(host):
    return host in ("127.0.0.1", "localhost")


def check_broker_reachability():
    """Return True if a TCP connection to config.MQTT_HOST:config.MQTT_PORT succeeds."""
    host = config.MQTT_HOST
    port = config.MQTT_PORT
    if _is_loopback(host):
        raise ValueError("MQTT_HOST must be the PC's LAN IP, not loopback: {!r}".format(host))

    # Resolve the host over the network and record what it maps to.
    try:
        addrs = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
    except OSError as e:
        print("Cannot resolve {}:{} -> {}".format(host, port, e))
        return False
    print("Resolved {} -> {}".format(host, [a[4][0] for a in addrs]))

    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.settimeout(5)
        s.connect(addrs[0][4])
    except OSError as e:
        print("NOT reachable: {}:{} -> {}".format(host, port, e))
        return False
    finally:
        s.close()
    print("Reachable: {}:{} (TCP connection OK)".format(host, port))
    return True


def main():
    wifi.connect_to_lab_wifi()
    ok = check_broker_reachability()
    print("Result: {}".format("OK" if ok else "FAILED"))
    return ok


if __name__ == "__main__":
    main()

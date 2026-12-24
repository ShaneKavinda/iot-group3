# pico/wifi.py — connect the Pico W to the lab Wi-Fi network.
import time

import network
import config


def connect_to_lab_wifi():
    """Connect to the lab Wi-Fi and print the Pico's LAN IP.

    Reuses an existing connection if present. Raises RuntimeError if the
    association does not complete within 15 s.
    """
    net = network.WLAN()
    net.active(True)
    if not getattr(config, 'WIFI_POWER_SAVE', False):
        net.config(pm=net.PM_NONE)
        print('Wi-Fi power_management=none')
    if net.isconnected():
        print("Already connected to Wi-Fi.")
    else:
        print("Connecting to '{}'.".format(config.WIFI_SSID))
        net.connect(config.WIFI_SSID, config.WIFI_PASSWORD)
        deadline = time.ticks_add(time.ticks_ms(), 15000)
        while not net.isconnected() and time.ticks_diff(deadline, time.ticks_ms()) > 0:
            time.sleep_ms(200)
        if not net.isconnected():
            net.active(False)  # Stop the RP2 driver's automatic connection retries.
            raise RuntimeError("Wi-Fi connection timed out after 15 s")
    print("Pico IP: {}".format(net.ifconfig()[0]))
    return net

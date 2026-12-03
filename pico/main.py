# pico/main.py — Pico W entry point (runs on boot or when executed in Thonny).
#
# Connects to the lab Wi-Fi, verifies the MQTT broker on the PC is reachable
# over the network (not loopback), then starts the BMP280 sensor loop.
import read_sensor
import check_broker
import wifi


def main():
    wifi.connect_to_lab_wifi()
    if not check_broker.check_broker_reachability():
        print("Broker not reachable; not starting the sensor loop.")
        return
    read_sensor.main(sample_count=20, continuous=False)  # If continuous=True, sample_count is ignored.

if __name__ == "__main__":
    main()

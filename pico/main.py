# pico/main.py — Pico W entry point (runs on boot or when executed in Thonny).
import sensor_loop
import config  # pyright: ignore[reportMissingImports]


def main():
    # M06: local sensor processing works without a network.
    if getattr(config, "CHECK_BROKER_AT_BOOT", False):
        import wifi
        import check_broker
        wifi.connect_to_lab_wifi()
        if not check_broker.check_broker_reachability():
            print("Broker not reachable; continuing with local sensor loop.")
    sensor_loop.main()

if __name__ == "__main__":
    main()

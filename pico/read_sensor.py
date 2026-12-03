# pico/read_sensor.py — stream temperature and pressure from the BMP280
# Each sample uses a fresh conversion and one burst for both measurements.
import os
import sys
import time
from machine import I2C, Pin
import config
from bmp280 import BMP280, BMP280_CASE_WEATHER, DRIVER_REVISION

# Plausibility windows for rejecting obviously invalid readings
# (BMP280 operating range is -40..85 degC; indoor lab pressure is ~950-1100 hPa,
# i.e. ~95000-110000 Pa, so accept a wider band and reject anything
# outside it).
TEMP_MIN_C = -40.0
TEMP_MAX_C = 85.0
PRESS_MIN_PA = 30000.0
PRESS_MAX_PA = 110000.0


def is_valid(temp_c, pressure_pa):
    """Return True if the reading is within the plausible sensor windows."""
    return (TEMP_MIN_C <= temp_c <= TEMP_MAX_C
            and PRESS_MIN_PA <= pressure_pa <= PRESS_MAX_PA)


def print_sample(elapsed, temp_c, pressure_pa, valid):
    """Print one sample: elapsed seconds, temperature in degC, pressure in Pa.

    Invalid readings are flagged rather than silently dropped so the
    log records that a sample was taken.
    """
    if valid:
        print("{:8.2f}s  T={:6.2f} °C  P={:8.2f} Pa".format(
            elapsed, temp_c, pressure_pa))
    else:
        print("{:8.2f}s  T={:6.2f} °C  P={:8.2f} Pa  INVALID".format(
            elapsed, temp_c, pressure_pa))


def main(sample_count=10, continuous=False):
    """Log ten samples by default; set continuous=True to sample forever.

    When continuous is True the sample_count limit is disregarded.
    """
    if not continuous and (sample_count is None or sample_count <= 0):
        raise ValueError("sample_count must be positive unless continuous=True")
    if config.SENSOR_MODEL != "BMP280":
        raise ValueError("This driver requires SENSOR_MODEL='BMP280'")
    if config.SAMPLING_MS <= 0:
        raise ValueError("SAMPLING_MS must be positive")
    bus = I2C(config.I2C_ID, scl=Pin(config.I2C_SCL_PIN),
              sda=Pin(config.I2C_SDA_PIN))
    print("Firmware:", sys.version)
    print("Implementation:", sys.implementation)
    print("Board:", os.uname())
    print("Driver:", DRIVER_REVISION)
    print("I2C devices found: ", [hex(addr) for addr in bus.scan()])
    bmp = BMP280(bus, addr=config.I2C_ADDRESS, use_case=BMP280_CASE_WEATHER)
    print("Sensor: BMP280 chip_id=0x{:02X} address=0x{:02X}".format(
        bmp.chip_id[0], config.I2C_ADDRESS))

    last_tick = time.ticks_ms()
    elapsed_ms = 0
    count = 0
    try:
        while continuous or count < sample_count:
            sample_start = time.ticks_ms()
            temp_c, pressure_pa = bmp.read()
            now = time.ticks_ms()
            elapsed_ms += time.ticks_diff(now, last_tick)
            last_tick = now
            print_sample(elapsed_ms / 1000.0, temp_c, pressure_pa,
                         is_valid(temp_c, pressure_pa))
            count += 1
            if not continuous and count < sample_count:
                next_sample = time.ticks_add(sample_start, config.SAMPLING_MS)
                time.sleep_ms(max(0, time.ticks_diff(next_sample, time.ticks_ms())))
    except KeyboardInterrupt:
        print("Exiting...")
    print("Samples:", count)


if __name__ == "__main__":
    main()

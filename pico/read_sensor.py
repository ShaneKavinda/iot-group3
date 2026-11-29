# pico/read_sensor.py — stream temperature and pressure from the BMP280
# I2C sensor on the Pico W, one sample per second.
#
# Hardware/driver usage follows the verified working example in
# docs/M02-pi.md (section 1): SDA -> GPIO0, SCL -> GPIO1, sensor at the
# default I2C address, driver exposing .temperature and .pressure
# properties. The dafvid driver returns temperature in degC and pressure
# in Pa; readings are logged in Pa to avoid losing precision in conversion.
#
# Output format follows docs/iot_inference_defense_implementation_plan.md
# (section 5.1): sample every 1 s, temperature in degC, pressure in Pa,
# and reject obviously invalid readings. Each sample triggers its own
# conversion, so samples are independent.
import time
from machine import I2C, Pin
from time import sleep
from bmp280 import BMP280

# I2C pins, as verified in the hardware record (docs/M02-pi.md section 1).
I2C_SDA_PIN = 0
I2C_SCL_PIN = 1

# Sampling interval in seconds (plan: sample every 1 s).
SAMPLE_INTERVAL_S = 1.0

# Plausibility windows for rejecting obviously invalid readings
# (BMP280 range is -40..125 degC; indoor lab pressure is ~950-1100 hPa,
# i.e. ~95000-110000 Pa, so accept a wider band and reject anything
# outside it).
TEMP_MIN_C = -40.0
TEMP_MAX_C = 125.0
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


def main():
    # I2C bus and sensor; driver validates the chip ID on construction.
    bus = I2C(0, scl=Pin(I2C_SCL_PIN), sda=Pin(I2C_SDA_PIN))
    print("I2C devices found: ", [hex(addr) for addr in bus.scan()])
    bmp = BMP280(bus)

    start = time.time()
    try:
        while True:
            temp_c = bmp.temperature        # degC
            pressure_pa = bmp.pressure      # driver returns Pa
            print_sample(time.time() - start, temp_c, pressure_pa,
                         is_valid(temp_c, pressure_pa))
            sleep(SAMPLE_INTERVAL_S)
    except KeyboardInterrupt:
        print("Exiting...")


if __name__ == "__main__":
    main()

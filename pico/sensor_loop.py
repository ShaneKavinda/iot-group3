"""Pico W M06 sensor-processing and on-board LED loop (no networking)."""
import gc
import time

from events import SensorProcessor, validate_config


def _format_measurement(value):
    """Format a value for the single-line device sample log."""
    if value is None:
        return "n/a"
    if type(value) not in (int, float):
        return str(value)
    return "{:.2f}".format(value)


def _print_sample(elapsed_s, tick_ms, result, led_state, free_heap_bytes,
                  invalid_count, sensor_errors, error=None):
    """Print one sample with explicit units and device-debug fields."""
    if error is None:
        error = "none"
    else:
        error = str(error).replace("\n", " ").replace("\r", " ")
    led = "on" if led_state else "off"
    print(
        "elapsed_s={:.3f} raw_temp_c={} raw_pressure_pa={} "
        "proc_temp_c={} proc_pressure_pa={} valid={} alarm={} led={} "
        "free_heap_bytes={} led_state={} pico_ticks_ms={} "
        "invalid_count={} sensor_errors={} error={}".format(
            elapsed_s,
            _format_measurement(result["raw_temp_c"]),
            _format_measurement(result["raw_pressure_pa"]),
            _format_measurement(result["proc_temp_c"]),
            _format_measurement(result["proc_pressure_pa"]),
            str(result["valid"]).lower(), str(result["alarm"]).lower(),
            led, free_heap_bytes, int(bool(led_state)), tick_ms,
            invalid_count, sensor_errors, error))


def run_loop(bmp, led, settings, max_samples=None, clock=time, heap=gc):
    """Run the sampling pipeline; optional max_samples supports simulation."""
    sampling_ms = settings.SAMPLING_MS
    validate_config(
        sampling_ms, settings.FILTER_WINDOW, settings.TEMP_MIN_C,
        settings.TEMP_MAX_C, settings.PRESSURE_MIN_PA,
        settings.PRESSURE_MAX_PA, settings.ALARM_THRESHOLD_C,
        settings.ALARM_CLEAR_C)
    processor = SensorProcessor(
        settings.TEMP_MIN_C, settings.TEMP_MAX_C,
        settings.PRESSURE_MIN_PA, settings.PRESSURE_MAX_PA,
        settings.ALARM_THRESHOLD_C, settings.ALARM_CLEAR_C,
        settings.FILTER_WINDOW)

    started_ms = clock.ticks_ms()
    next_sample_ms = clock.ticks_add(started_ms, sampling_ms)
    sample_count = 0
    sensor_errors = 0
    led.value(0)
    while max_samples is None or sample_count < max_samples:
        error = None
        try:
            raw_temp_c, raw_pressure_pa = bmp.read()
        except Exception as exc:
            sensor_errors += 1
            error = exc
            result = {
                "valid": False, "raw_temp_c": None,
                "raw_pressure_pa": None, "proc_temp_c": None,
                "proc_pressure_pa": None,
                "alarm": processor.alarm_detector.alarm, "changed": False,
            }
        else:
            result = processor.process(raw_temp_c, raw_pressure_pa)

        led_state = 1 if result["alarm"] else 0
        led.value(led_state)
        tick_ms = clock.ticks_ms()
        elapsed_s = clock.ticks_diff(tick_ms, started_ms) / 1000.0
        _print_sample(
            elapsed_s, tick_ms, result, led_state, heap.mem_free(),
            processor.invalid_count, sensor_errors, error)
        if result["changed"]:
            transition = "activated" if result["alarm"] else "cleared"
            print(
                "alarm_transition={} elapsed_s={:.3f} "
                "processed_temp_c={} alarm={} led_state={}".format(
                    transition, elapsed_s,
                    _format_measurement(result["proc_temp_c"]),
                    str(result["alarm"]).lower(), led_state))
        sample_count += 1

        remaining_ms = clock.ticks_diff(next_sample_ms, clock.ticks_ms())
        while remaining_ms <= 0:
            next_sample_ms = clock.ticks_add(next_sample_ms, sampling_ms)
            remaining_ms = clock.ticks_diff(
                next_sample_ms, clock.ticks_ms())
        clock.sleep_ms(remaining_ms)
        next_sample_ms = clock.ticks_add(next_sample_ms, sampling_ms)


def main():
    """Validate config, read the BMP280 periodically, and drive the LED."""
    # These are supplied by the device (config.py is intentionally ignored).
    import config  # pyright: ignore[reportMissingImports]
    from machine import I2C, Pin  # pyright: ignore[reportMissingImports]
    from bmp280 import BMP280, BMP280_CASE_WEATHER

    if config.SENSOR_MODEL != "BMP280":
        raise ValueError("This driver requires SENSOR_MODEL='BMP280'")
    validate_config(
        config.SAMPLING_MS, config.FILTER_WINDOW,
        config.TEMP_MIN_C, config.TEMP_MAX_C,
        config.PRESSURE_MIN_PA, config.PRESSURE_MAX_PA,
        config.ALARM_THRESHOLD_C, config.ALARM_CLEAR_C)
    bus = I2C(config.I2C_ID, scl=Pin(config.I2C_SCL_PIN),
              sda=Pin(config.I2C_SDA_PIN))
    bmp = BMP280(
        bus, addr=config.I2C_ADDRESS, use_case=BMP280_CASE_WEATHER)
    led = Pin(config.LED_PIN, Pin.OUT, value=0)
    print("Sensor: BMP280 chip_id=0x{:02X} address=0x{:02X}".format(
        bmp.chip_id[0], config.I2C_ADDRESS))
    print("M06 sampling_ms={} filter_window={} alarm_threshold_c={} "
          "alarm_clear_c={}".format(
              config.SAMPLING_MS, config.FILTER_WINDOW,
              config.ALARM_THRESHOLD_C, config.ALARM_CLEAR_C))
    run_loop(bmp, led, config)

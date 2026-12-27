"""Temporary alarm thresholds for physical demos; streamed by the PC runner."""
import gc
import time

from events import is_valid_reading, validate_config


def measure_ambient(settings):
    """Average five fresh, valid BMP280 readings in degrees Celsius."""
    from machine import I2C, Pin
    from bmp280 import BMP280, BMP280_CASE_WEATHER

    if settings.SENSOR_MODEL != 'BMP280':
        raise ValueError("Ambient calibration requires SENSOR_MODEL='BMP280'")
    bus = I2C(settings.I2C_ID, scl=Pin(settings.I2C_SCL_PIN),
              sda=Pin(settings.I2C_SDA_PIN))
    sensor = BMP280(bus, addr=settings.I2C_ADDRESS, use_case=BMP280_CASE_WEATHER)
    total = 0.0
    print('ALARM_DEMO calibration=started keep_sensor_untouched=true samples=5')
    for index in range(5):
        temp_c, pressure_pa = sensor.read()
        if not is_valid_reading(temp_c, pressure_pa, settings.TEMP_MIN_C,
                                settings.TEMP_MAX_C, settings.PRESSURE_MIN_PA,
                                settings.PRESSURE_MAX_PA):
            raise ValueError('Invalid real sensor reading during ambient calibration')
        total += temp_c
        if index < 4:
            time.sleep_ms(settings.SAMPLING_MS)
    return total / 5


def run(on_c=None, off_c=None, ambient_offset_c=None, hysteresis_c=0.5,
        max_samples=180, local_only=False):
    """Run normal processing with fixed RAM-only thresholds, then restore settings."""
    import config
    import sensor_loop
    import main
    from machine import Pin

    if type(max_samples) is not int or max_samples <= 0:
        raise ValueError('max_samples must be a positive integer')
    if ambient_offset_c is not None:
        if on_c is not None or off_c is not None:
            raise ValueError('Choose manual thresholds or ambient calibration, not both')
        if (type(ambient_offset_c) not in (int, float)
                or type(hysteresis_c) not in (int, float)
                or not 0 < hysteresis_c < ambient_offset_c < float('inf')):
            raise ValueError('Require finite ambient_offset_c > hysteresis_c > 0 in C')
        # Reject invalid provisioned settings before touching the sensor.
        validate_config(config.SAMPLING_MS, config.FILTER_WINDOW,
                        config.TEMP_MIN_C, config.TEMP_MAX_C,
                        config.PRESSURE_MIN_PA, config.PRESSURE_MAX_PA,
                        config.ALARM_THRESHOLD_C, config.ALARM_CLEAR_C)
        baseline_c = measure_ambient(config)
        on_c = baseline_c + ambient_offset_c
        off_c = on_c - hysteresis_c
        print('ALARM_DEMO baseline_temp_c={:.3f}'.format(baseline_c))
        gc.collect()  # Release the calibration sensor before normal initialization.
    validate_config(config.SAMPLING_MS, config.FILTER_WINDOW,
                    config.TEMP_MIN_C, config.TEMP_MAX_C,
                    config.PRESSURE_MIN_PA, config.PRESSURE_MAX_PA, on_c, off_c)
    previous = (config.ALARM_THRESHOLD_C, config.ALARM_CLEAR_C)
    flags = {name: (hasattr(config, name), getattr(config, name, False))
             for name in ('PUBLISH_ENABLED', 'CHECK_BROKER_AT_BOOT')}
    original_loop = sensor_loop.main

    def bounded_loop(publisher=None):
        return original_loop(max_samples=max_samples, publisher=publisher)

    try:
        config.ALARM_THRESHOLD_C, config.ALARM_CLEAR_C = on_c, off_c
        if local_only:
            for name in flags:
                setattr(config, name, False)
        sensor_loop.main = bounded_loop
        print('ALARM_DEMO temporary=true on_c={:.3f} off_c={:.3f} samples={} local_only={}'.format(
            on_c, off_c, max_samples, int(bool(local_only))))
        main.main()
    finally:
        sensor_loop.main = original_loop
        config.ALARM_THRESHOLD_C, config.ALARM_CLEAR_C = previous
        for name, (existed, value) in flags.items():
            if existed:
                setattr(config, name, value)
            elif hasattr(config, name):
                delattr(config, name)
        Pin(config.LED_PIN, Pin.OUT).value(0)
        print('ALARM_DEMO restored=true on_c={} off_c={}'.format(*previous))

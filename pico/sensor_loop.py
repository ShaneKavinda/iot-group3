"""Real sensor/LED loop with optional publication and M10 scheduled input."""
import gc
import time

from events import SensorProcessor, validate_config, is_valid_reading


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


def _publish_safely(publisher, method_name, *args):
    """Keep telemetry errors from interrupting sensor processing or LED state."""
    try:
        getattr(publisher, method_name)(*args)
    except Exception as error:
        print("M07 publish_callback=failed kind={} error={}".format(
            method_name.replace("publish_", ""),
            str(error).replace("\n", " ").replace("\r", " ")))


def _print_diagnostics(publisher, tick_ms, free_heap_bytes, led_state):
    """M08 device-debug line; private diagnostics, never attacker features."""
    print("M08 diag session_id={} pico_ticks_ms={} free_heap_bytes={} "
          "queued_events={} reconnect_count={} connected={} led_state={}".format(
              getattr(publisher, "session_id", "none"), tick_ms, free_heap_bytes,
              getattr(publisher, "queued_events", 0),
              getattr(publisher, "reconnect_count", 0),
              int(bool(getattr(publisher, "connected", True))), led_state))


def _prepare_slot_heap(publisher, next_slot_ms, sampling_ms, clock, heap):
    """Collect in the previous sample's idle interval, at least half a sample early."""
    lead_ms = clock.ticks_diff(next_slot_ms, clock.ticks_ms())
    collect = getattr(heap, 'collect', None)
    if collect is None or not sampling_ms // 2 <= lead_ms <= sampling_ms:
        return
    before_bytes = heap.mem_free()
    started_ms = clock.ticks_ms()
    collect()
    finished_ms = clock.ticks_ms()
    after_bytes = heap.mem_free()
    print('M16 gc_prepare session_id={} next_slot={} before_bytes={} after_bytes={} '
          'duration_ms={} headroom_ms={}'.format(
              publisher.session_id, publisher.slot + 1, before_bytes, after_bytes,
              clock.ticks_diff(finished_ms, started_ms), clock.ticks_diff(next_slot_ms, finished_ms)))


def _run_due_slot(publisher, next_slot_ms, publish_ms, sampling_ms, latest,
                  fresh, clock, watchdog, heap=None):
    """M16: use the slot that is due, if any; return (next slot in ms, slot due).

    Runs before the sensor read, so a slot starts at the same point whether or
    not this sample raises an alarm. A slot reached more than half a sample late
    is missed instead of sent off schedule or as a burst.
    """
    early_ms = clock.ticks_diff(next_slot_ms, clock.ticks_ms())
    if 0 < early_ms < sampling_ms // 2:
        clock.sleep_ms(early_ms)  # A sleep that ended early must not lose the slot.
    tick_ms = clock.ticks_ms()
    late_ms = clock.ticks_diff(tick_ms, next_slot_ms)
    if late_ms < 0:
        return next_slot_ms, False
    missed = late_ms // publish_ms
    on_time = late_ms % publish_ms <= sampling_ms // 2
    if not on_time:
        missed += 1
    if missed:
        publisher.skip_slots(missed, tick_ms)
    if on_time:
        if watchdog is not None:
            watchdog.feed()  # A reconnect inside the slot can take seconds.
        heap_before_bytes = heap.mem_free() if heap is not None else -1
        call_start_ms = clock.ticks_ms()
        _publish_safely(publisher, "publish_slot", latest, fresh, tick_ms)
        call_end_ms = clock.ticks_ms()
        heap_after_bytes = heap.mem_free() if heap is not None else -1
        print('M16 timing session_id={} slot={} call_start_ticks_ms={} call_end_ticks_ms={} '
              'call_duration_ms={} heap_before_bytes={} heap_after_bytes={}'.format(
                  publisher.session_id, publisher.slot, call_start_ms, call_end_ms,
                  clock.ticks_diff(call_end_ms, call_start_ms), heap_before_bytes, heap_after_bytes))
    slots = missed + int(on_time)
    return clock.ticks_add(next_slot_ms, slots * publish_ms), True


def run_loop(bmp, led, settings, max_samples=None, clock=time, heap=gc,
             publisher=None, publish_ms=None, watchdog=None, workload=None, sync=None):
    """Run sensor processing; optional publisher adds M07 B0 publications.

    watchdog: optional object with feed() (machine.WDT on the Pico), fed once
    per sample and before publishing so a hung loop resets the board (M08).
    """
    sampling_ms = settings.SAMPLING_MS
    if workload is not None and publisher is None:
        raise ValueError('M10 workload requires a publisher/session ID')
    validate_config(
        sampling_ms, settings.FILTER_WINDOW, settings.TEMP_MIN_C,
        settings.TEMP_MAX_C, settings.PRESSURE_MIN_PA,
        settings.PRESSURE_MAX_PA, settings.ALARM_THRESHOLD_C,
        settings.ALARM_CLEAR_C)
    if publisher is not None:
        if publish_ms is None:
            publish_ms = getattr(settings, "PUBLISH_MS", 5000)
        if type(publish_ms) is not int or publish_ms <= 0:
            raise ValueError("PUBLISH_MS must be a positive integer in ms")
    fixed_rate = getattr(publisher, "fixed_rate", False) is True
    if fixed_rate and publish_ms % sampling_ms:
        raise ValueError("Fixed-rate modes need PUBLISH_MS as a multiple of SAMPLING_MS")
    processor = SensorProcessor(
        settings.TEMP_MIN_C, settings.TEMP_MAX_C,
        settings.PRESSURE_MIN_PA, settings.PRESSURE_MAX_PA,
        settings.ALARM_THRESHOLD_C, settings.ALARM_CLEAR_C,
        settings.FILTER_WINDOW)

    previous_ms = clock.ticks_ms()
    elapsed_ms = 0
    next_sample_ms = clock.ticks_add(previous_ms, sampling_ms)
    next_publish_ms = (clock.ticks_add(previous_ms, publish_ms)
                       if publisher is not None else None)
    sample_count = 0
    sensor_errors = 0
    measurement_ready = False
    latest, fresh = None, False  # Newest valid result, and whether it is the last one.
    led.value(0)
    while max_samples is None or sample_count < max_samples:
        if sync is not None:
            sync.service()
        if watchdog is not None:
            watchdog.feed()
        slot_due = False
        if fixed_rate:
            next_publish_ms, slot_due = _run_due_slot(
                publisher, next_publish_ms, publish_ms, sampling_ms, latest,
                fresh, clock, watchdog, heap=heap)
            if watchdog is not None:
                watchdog.feed()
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
            input_temp_c = raw_temp_c
            if workload is not None and is_valid_reading(
                    raw_temp_c, raw_pressure_pa, settings.TEMP_MIN_C, settings.TEMP_MAX_C,
                    settings.PRESSURE_MIN_PA, settings.PRESSURE_MAX_PA):
                input_temp_c = workload.input(raw_temp_c, raw_pressure_pa)
            result = processor.process(input_temp_c, raw_pressure_pa)
            if workload is not None:
                result['input_temp_c'] = input_temp_c
                result['raw_temp_c'] = raw_temp_c
            if result["valid"] and not measurement_ready:
                print("measurement_status=ready first_valid_sample=true")
                measurement_ready = True

        led_state = 1 if result["alarm"] else 0
        led.value(led_state)
        if workload is not None and result['changed']:
            # Timestamp the LED transition before USB log writes can block.
            event_id = '{}-e{:06d}'.format(publisher.session_id, publisher.event_sequence + 1)
            workload.transition(result, event_id)
        tick_ms = clock.ticks_ms()
        # Successive differences stay unambiguous across many tick wraps,
        # provided consecutive samples remain less than half a period apart.
        elapsed_ms += clock.ticks_diff(tick_ms, previous_ms)
        previous_ms = tick_ms
        elapsed_s = elapsed_ms / 1000.0
        _print_sample(
            elapsed_s, tick_ms, result, led_state, heap.mem_free(),
            processor.invalid_count, sensor_errors, error)
        if workload is not None:
            workload.sample(result, tick_ms)
        if result["changed"]:
            transition = "activated" if result["alarm"] else "cleared"
            print(
                "alarm_transition={} elapsed_s={:.3f} "
                "processed_temp_c={} alarm={} led_state={}".format(
                    transition, elapsed_s,
                    _format_measurement(result["proc_temp_c"]),
                    str(result["alarm"]).lower(), led_state))
        sample_count += 1

        if fixed_rate:
            fresh = result["valid"]
            if fresh:
                latest = result
            if result["changed"]:
                _publish_safely(publisher, "publish_alarm", result)  # Only queues it.
            if slot_due:
                _print_diagnostics(publisher, clock.ticks_ms(), heap.mem_free(),
                                   led_state)
        elif publisher is not None:
            now_ms = clock.ticks_ms()
            periodic_due = clock.ticks_diff(now_ms, next_publish_ms) >= 0
            while clock.ticks_diff(now_ms, next_publish_ms) >= 0:
                next_publish_ms = clock.ticks_add(next_publish_ms, publish_ms)
            if watchdog is not None:
                watchdog.feed()  # A reconnect inside publish can take seconds.
            if result["valid"] and result["changed"]:
                _publish_safely(publisher, "publish_alarm", result)
            if result["valid"] and periodic_due:
                if watchdog is not None:
                    watchdog.feed()  # Alarm and telemetry may each reconnect.
                _publish_safely(publisher, "publish_telemetry", result)
            if periodic_due:
                _print_diagnostics(publisher, clock.ticks_ms(), heap.mem_free(),
                                   led_state)

        if fixed_rate:
            _prepare_slot_heap(publisher, next_publish_ms, sampling_ms, clock, heap)
        remaining_ms = clock.ticks_diff(next_sample_ms, clock.ticks_ms())
        while remaining_ms <= 0:
            next_sample_ms = clock.ticks_add(next_sample_ms, sampling_ms)
            remaining_ms = clock.ticks_diff(
                next_sample_ms, clock.ticks_ms())
        if sync is None:
            clock.sleep_ms(remaining_ms)
        else:
            while remaining_ms > 0:
                sync.service()
                clock.sleep_ms(min(10, remaining_ms))
                remaining_ms = clock.ticks_diff(next_sample_ms, clock.ticks_ms())
        next_sample_ms = clock.ticks_add(next_sample_ms, sampling_ms)


def main(max_samples=None, publisher=None):
    """Validate config, read the BMP280, drive the LED, and optionally publish."""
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
    watchdog_ms = getattr(config, "WATCHDOG_MS", None)
    if watchdog_ms is not None:
        if type(watchdog_ms) is not int or not 1 <= watchdog_ms <= 8388:
            raise ValueError("WATCHDOG_MS must be an integer from 1 to 8388 ms")
        if config.SAMPLING_MS >= watchdog_ms:
            raise ValueError("SAMPLING_MS must be less than WATCHDOG_MS")
        if publisher is not None and watchdog_ms <= 5000:
            raise ValueError("WATCHDOG_MS must exceed the 5000 ms reconnect timeout")
    if publisher is not None:
        publish_ms = getattr(config, "PUBLISH_MS", None)
        if type(publish_ms) is not int or publish_ms <= 0:
            raise ValueError("PUBLISH_MS must be a positive integer in ms")
    led = Pin(config.LED_PIN, Pin.OUT, value=0)
    try:
        bus = I2C(config.I2C_ID, scl=Pin(config.I2C_SCL_PIN),
                  sda=Pin(config.I2C_SDA_PIN))
        bmp = BMP280(
            bus, addr=config.I2C_ADDRESS, use_case=BMP280_CASE_WEATHER)
    except Exception:
        print("sensor_init=failed calibration_status=not_confirmed "
              "measurement_status=not_started")
        raise
    print("Sensor: BMP280 chip_id=0x{:02X} address=0x{:02X}".format(
        bmp.chip_id[0], config.I2C_ADDRESS))
    print("sensor_init=ok calibration_status=loaded "
          "calibration_check=p1_nonzero "
          "measurement_status=awaiting_first_valid_sample")
    print("M06 sampling_ms={} filter_window={} alarm_threshold_c={} "
          "alarm_clear_c={}".format(
              config.SAMPLING_MS, config.FILTER_WINDOW,
              config.ALARM_THRESHOLD_C, config.ALARM_CLEAR_C))
    options = {"max_samples": max_samples}
    schedule_file = getattr(config, 'EXPERIMENT_SCHEDULE_FILE', None)
    if schedule_file:
        import json
        import hashlib
        import binascii
        from experiment_workload import Workload, UsbSync
        if publisher is None:
            raise ValueError('M10 scheduled mode requires a publisher/session ID')
        with open(schedule_file, 'rb') as source:
            data = source.read()
        digest = binascii.hexlify(hashlib.sha256(data).digest()).decode()
        if digest != config.EXPERIMENT_SCHEDULE_SHA256:
            raise ValueError('M10 schedule hash mismatch')
        document = json.loads(data)
        if (document.get('profile') in ('m16-stress-v1', 'm16-stress-v2')
                and getattr(config, 'DEFENSE_MODE', 'B0') != 'D2'):
            raise ValueError('M16 stress input is permitted only with D2')
        if (document['on_c'] != config.ALARM_THRESHOLD_C or document['off_c'] != config.ALARM_CLEAR_C
                or document['filter_window'] != config.FILTER_WINDOW
                or document['sampling_ms'] != config.SAMPLING_MS
                or not config.TEMP_MIN_C <= document['low_c'] < document['high_c'] <= config.TEMP_MAX_C):
            raise ValueError('M10 schedule/config mismatch')
        options['workload'] = Workload(document, time, publisher.session_id, digest)
        options['sync'] = UsbSync(options['workload'])
    if publisher is not None:
        options["publisher"] = publisher
        options["publish_ms"] = publish_ms
    if watchdog_ms is not None:  # M08 opt-in; off keeps the M06/M07 call unchanged.
        from machine import WDT  # pyright: ignore[reportMissingImports]
        options["watchdog"] = WDT(timeout=watchdog_ms)  # RP2040 maximum is about 8388 ms.
        print("M08 watchdog=enabled timeout_ms={}".format(watchdog_ms))
    run_loop(bmp, led, config, **options)

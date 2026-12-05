"""Pure range-checking, filtering, and alarm logic for M06."""


def _is_finite_number(value):
    return (type(value) in (int, float) and value == value
            and value != float("inf") and value != float("-inf"))


def validate_config(sampling_ms, filter_window, temp_min_c, temp_max_c,
                    pressure_min_pa, pressure_max_pa,
                    alarm_threshold_c, alarm_clear_c):
    """Raise ValueError when the sensor-processing settings are invalid."""
    if type(sampling_ms) is not int or sampling_ms <= 0:
        raise ValueError("SAMPLING_MS must be a positive integer in ms")
    if (type(filter_window) is not int
            or not (filter_window == 1 or 3 <= filter_window <= 5)):
        raise ValueError("FILTER_WINDOW must be 1 (off) or an integer from 3 to 5")

    limits = (temp_min_c, temp_max_c, pressure_min_pa, pressure_max_pa,
              alarm_threshold_c, alarm_clear_c)
    for value in limits:
        if not _is_finite_number(value):
            raise ValueError("range limits and alarm thresholds must be finite numbers")

    if not temp_min_c < temp_max_c:
        raise ValueError("temperature range must be increasing in degC")
    if not pressure_min_pa < pressure_max_pa:
        raise ValueError("pressure range must be increasing in Pa")
    if not (temp_min_c <= alarm_clear_c < alarm_threshold_c <= temp_max_c):
        raise ValueError(
            "alarm thresholds must satisfy TEMP_MIN_C <= ALARM_CLEAR_C "
            "< ALARM_THRESHOLD_C <= TEMP_MAX_C")


def is_valid_reading(temp_c, pressure_pa, temp_min_c, temp_max_c,
                     pressure_min_pa, pressure_max_pa):
    """Return whether a temperature/pressure pair is finite and in range."""
    for value in (temp_c, pressure_pa):
        if not _is_finite_number(value):
            return False
    return (temp_min_c <= temp_c <= temp_max_c
            and pressure_min_pa <= pressure_pa <= pressure_max_pa)


class MovingAverage:
    """Moving average with partial-window warm-up."""

    def __init__(self, window):
        if type(window) is not int or window < 1:
            raise ValueError("filter window must be a positive integer")
        self.window = window
        self.values = []
        self.total = 0.0

    def add(self, value):
        self.values.append(value)
        self.total += value
        if len(self.values) > self.window:
            self.total -= self.values.pop(0)
        return self.total / len(self.values)


class AlarmDetector:
    """Threshold detector with hysteresis; update returns state and change."""

    def __init__(self, threshold_c, clear_c):
        if (not _is_finite_number(threshold_c)
            or not _is_finite_number(clear_c)
                or not clear_c < threshold_c):
            raise ValueError("alarm clear temperature must be below threshold in degC")
        self.threshold_c = threshold_c
        self.clear_c = clear_c
        self.alarm = False

    def update(self, temp_c):
        previous = self.alarm
        if not self.alarm and temp_c > self.threshold_c:
            self.alarm = True
        elif self.alarm and temp_c < self.clear_c:
            self.alarm = False
        return self.alarm, self.alarm != previous


class SensorProcessor:
    """Reject invalid pairs before filtering or alarm evaluation."""

    def __init__(self, temp_min_c, temp_max_c, pressure_min_pa,
                 pressure_max_pa, alarm_threshold_c, alarm_clear_c,
                 filter_window):
        validate_config(
            1, filter_window, temp_min_c, temp_max_c, pressure_min_pa,
            pressure_max_pa, alarm_threshold_c, alarm_clear_c)
        self.temp_min_c = temp_min_c
        self.temp_max_c = temp_max_c
        self.pressure_min_pa = pressure_min_pa
        self.pressure_max_pa = pressure_max_pa
        self.temp_filter = MovingAverage(filter_window)
        self.pressure_filter = MovingAverage(filter_window)
        self.alarm_detector = AlarmDetector(alarm_threshold_c, alarm_clear_c)
        self.invalid_count = 0

    def process(self, temp_c, pressure_pa):
        valid = is_valid_reading(
            temp_c, pressure_pa, self.temp_min_c, self.temp_max_c,
            self.pressure_min_pa, self.pressure_max_pa)
        if not valid:
            self.invalid_count += 1
            return {
                "valid": False, "raw_temp_c": temp_c,
                "raw_pressure_pa": pressure_pa,
                "proc_temp_c": None, "proc_pressure_pa": None,
                "alarm": self.alarm_detector.alarm, "changed": False,
            }

        proc_temp_c = self.temp_filter.add(temp_c)
        proc_pressure_pa = self.pressure_filter.add(pressure_pa)
        alarm, changed = self.alarm_detector.update(proc_temp_c)
        return {
            "valid": True, "raw_temp_c": temp_c,
            "raw_pressure_pa": pressure_pa,
            "proc_temp_c": proc_temp_c,
            "proc_pressure_pa": proc_pressure_pa,
            "alarm": alarm, "changed": changed,
        }

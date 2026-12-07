# M06 Checklist — Implement Sensor Processing and LED Alarms

**Source:** [M06 in the milestone tracker](implementation_milestones.md) and [implementation plan](iot_inference_defense_implementation_plan.md) (§5.1 and §9).
**Scope:** Pico W MicroPython sensor processing only; MQTT/TLS/networking remain M07.
**Status:** M06 complete: implementation, expanded host verification, and the
real sensor/LED alarm cycle passed. Evidence and validation limits are recorded
in sections 4 and 5.

## 1. Configuration and deployment

M06 runs local sensor processing. `CHECK_BROKER_AT_BOOT = False` keeps M06
testing offline; if explicitly enabled later, `main.py` checks Wi-Fi and TCP
broker reachability, then continues with the local loop if the broker is
unreachable. This is only a reachability check—not MQTT/TLS communication.
Keep the existing M02 wiring: BMP280 on I2C0, SDA GP0, SCL GP1, address
`0x76` (confirm against the [hardware record](m02_hardware_record.md)).

1. Copy `pico/config.example.py` to the ignored `pico/config.py`. Preserve the
	existing sensor fields using the verified M02 values (`SENSOR_MODEL`,
	`I2C_ID`, `I2C_ADDRESS`, `I2C_SDA_PIN`, and `I2C_SCL_PIN`). Set the M06
	fields below for the desired bench run; never commit the local config.

	| Setting | Example | Meaning |
	|---|---:|---|
	| `SAMPLING_MS` | `1000` | Sampling interval in milliseconds |
	| `FILTER_WINDOW` | `3` | Samples; choose `1` (off) or `3`–`5` (moving average) |
	| `TEMP_MIN_C`, `TEMP_MAX_C` | `-40.0`, `85.0` | Inclusive temperature bounds in °C |
	| `PRESSURE_MIN_PA`, `PRESSURE_MAX_PA` | `30000.0`, `110000.0` | Inclusive pressure bounds in Pa |
	| `ALARM_THRESHOLD_C` | `30.0` | Alarm activates only above this °C value |
	| `ALARM_CLEAR_C` | `28.0` | Alarm clears only below this °C value; must be lower than threshold |
	| `LED_PIN` | `"LED"` | Pico W on-board LED board pin name |
	| `CHECK_BROKER_AT_BOOT` | `False` | Leave off for M06; optional boot connectivity check for M07 |

	Invalid intervals, windows, ranges, or threshold ordering are rejected
	before I2C/LED startup. Require
	`TEMP_MIN_C < ALARM_CLEAR_C < ALARM_THRESHOLD_C < TEMP_MAX_C` so both
	transitions are reachable with valid readings. Adjust the alarm temperatures
	for the bench and
	sensor environment; the example values are not hardware-validated.

2. Connect the Pico W and identify its serial port (`COM8` below is the port
	recorded for M02; replace it if `mpremote devs` reports another one).
	From the repository root, copy these files to the Pico filesystem root:

	```text
	mpremote connect COM8 cp pico/config.py :config.py
	mpremote connect COM8 cp pico/bmp280.py :bmp280.py
	mpremote connect COM8 cp pico/events.py :events.py
	mpremote connect COM8 cp pico/sensor_loop.py :sensor_loop.py
	mpremote connect COM8 cp pico/main.py :main.py
	```

3. Start the continuous M06 loop:

	```text
	mpremote connect COM8 exec "import main; main.main()"
	```

	Interrupt the running command with Ctrl+C to stop. Startup validates
	configuration, initializes the BMP280 and sets the LED output low. The
	LED then follows the alarm state; it is not driven by raw sensor values.

	For a bounded bench run, use
	`mpremote connect COM8 exec "import sensor_loop; sensor_loop.main(max_samples=10)"`.
	The default remains continuous. Startup reports calibration loading and the
	driver's nonzero-P1 check; `measurement_status=ready` is reported only after
	the first valid reading. Initialization failures are reported and raised.

The original API usage was checked against the pinned
[MicroPython v1.26.1 `machine.Pin` reference](https://github.com/micropython/micropython/blob/v1.26.1/docs/library/machine.Pin.rst),
[Pico W board pin map](https://github.com/micropython/micropython/blob/v1.26.1/ports/rp2/boards/RPI_PICO_W/pins.csv)
(`LED` maps to `EXT_GPIO0`), and
[time reference](https://github.com/micropython/micropython/blob/v1.26.1/docs/library/time.rst)
(`ticks_ms`, `ticks_add`, and `ticks_diff`).
The current v1.29.0 bench uses the same timing API, checked against the
[v1.29.0 time reference](https://docs.micropython.org/en/v1.29.0/library/time.html).
Elapsed milliseconds accumulate successive tick differences across wraps;
consecutive samples must remain less than half the firmware's tick period
apart, as required by `ticks_diff`. Long blocking pauses beyond that limit are
not supported.

Each sample prints one line with `elapsed_s`, raw and processed temperatures
(`*_c`, °C), raw and processed pressure (`*_pa`, Pa), `valid`, `alarm`,
`led`, `led_state`, `pico_ticks_ms`, `free_heap_bytes`, and invalid/read-error
counters. Invalid sensor pairs are counted and excluded from both filters and
alarm evaluation. A BMP280 read exception prints an error with `n/a` readings
and the loop proceeds to the next scheduled sample. Alarm activation and clear
each produce an additional `alarm_transition` line.

## 2. Simulation checks

Run the host-only tests from the repository root:

```text
.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

These are **simulated/host tests only**. They exercise range rejection,
filter warm-up, hysteresis, invalid configuration, wraparound scheduling,
logging, integrated LED activation/clearing, recovery after simulated read
failures, invalid data while alarming, and device startup with mocked hardware.
They do not access a Pico W or establish sensor/LED behavior on physical
hardware.

## 3. Hardware checklist

- [x] Confirm the Pico W, BMP280 identity/address, and configured I2C wiring
	against `docs/m02_hardware_record.md`; record the current firmware difference
	in section 5 (the wiring was not independently re-photographed).
- [x] Create the private `pico/config.py`, verify all configured bounds and
	`TEMP_MIN_C < ALARM_CLEAR_C < ALARM_THRESHOLD_C < TEMP_MAX_C`, and copy
	the five M06/M02 files above
	to the device filesystem root.
- [x] Run the bounded `sensor_loop.main(max_samples=...)` bench entry point and
	verify the sample log reports units, validity,
	processed readings, `free_heap_bytes`, and `led_state` over multiple samples.
- [x] Safely raise the measured temperature above `ALARM_THRESHOLD_C`; verify
	an activation log and on-board LED ON, then cool below `ALARM_CLEAR_C` and
	verify a clear log and LED OFF.
- [x] Inject an out-of-range pair and read exception in software on the Pico;
	verify rejection and successful subsequent real readings. This does not
	constitute physical sensor-disconnection testing (see section 5).

See section 5 for the current physical run and its limits.

## 4. Implementation review and follow-up checklist (2026-12-07)

Reviewed against M06 in the milestone tracker and implementation plan section
5.1. MQTT publishing, TLS, reconnects, and subscriber integration remain M07
or later; they are not missing M06 features.

### Already implemented

- [x] Configurable sampling and offline startup through `pico/main.py`.
- [x] Finite-number and inclusive range checks for temperature (degrees Celsius)
  and pressure (Pa); invalid pairs leave filters and alarm state unchanged.
- [x] Optional moving averages (`FILTER_WINDOW=1` or `3`-`5`), including
  partial-window warm-up for both measurements.
- [x] Alarm activation above the processed-temperature threshold and clearing
  below the clear threshold, retaining state at equality and between thresholds.
- [x] LED follows alarm state; raw/processed readings, units, validity, heap,
  error counters, and alarm transitions are logged.
- [x] Sensor read exceptions are logged without terminating the sampling loop;
  sensor identity and nonzero pressure calibration are checked by the driver.

### Completed implementation follow-ups

- [x] **Reject unreachable alarm settings** in `pico/events.py::validate_config`.
  Both alarm thresholds must lie strictly inside the valid temperature range;
  configuration instructions and the example now document this requirement.
- [x] **Keep elapsed-time logging monotonic during long runs** in
  `pico/sensor_loop.py::run_loop` by accumulating successive wrap-safe tick
  differences. Regression coverage uses 40 samples over three fake-clock wraps.
- [x] **Report calibration/measurement startup status** in
  `pico/sensor_loop.py::main`. Successful initialization reports calibration
  loading and the existing driver's nonzero-P1 check, then waits for the first
  valid sample before reporting measurement readiness. I2C/sensor initialization
  failure is reported without a success claim and the exception is raised.
  LED initialization to OFF precedes I2C/sensor startup after config validation.

### Completed host verification

- [x] Reject alarm thresholds at/outside valid-temperature bounds, and verify
  valid endpoint readings can activate and clear an allowed configuration.
- [x] Verify elapsed seconds remain correct beyond half a tick period and
  across multiple complete wraps, without changing sample timing.
- [x] Exercise integrated filtered alarm activation, holding, clearing, LED
  outputs and both transition logs.
- [x] Exercise read failures and invalid pairs before/after alarm activation,
  followed by successful reads. Verify filter outputs, retained alarm/LED,
  counters, sample timing, and readiness only after the first valid reading.
- [x] Mock I2C/Pin/BMP280 startup to verify config rejection before hardware
  initialization, LED OFF, bounded run forwarding, accurate calibration status,
  and I2C/sensor failure reporting without running the loop.

### Completed hardware evidence and milestone closure

- [x] Complete section 3 on the physical Pico W with the private configuration
  and deployed source matching this repository. All five deployed files have
  matching SHA-256 hashes, including the private configuration.
- [x] Save an annotated serial log and user LED observations showing real
  readings activating and clearing the alarm, with matching LED states. Record
  firmware, source revision, non-secret processing settings, and evidence
  location; record any fault-injection checks performed or left untested.
- [x] Update the M06 owner/evidence and task checkboxes in
  `docs/implementation_milestones.md` to reflect verified work. Mark the
  milestone complete only after real activation/clearing and LED evidence meet
  its stated done condition.

**Implementation verification:** Full discovery using `.venv/Scripts/python.exe`
ran 50 tests: 46 passed and four opt-in simulation/live-broker tests were skipped.
Syntax checks passed for all seven reviewed Python files. The earlier review's
missing `paho.mqtt` dependency affected the system Python; the repository virtual
environment has the dependency and the full default suite passes there.
Elapsed-time wrap tests and read-failure tests are simulations; they do not imply
physical clock-wrap or sensor-disconnection testing.

## 5. Physical validation record (2026-12-07)

Private evidence directory: `data/m06_validation_20261207/` (gitignored; contains
serial logs, source revision/diff, hashes, host-test output, and a private config
backup). Do not publish the private configuration or credentials.

- Device: Raspberry Pi Pico W on COM8, USB serial `E663A837CB856B21`.
- Firmware reported by the running device: `MicroPython v1.29.0-dirty on
  2026-12-07`, GNU 13.2.1 MinSizeRel. This differs from the historical M02
  v1.26.1 record; no official-release firmware hash equivalence is claimed.
- Sensor: BMP280 ID `0x58`, address `0x76`, I2C0 SDA GP0 / SCL GP1 from the
  existing private configuration. No wiring change was made.
- Baseline: five real samples, about `21.38 C` and `99778 Pa`; valid readings,
  calibration/startup reports, heap fields and LED OFF were logged in
  `baseline.txt`.
- Real alarm run: `SAMPLING_MS=1000`, `FILTER_WINDOW=3`, valid ranges
  `[-40, 85] C` and `[30000, 110000] Pa`. Temporary in-memory alarm settings:
  ON above `22.5 C`, clear below `22.0 C`; the private config retains defaults
  `30.0 C` / `28.0 C`. See `real_alarm_cycle.txt`.
- Real warming activated the alarm at `7.011 s`, processed `22.56 C`, logged
  `led_state=1`. Cooling cleared the alarm at `125.012 s`, processed `21.99 C`,
  logged `led_state=0`. The user independently confirmed the physical LED
  turned ON and subsequently OFF. Thresholds stayed fixed throughout this run.

- Full real alarm run: 240 valid samples across four minutes; no invalid pairs
  or sensor read errors. All elapsed sample gaps were between `0.9` and `1.1 s`.
  The run ended with alarm inactive and LED OFF. This does not claim the
  ten-minute telemetry/subscriber gate required by later milestones.
- On-device software fault injection: `run_fault_checks.py` produced a valid
  real reading, an injected `86 C` pair, an injected `OSError`, then a valid
  real reading. `injected_faults.txt` shows invalid pairs and errors excluded
  from filtering, counters `invalid_count=1` / `sensor_errors=1`, and recovery.
  The script reset the LED OFF on exit. No sensor was physically disconnected.
- `device_hashes.txt` matches `host_hashes.json` for `config.py`, `bmp280.py`,
  `events.py`, `sensor_loop.py`, and `main.py`. `source_revision.txt` plus
  `source_diff.patch` identify the uncommitted source tested.
- `device_environment.txt` confirms the persisted default thresholds remain
  `30.0 C` / `28.0 C` and LED state is OFF after validation. The firmware's
  reported tick maximum is `1073741823 ms`; physical tick wrap was not tested.
- `validation_summary.json` records automated log/hash assertions and the
  user's two independent physical LED confirmations. No video was recorded.

M06's done condition is met by the real activation/clearing log and physical
LED observations. Physical disconnection, official firmware-image equivalence,
and long-duration clock wrap remain explicitly unverified; they are not claimed
by the host simulations or this four-minute hardware run.

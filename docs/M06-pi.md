# M06 Checklist — Implement Sensor Processing and LED Alarms

**Source:** [M06 in the milestone tracker](implementation_milestones.md) and [implementation plan](iot_inference_defense_implementation_plan.md) (§5.1 and §9).
**Scope:** Pico W MicroPython sensor processing only; MQTT/TLS/networking remain M07.
**Status:** Host implementation and tests pass; no M06 hardware validation is claimed.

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
	before I2C/LED startup. Adjust the alarm temperatures for the bench and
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

The API usage was checked against the pinned
[MicroPython v1.26.1 `machine.Pin` reference](https://github.com/micropython/micropython/blob/v1.26.1/docs/library/machine.Pin.rst),
[Pico W board pin map](https://github.com/micropython/micropython/blob/v1.26.1/ports/rp2/boards/RPI_PICO_W/pins.csv)
(`LED` maps to `EXT_GPIO0`), and
[time reference](https://github.com/micropython/micropython/blob/v1.26.1/docs/library/time.rst)
(`ticks_ms`, `ticks_add`, and `ticks_diff`).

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
python -B -m unittest discover -s tests -v
```

These are **simulated/host tests only**. They exercise range rejection,
filter warm-up, hysteresis, invalid configuration, wraparound scheduling,
logging, LED state transitions, and recovery after a simulated read failure.
They do not access a Pico W or establish sensor/LED behavior on physical
hardware.

## 3. Hardware checklist

- [ ] Confirm the Pico W, firmware version, BMP280 identity/address, and I2C
	wiring match `docs/m02_hardware_record.md`.
- [ ] Create the private `pico/config.py`, verify all configured bounds and
	`ALARM_CLEAR_C < ALARM_THRESHOLD_C`, and copy the five M06/M02 files above
	to the device filesystem root.
- [ ] Run `main.main()` and verify the sample log reports units, validity,
	processed readings, `free_heap_bytes`, and `led_state` over multiple samples.
- [ ] Safely raise the measured temperature above `ALARM_THRESHOLD_C`; verify
	an activation log and on-board LED ON, then cool below `ALARM_CLEAR_C` and
	verify a clear log and LED OFF.
- [ ] If practical, inject/observe an out-of-range reading or sensor read
	failure; verify it is not filtered or alarm-evaluated and sampling continues.

No Pico W M06 hardware run has been performed or claimed in this document.

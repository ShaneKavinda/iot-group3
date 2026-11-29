# M02 Hardware/Wiring Record

Physical hardware and wiring record for the sensor-read milestone (M02).

Conventions:
- **Verified** = observed on the actual hardware (e.g. from the bus scan, the
  working test flash, or the sensor log).
- **To confirm** = not yet observed on this bench; fill in before the record
  is considered complete. Do not rely on these values until they are set.

## 1. Board

| Item | Value | Status |
|---|---|---|
| Board | Raspberry Pi Pico W (RP2040, wireless) | Verified (checked in M02 checklist) |
| Serial port (USB-serial) | `COM8` | Verified |
| MicroPython firmware version | MicroPython v1.26.1 (build 2025-09-11) | Verified — `sys.version` → `3.4.0; MicroPython v1.26.1 on 2025-09-11` |

## 2. Sensor

| Item | Value | Status |
|---|---|---|
| Sensor model | BMP280 | Verified — a BMP280 driver was used and its chip-ID check (register 0xD0 = 0x58) passed on the real board; a BME280 would not pass that check |
| Measured quantities | Temperature, pressure | Verified — readings produced for both |
| Operating voltage | — (module is typically 3.3 V) | **To confirm** against the module datasheet/label |
| I2C address actually observed | `0x76` | Verified — bus scan output: `I2C devices found: ['0x76']` |
| SADR (address-select) pin | — (0x76 corresponds to SADR pulled low / tied to GND) | **To confirm** — record the actual pull level and resistor value (e.g. 10 kΩ to GND) |

## 3. Wiring table

| Pico W pin | Sensor pin | Notes |
|---|---|---|
| GPIO0 | SDA | Verified — working example uses `I2C(0, scl=Pin(1), sda=Pin(0))` |
| GPIO1 | SCL | Verified — working example uses `I2C(0, scl=Pin(1), sda=Pin(0))` |
| 3V3 | VCC | **To confirm** — expected; not yet verified on this bench |
| GND | GND | **To confirm** — expected; not yet verified on this bench |
| — | SADR | **To confirm** — must have a defined level (not floating); record pull level and resistor |

> Discrepancy note: the narrative note in `docs/M02-pi.md` (section 1) says
> "SDA/SCL wired to GPIO1 and GPIO2 respectively", but the verified working
> example in the same section uses SDA→GPIO0 and SCL→GPIO1. This record
> follows the code (the verified working flash); the physical wiring should
> be checked against the note and the discrepancy resolved.

## 4. Physical wiring

- Photo: — **To confirm** (add photo of the breadboard/wiring or a note).

## 5. Sample readings (from `data/m02_sensor_log.txt`)

Units: temperature in °C, pressure in Pa (project convention, see
`docs/iot_inference_defense_implementation_plan.md` §5.1).

| Elapsed (s) | T (°C) | P (Pa) |
|---|---|---|
| 0.00 | 23.60 | 102565.69 |
| 1.00 | 23.60 | 102566.51 |
| 2.00 | 23.59 | 102564.69 |
| 3.00 | 23.59 | 102564.88 |
| 4.00 | 23.59 | 102565.54 |

Plausibility: temperature ≈ 23.6 °C (within the expected ~15–35 °C indoor
range); pressure ≈ 102565 Pa ≈ 1025.7 hPa (within the expected ~95000–110000 Pa
indoor range). Readings are stable across samples (10 samples, drift ~0.01 °C
/ ~2.3 Pa).

## 6. Open items (blockers/decisions to record in `docs/implementation_milestones.md`)

1. Record the actual serial port used for `mpremote` / `mpremote exec`.
2. Record the actual firmware version (see `docs/toolchain.md`).
3. Confirm VCC voltage against the module datasheet and the physical wiring.
4. Record the SADR pull level and resistor value.
5. Resolve the GPIO1/GPIO2 vs GPIO0/GPIO1 wiring discrepancy noted above.
6. Add a photo or written note of the physical wiring.

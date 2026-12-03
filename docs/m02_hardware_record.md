# M02 Hardware/Wiring Record

Physical hardware and wiring record for the sensor-read milestone (M02).

**Review status:** Live validation passed on 2026-11-29 using corrected source
on COM8. Host/device hashes match; ten live readings, conversion lifecycle,
MicroPython reference compensation and the official firmware program hash
all passed. Historical observations below remain separate from this new run.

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
| Sensor model | BMP280 | Verified live: register 0xD0 = 0x58 and corrected constructor/calibration access passed |
| Measured quantities | Temperature, pressure | Verified live: ten fresh, compensated pairs, with units |
| Operating voltage | 3.3 V (module VCC tied to the Pico W 3V3 rail) | Verified — wiring photo: VCC → 3V3 |
| I2C address actually observed | `0x76` | Verified — bus scan output: `I2C devices found: ['0x76']` |
| SDO/SADR (address-select) pin | External terminal unconnected; breakout pull circuitry unknown | Unconnected terminal observed in photo; verify a defined electrical level rather than infer it from scan output |

## 3. Wiring table

| Pico W signal | Physical header pin number | Sensor pin | Notes |
|---|---|---|---|
| GPIO0 (GP0) | 1 | SDA | Verified — working example uses `I2C(0, scl=Pin(1), sda=Pin(0))` |
| GPIO1 (GP1) | 2 | SCL | Verified — working example uses `I2C(0, scl=Pin(1), sda=Pin(0))` |
| 3V3(OUT) | 36 | VCC | Verified — wiring photo |
| GND | Exact bench pin to confirm; GND pins are 3, 8, 13, 18, 23, 28, 38 | GND | Ground connection verified in wiring photo; exact header position not established by this record |
| — | — | SADR | Verified — not connected on the bench (no external pull); `0x76` observed consistently |

Header numbering follows the [official Raspberry Pi Pico W pinout](https://datasheets.raspberrypi.com/picow/PicoW-A4-Pinout.pdf).
Viewed from the component side with the USB connector at the top, pin 1 is
at the top left and pin 40 at the top right. MicroPython `Pin(0)` and `Pin(1)`
refer to GPIO numbers, not physical header pin numbers.

GPIO0/GPIO1 correspond to physical header pins 1/2. Both the code and checklist
now use SDA→GPIO0, SCL→GPIO1, with hardware bus `I2C_ID=0` and sensor address
`I2C_ADDRESS=0x76`. These are separate configuration values.

## 4. Physical wiring

- Photo: [wiring photo](m02_wiring.jpeg).

## 5. Sample readings (from `data/m02_sensor_log.txt`)

**Historical, unverified source:** retain these numbers as prior observations,
not evidence that the corrected source has run. Do not overwrite the old log.
Use `data/m02_sensor_log_corrected.txt` for the next run and record its private
team-accessible evidence location, host/device hashes and Git revision/diff.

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

The functional/software/firmware checks below are complete. SDO/SADR pull
circuitry remains a hardware documentation follow-up: the terminal is visibly
unconnected, and the address observed live is 0x76. Serial tests cannot measure
the pull resistor or establish its circuit topology. Do not call that verified.

## 7. Corrected-source live validation — 2026-11-29

Evidence directory (local, gitignored): `data/m02_validation_ecf5787c/`.
The original `data/m02_sensor_log.txt` was preserved. The new log is
[m02_sensor_log_corrected.txt](../data/m02_sensor_log_corrected.txt).
The owner must share the private evidence bundle separately for reproduction
from a fresh checkout; it includes a credential-bearing device config backup.

| Check | Observed result |
|---|---|
| Device / port | Raspberry Pi Pico W with RP2040, `COM8` |
| Firmware | MicroPython v1.26.1 on 2025-09-11; `_build='RPI_PICO_W'` |
| Sensor / bus | BMP280, ID `0x58`, address `0x76`, I2C0 SDA GP0 / SCL GP1 |
| Calibration read | 24 bytes from `0x88`; `P1=38032`, signed coefficients decoded |
| Driver | `m02-fresh-read-v1`; deployed bytes round-trip verified against host |
| Live log | 10 pairs at 1.00 s intervals; 21.87–21.89 °C; 102545.30–102554.84 Pa; no errors/INVALID |
| Forced-mode instrumentation | 3 reads → 3 triggers and 3 six-byte bursts; mode returned to sleep after each conversion |
| Reference math on MicroPython | 25.08 °C / 100653.25 Pa, assertions passed using reference coefficients in object RAM |
| Host regression suite | 10 tests passed |
| Firmware artifact / device | Official UF2 validated block-by-block; device program-byte SHA256 equals artifact payload SHA256; no firmware flashed |

Driver SHA256: `234a4a80b02773380697b062eb630310b493b59f1b89f332a6da1d807de1d9f0`.
Logger SHA256: `977f285ce2f10be365f854d9f94b392113308f8942247f80ce21ff571b42c568`.

Raw `sys.version`, `sys.implementation`, `os.uname()`, scan and calibration
output are in `hardware.txt`; the log is `sensor_log.txt`. `manifest.json`
records source/device hashes and the pre-validation Git revision; `source.diff`
captures uncommitted code changes. `device_checks.py` / `device_checks.txt`
record the actual on-device checks. `firmware_artifact.json` and
`firmware_flash_check.py` / `.txt` record the UF2 and read-only flash checks.
`host_tests.txt` and `summary.json` capture the regression and log audits.

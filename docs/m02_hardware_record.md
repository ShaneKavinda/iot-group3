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
| Operating voltage | 3.3 V (module VCC tied to the Pico W 3V3 rail) | Verified — wiring photo: VCC → 3V3 |
| I2C address actually observed | `0x76` | Verified — bus scan output: `I2C devices found: ['0x76']` |
| SADR (address-select) pin | Not connected — no external pull; observed address 0x76 implies SADR sits low (module likely has an internal pull-down — not verified) | Verified — wiring photo shows SADR unconnected; `0x76` observed consistently |

## 3. Wiring table

| Pico W pin | Sensor pin | Notes |
|---|---|---|
| GPIO0 | SDA | Verified — working example uses `I2C(0, scl=Pin(1), sda=Pin(0))` |
| GPIO1 | SCL | Verified — working example uses `I2C(0, scl=Pin(1), sda=Pin(0))` |
| 3V3 | VCC | Verified — wiring photo |
| GND | GND | Verified — wiring photo |
| — | SADR | Verified — not connected on the bench (no external pull); `0x76` observed consistently |

> Discrepancy note (resolved 2026-11-29): the narrative note in `docs/M02-pi.md`
> (section 1) says "SDA/SCL wired to GPIO1 and GPIO2 respectively", but the
> verified working example uses SDA→GPIO0 and SCL→GPIO1. The physical wiring
> was confirmed from the wiring photo to match the code (SDA→GPIO0, SCL→GPIO1).
> The M02-pi.md narrative note should be corrected to GPIO0/GPIO1.

## 4. Physical wiring

- Photo: [wiring photo](m02_wiring.jpeg).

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

All open items resolved as of 2026-11-29:

1. Serial port recorded: `COM8` (section 1).
2. Firmware version recorded in `docs/toolchain.md` (v1.26.1, 2025-09-11, with UF2 URL and SHA256).
3. VCC confirmed at 3.3 V (3V3 rail) — wiring photo.
4. SADR: not connected on the bench; `0x76` observed consistently (see section 2).
5. Wiring discrepancy resolved — physical wiring matches the code (SDA→GPIO0, SCL→GPIO1); the `docs/M02-pi.md` narrative note should be corrected to GPIO0/GPIO1.
6. Wiring photo added: [m02_wiring.jpeg](m02_wiring.jpeg).

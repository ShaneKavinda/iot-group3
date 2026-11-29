# M02 Checklist — Identify Hardware and Read the Real Sensor

**Source:** [M02 in the milestone tracker](implementation_milestones.md) and [implementation plan](iot_inference_defense_implementation_plan.md) (sections 3, 4, 10 (Phase 0), and 14).
**Done when:** A saved hardware/wiring record and a real sensor log demonstrate both temperature and pressure measurements.
**Depends on:** None.
**Feeds:** M04 (Pico connectivity) and M06 (sensor processing / LED alarms).
**Owner:** Shane Kavinda.
**Status:** M02 functional acceptance passed live on COM8 on 2026-11-29.
Corrected source/device hashes, fresh readings, calibration, conversion
lifecycle, MicroPython reference math and official firmware program bytes
were verified. See [the validation record](m02_hardware_record.md#7-corrected-source-live-validation--2026-11-29).

> Check each box only when the task is actually complete. Record the serial port and I2C address actually observed (not the expected one) and use those values everywhere. Commit after each completed task; keep the working tree clean. Note that `data/` and the local `pico/config.py` are gitignored by design (M01 setup convention): their contents are referenced via evidence links, not committed.

## 1. Hardware identification and wiring

- [x] Verify the board is actually a Pico W (not the non-wireless Pico), then plug it in and identify its serial port (e.g. via `mpremote devs`, the verified CLI per the toolchain, or Thonny).
- [x] Confirm BMP280 identity: corrected driver reports `chip_id=0x58` at `0x76` on COM8.
- [x] Confirm the sensor's operating voltage and pinout against the module datasheet (VCC, GND, SDA, SCL, and the SADR address-select pin if present).
- [x] Record the bench wiring: VCC → 3V3, GND → GND, SDA → GPIO0 (physical pin 1), SCL → GPIO1 (physical pin 2), using I2C0. The external SDO/SADR terminal is unconnected; verify the breakout's pull resistor or establish a defined level with power disconnected. A successful scan alone does not establish its circuitry.

#### mpremote commands (this task)

Use `mpremote` (v1.29.0, the verified CLI per the toolchain) for all serial interaction:

```bash
# List connected Pico W devices and note the serial port
# (e.g. COM3 on Windows, /dev/ttyACM0 on Linux)
mpremote devs
```

The recorded port is `COM8`; replace it if device discovery differs. Verify
the firmware without running a sampling script before dependencies are copied:

```powershell
.\.venv\Scripts\mpremote.exe connect COM8 exec "import sys, os; print(sys.version); print(sys.implementation); print(os.uname())"
```

- [x] Save the hardware/wiring record to `docs/m02_hardware_record.md`, including: sensor model, voltage, wiring table (Pico pin ↔ sensor pin), I2C address actually observed, and a photo or note of the physical wiring.

## 2. Firmware and driver verification

- [x] Verify the official `RPI_PICO_W-20250911-v1.26.1.uf2` artifact: 1750016 bytes, SHA256 recorded in `toolchain.md`, all UF2 blocks valid. A read-only hash of its program address range on the Pico matches the artifact payload hash. The invalid historical artifact record remains withdrawn; no reflash was performed.
- [x] Install the selected firmware on the Pico W. (Done: board is running the selected firmware, verified below.)
- [x] Capture full version/implementation/uname output: live v1.26.1 (2025-09-11), Pico W/RP2040, `_build='RPI_PICO_W'`; raw outputs retained in the evidence and toolchain records.
- [x] Run an I2C bus scan on the Pico and confirm the sensor appears at the expected address for the SADR wiring (e.g. BMP280: `0x76` or `0x77`). (Done: `I2C devices found: ['0x76']`.)

  Example bus scan (illustrative only — use the pins actually recorded in the hardware record):

  ```python
  from machine import I2C, Pin

  bus = I2C(0, sda=Pin(0), scl=Pin(1))  # recorded bench wiring
  for addr in bus.scan():
      print("I2C device at 0x{:02X}".format(addr))
  ```
- [x] Create the sensor driver (e.g. `pico/sensors.py` per the planned layout, with a per-chip module such as `pico/bmp280.py`) with a chip-ID check and coefficient/calibration reads. (Done: `pico/bmp280.py`, from dafvid/micropython-bmp280 rev 83dfdd6, with chip-ID check in `__init__`.)

  The maintained implementation is [pico/bmp280.py](../pico/bmp280.py).
  It is adapted from [dafvid/micropython-bmp280](https://github.com/dafvid/micropython-bmp280),
  with local identity validation, bounded conversion waits, and an atomic
  `read()` returning `(temperature_C, pressure_Pa)`. The upstream `chip_id`
  bytes property and default normal mode are retained; the logger explicitly
  selects WEATHER/forced mode for its one-second samples.
  The status register is `0xF3`; bit 3 means measuring and bit 0 means NVM copy.
  See [Bosch sections 3.6, 3.10, and 4.3](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bmp280-ds001.pdf).
  The previous copied example was removed because it differed from the source.

- [x] Verify sensor ID and 24-byte calibration access using the corrected source. Calibration decoding succeeded, including `P1=38032`. Historical log attribution remains separate.

  Example verification (illustrative only):

  ```python
  from machine import I2C, Pin
  from bmp280 import BMP280

  bus = I2C(0, sda=Pin(0), scl=Pin(1))
  bmp = BMP280(bus, addr=0x76)  # use the address found by the bus scan
  print(hex(bmp.chip_id[0]))  # BMP280: 0x58
  ```
- [x] Configure local `pico/config.py`: `SENSOR_MODEL="BMP280"`, `I2C_ID=0` (bus), `I2C_ADDRESS=0x76` (sensor), `I2C_SDA_PIN=0`, `I2C_SCL_PIN=1`, `SAMPLING_MS=1000`. Never commit this credential-bearing file.

## 3. Real sensor reads and log

- [x] Create a sensor read script (e.g. `pico/read_sensor.py`) that reads temperature and pressure. (Done: `pico/read_sensor.py`.)

  **Device layout:** the contents of `pico/` are placed at the filesystem root of the Pico W, so imports resolve from the root (each file is copied with `mpremote cp` to the remote path `:`; note that mpremote 1.29.0 has no `sync` command — use `cp`, where a local path has no leading `:` and a remote path has a leading `:`).

  | File on device | Source |
  |---|---|
  | `config.py` | local `pico/config.py` (gitignored) |
  | `bmp280.py` | `pico/bmp280.py` |
  | `read_sensor.py` | `pico/read_sensor.py` |

  After deployment, this REPL example runs the maintained logger for ten samples:

  ```python
  from read_sensor import main
  main(sample_count=10)  # main(None) streams until interrupted
  ```
- [x] Deploy the corrected files, compare host/device hashes, and capture a new log from the repo root. Completed on COM8; evidence directory `data/m02_validation_ecf5787c/`.
  Preserve the old `data/m02_sensor_log.txt` as historical, unverified evidence.
  Close other serial clients before running these commands on the recorded port:

  ```powershell
  $mp = '.\.venv\Scripts\mpremote.exe'
  New-Item -ItemType Directory -Force data | Out-Null
  git rev-parse HEAD | Set-Content data/m02_revision.txt
  git diff -- pico/bmp280.py pico/read_sensor.py pico/config.example.py | Out-File -Encoding utf8 data/m02_source_diff.txt
  Get-FileHash -Algorithm SHA256 pico/bmp280.py,pico/read_sensor.py,pico/config.py | Format-List | Out-File -Encoding utf8 data/m02_source_hashes.txt
  & $mp connect COM8 cp pico/config.py :config.py
  if ($LASTEXITCODE -ne 0) { throw 'Config deployment failed' }
  & $mp connect COM8 cp pico/bmp280.py :bmp280.py
  if ($LASTEXITCODE -ne 0) { throw 'Driver deployment failed' }
  & $mp connect COM8 cp pico/read_sensor.py :read_sensor.py
  if ($LASTEXITCODE -ne 0) { throw 'Logger deployment failed' }

  # Compare the device hashes with the host hashes before accepting the run.
  & $mp connect COM8 sha256sum :bmp280.py :read_sensor.py :config.py | Out-File -Encoding utf8 data/m02_device_hashes.txt
  if ($LASTEXITCODE -ne 0) { throw 'Device hash verification failed' }
  # Decode native output as UTF-8, then explicitly save UTF-8 on PowerShell 5.1.
  [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding
  & $mp connect COM8 run pico/read_sensor.py 2>&1 | Out-File -Encoding utf8 data/m02_sensor_log_corrected.txt
  if ($LASTEXITCODE -ne 0) { throw 'Sensor run failed; review the captured error' }
  Get-Content -Encoding utf8 data/m02_sensor_log_corrected.txt
  ```

- [x] Verify the new log has firmware/board output, driver revision, chip ID,
  ten fresh samples with elapsed seconds, temperature in °C and pressure in Pa,
  `Samples: 10`, and no `INVALID` or error lines. The readings are compensated;
  ADC counts remain internal. Elapsed time uses wrap-safe monotonic ticks.
- [x] Check plausibility for the actual environment: ten samples at 1.00 s
  intervals, 21.87–21.89 °C and 102545.30–102554.84 Pa, no errors/INVALID.
  On-device instrumentation separately verified three reads caused exactly
  three conversions and three data bursts, returning to sleep each time.
  Typical indoor values:
  15–35 °C and 95000–110000 Pa). Repeated values alone do not prove freshness;
  compare responses during a safe, small temperature change if practical.

## 4. Milestone acceptance

- [x] Update the hardware record with the corrected run's chip ID, firmware outputs and source hashes.
- [x] Review the corrected sensor log and record its private evidence location. The owner must share the private bundle separately when another team member reproduces the work.
- [x] Local `pico/config.py` sensor fields are set to the verified values (gitignored; covered by the evidence link).
- [ ] Commit reviewed source/documentation changes; keep local config and raw evidence ignored.
- [x] Record the SDO/SADR bias documentation follow-up in the milestone tracker. Its external terminal is unconnected; the stable observed address is 0x76, but the module resistor topology has not been verified electrically.
- [x] Mark M02's defined functional acceptance complete after the corrected hardware run and firmware artifact checks pass. SDO resistor identification and sharing/committing evidence are recorded follow-ups, not claims made by serial tests.

Host regression checks (no connected board needed):

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

## 5. Comparison with upstream

Source inspection of [dafvid's driver](https://raw.githubusercontent.com/dafvid/micropython-bmp280/master/bmp280.py)
found the following differences; this is not a claim of comparative hardware testing.

| Behavior | Upstream | Corrected local implementation |
|---|---|---|
| Default mode / chip ID type | Normal / bytes | Retained; logger explicitly chooses forced mode |
| Forced measurement lifecycle | Caller triggers and waits | `read()` triggers, waits, then returns a pair |
| Coherent pair | Two property reads use two bursts | `read()` uses one burst |
| Oversampling helper | Writes the wrong field width | Sets both three-bit fields |
| Invalid pressure calibration | Returns zero | Raises an explicit error |

The pre-correction local model version was less reliable: its new chip-ID
check compared bytes with an integer, and its forced-mode default broke a
logger written for continuous conversion. Those were local regressions.

The local driver is intentionally scoped to M02 temperature **and** pressure;
`read()` requires both channels enabled. Unlike upstream, construction resets
the sensor and waits for NVM readiness; property reads also wait for a sample.
These timing/error semantics differ from upstream, so this is not a fully
interchangeable replacement for every caller. It has ten passing host runtime
tests, including timing, wraparound, configuration and logging paths. The
subsequent live COM8 run additionally passed freshness and reference checks
under MicroPython. See the evidence record for the tested source hashes.

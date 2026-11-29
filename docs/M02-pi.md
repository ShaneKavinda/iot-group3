# M02 Checklist — Identify Hardware and Read the Real Sensor

**Source:** [M02 in the milestone tracker](implementation_milestones.md) and [implementation plan](iot_inference_defense_implementation_plan.md) (sections 3, 4, 10 (Phase 0), and 14).
**Done when:** A saved hardware/wiring record and a real sensor log demonstrate both temperature and pressure measurements.
**Depends on:** None.
**Feeds:** M04 (Pico connectivity) and M06 (sensor processing / LED alarms).
**Owner:** _Unassigned — assign when starting work._

> Check each box only when the task is actually complete. Record the serial port and I2C address actually observed (not the expected one) and use those values everywhere. Commit after each completed task; keep the working tree clean. Note that `data/` and the local `pico/config.py` are gitignored by design (M01 setup convention): their contents are referenced via evidence links, not committed.

## 1. Hardware identification and wiring

- [x] Verify the board is actually a Pico W (not the non-wireless Pico), then plug it in and identify its serial port (e.g. via `mpremote devs`, the verified CLI per the toolchain, or Thonny).
- [x] Identify the sensor model (BMP280 or BME280 — the course sensor supports temperature **and** pressure; confirm the exact board, not the assumption).
- [x] Confirm the sensor's operating voltage and pinout against the module datasheet (VCC, GND, SDA, SCL, and the SADR address-select pin if present).
- [x] Wire the sensor to the Pico W following the datasheet (e.g. VCC → 3V3, GND → GND, SDA/SCL to GPIO16/GPIO17; wire the SADR pin through a pull resistor to a defined level — pulled low to GND or pulled high to 3V3, e.g. 10 kΩ — and record that choice; do not leave it floating, the SDO line needs a defined level).

#### mpremote commands (this task)

Use `mpremote` (v1.29.0, the verified CLI per the toolchain) for all serial interaction:

```bash
# List connected Pico W devices and note the serial port
# (e.g. COM3 on Windows, /dev/ttyACM0 on Linux)
mpremote devs
```

Record the port actually observed in `docs/m02_hardware_record.md` and use it for all later `mpremote` commands. Verify the device responds on the recorded port:

```bash
 mpremote connect port:COM8 run pico/read_sensor.py # replace COM3 with the recorded port; exit REPL with Ctrl-]
```

Pipe the output to a log file
```bash
mpremote connect port:COM8 run pico/read_sensor.py > data/m02_sensor_log.txt 2>&1

Note: the I2C bus scan that produces the actually observed sensor address lives in section 2; record that address in the hardware record (task 1), not the expected one.


#### Note: SDA/SCL wired to GPIO1 and GPIO2 respectively and confirmed working as per the following example flashed to the Pico W
```python
from machine import Pin, I2C
from time import sleep
from bmp280 import BMP280

i2c = I2C(0, scl=Pin(1), sda=Pin(0))
devices = i2c.scan()

print("I2C devices found: ",[hex(addr) for addr in devices])

bmp = BMP280(i2c)

try:
    while True:
        print(bmp.temperature)
        print(bmp.pressure)
        print('-------------------')
        sleep(1)
except KeyboardInterrupt:
    print("Exiting...")

```

---
Successfully implemented `read_sensor.py`.

--- 

- [x] Save the hardware/wiring record to `docs/m02_hardware_record.md`, including: sensor model, voltage, wiring table (Pico pin ↔ sensor pin), I2C address actually observed, and a photo or note of the physical wiring.

## 2. Firmware and driver verification

- [x] Select a MicroPython firmware for the Pico W and record the UF2 source URL and SHA256 in `docs/toolchain.md` (the toolchain records the firmware release as pending; do not infer it from the PC `mpremote` version). (Done: MicroPython v1.26.1, `micropython-1.26.1-pico-w.uf2`, SHA256 `0019dfc4b32d63c1392aa264aed2253c1e0c2fb09216f8e2cc269bbfb8bb49b5`.)
- [x] Install the selected firmware on the Pico W. (Done: board is running the selected firmware, verified below.)
- [x] Verify the firmware version from the Pico (e.g. `import sys; print(sys.version)`) and record the actual version (plus `sys.implementation` / `os.uname()` output) in `docs/toolchain.md`. (Done: `3.4.0; MicroPython v1.26.1 on 2025-09-11`; full `sys.implementation`/`os.uname()` output recorded in `docs/toolchain.md`.)
- [x] Run an I2C bus scan on the Pico and confirm the sensor appears at the expected address for the SADR wiring (e.g. BMP280: `0x76` or `0x77`). (Done: `I2C devices found: ['0x76']`.)

  Example bus scan (illustrative only — use the pins actually recorded in the hardware record):

  ```python
  from machine import I2C, Pin

  bus = I2C(0, sda=Pin(16), scl=Pin(17))  # e.g. GPIO16/17 — verify against the wiring record
  for addr in bus.scan():
      print("I2C device at 0x{:02X}".format(addr))
  ```
- [x] Create the sensor driver (e.g. `pico/sensors.py` per the planned layout, with a per-chip module such as `pico/bmp280.py`) with a chip-ID check and coefficient/calibration reads. (Done: `pico/bmp280.py`, from dafvid/micropython-bmp280 rev 83dfdd6, with chip-ID check in `__init__`.)

  Example driver, adapted from [dafvid/micropython-bmp280](https://github.com/dafvid/micropython-bmp280) (illustrative only — the reference repo's full driver is the canonical implementation):

  ```python
  # pico/bmp280.py — example driver (condensed from dafvid/micropython-bmp280)
  # Upstream reference, revision 83dfdd6:
  # https://github.com/dafvid/micropython-bmp280/blob/83dfdd6dff6382c7aff03138d32ae48d00ec729a/bmp280.py
  import time
  from micropython import const
  from ustruct import unpack as unp

  BMP280_POWER_NORMAL = const(3)
  BMP280_POWER_FORCED = const(1)
  BMP280_POWER_SLEEP = const(0)
  BMP280_CASE_WEATHER = const(2)

  BMP280_CHIP_ID = const(0x58)  # register 0xD0; note 0xF5 is the config-register address, not an ID

  _R_CTRL = const(0xF4)
  _R_CFG = const(0xF5)
  _R_DATA = const(0xF7)  # data registers 0xF7-0xF9; status register 0xF7, bit 5 = t_sei
  _R_ID = const(0xD0)

  # (PRESS_OS, TEMP_OS, sample time in ms); OS codes 1-5 = 1x/2x/4x/8x/16x oversampling
  _BMP280_OS_MATRIX = [
      [1, 1, 7],   # ULTRALOW
      [2, 1, 9],   # LOW
      [3, 1, 14],  # STANDARD
      [4, 1, 23],  # HIGH
      [5, 2, 44]   # ULTRAHIGH
  ]
  # (POWER, OS, IIR, STANDBY); IIR codes 0-4 = off/x2/x4/x8/x16, not filter multipliers
  _BMP280_CASE_MATRIX = [
      [3, 4, 2, 1],  # HANDHELD_LOW
      [3, 2, 4, 0],  # HANDHELD_DYN
      [1, 0, 0, 0],  # WEATHER
      [3, 2, 2, 2],  # FLOOR
      [3, 1, 0, 0],  # DROP
      [3, 4, 4, 0]   # INDOOR
  ]

  class BMP280:
      def __init__(self, i2c_bus, addr=0x76, use_case=BMP280_CASE_WEATHER):
          self._i2c = i2c_bus
          self._addr = addr
          # Validate the chip ID before any configuration writes
          chip_id = self._read(_R_ID, 1)[0]
          if chip_id != BMP280_CHIP_ID:
              raise ValueError("unexpected chip ID 0x{:02X} (expected 0x58)".format(chip_id))
          # Calibration coefficients (little-endian), registers 0x88-0x9E
          self._T1 = unp('<H', self._read(0x88, 2))[0]
          self._T2 = unp('<h', self._read(0x8A, 2))[0]
          self._T3 = unp('<h', self._read(0x8C, 2))[0]
          self._P1 = unp('<H', self._read(0x8E, 2))[0]
          self._P2 = unp('<h', self._read(0x90, 2))[0]
          self._P3 = unp('<h', self._read(0x92, 2))[0]
          self._P4 = unp('<h', self._read(0x94, 2))[0]
          self._P5 = unp('<h', self._read(0x96, 2))[0]
          self._P6 = unp('<h', self._read(0x98, 2))[0]
          self._P7 = unp('<h', self._read(0x9A, 2))[0]
          self._P8 = unp('<h', self._read(0x9C, 2))[0]
          self._P9 = unp('<h', self._read(0x9E, 2))[0]
          self._t_raw = self._t_fine = self._t = 0
          self._p_raw = self._p = 0
          self._power = self._ctrl_value = self._wait_ms = 0
          if use_case is not None:
              self.use_case(use_case)

      def _read(self, addr, size=1):
          return self._i2c.readfrom_mem(self._addr, addr, size)

      def _write(self, addr, b_arr):
          if not type(b_arr) is bytearray:
              b_arr = bytearray([b_arr])
          return self._i2c.writeto_mem(self._addr, addr, b_arr)

      def _read_bits(self, addr, length, shift=0):
          return self._read(addr)[0] >> shift & int('1' * length, 2)

      def _write_bits(self, addr, value, length, shift=0):
          d = self._read(addr)[0]
          m = int('1' * length, 2) << shift
          self._write(addr, (d & ~m) | (m & value << shift))

      @property
      def chip_id(self):
          return self._read(_R_ID, 1)

      @property
      def power_mode(self):
          return self._read_bits(_R_CTRL, 2)

      @power_mode.setter
      def power_mode(self, v):
          self._write_bits(_R_CTRL, v, 2)

      def _gauge(self):
          # Read all data at once (as by spec)
          d = self._read(_R_DATA, 6)
          self._p_raw = (d[0] << 12) + (d[1] << 4) + (d[2] >> 4)
          self._t_raw = (d[3] << 12) + (d[4] << 4) + (d[5] >> 4)
          self._t_fine = self._t = self._p = 0

      def _ensure_fresh(self):
          # Forced mode: each conversion must be explicitly retriggered, so every
          # read triggers a new conversion before waiting for it to complete.
          if self._power == BMP280_POWER_FORCED:
              self._write(_R_CTRL, self._ctrl_value)
          # Normal mode: the chip converts continuously; just wait for completion
          # (t_sei flag, bit 5 of status register 0xF7).
          deadline = time.ticks_ms() + self._wait_ms
          while not (self._read(_R_DATA, 1)[0] & 0x20):
              if time.ticks_diff(deadline, time.ticks_ms()) <= 0:
                  raise TimeoutError("BMP280 conversion timed out after {} ms".format(self._wait_ms))
              time.sleep_ms(1)

      def _calc_t_fine(self):
          var1 = (((self._t_raw >> 3) - (self._T1 << 1)) * self._T2) >> 11
          var2 = (((((self._t_raw >> 4) - self._T1) * ((self._t_raw >> 4) - self._T1)) >> 12) * self._T3) >> 14
          self._t_fine = var1 + var2

      def _calc_pressure(self):
          # Keep this stage in integer arithmetic; only the final division is float.
          var1 = self._t_fine - 128000
          var2 = var1 * var1 * self._P6
          var2 = var2 + ((var1 * self._P5) << 17)
          var2 = var2 + (self._P4 << 35)
          var1 = ((var1 * var1 * self._P3) >> 8) + ((var1 * self._P2) << 12)
          var1 = (((1 << 47) + var1) * self._P1) >> 33
          if var1 == 0:
              self._p = 0  # zero-denominator guard (upstream behaviour)
              return
          p = 1048576 - self._p_raw
          p = (((p << 31) - var2) * 3125) // var1
          var1 = (self._P9 * (p >> 13) * (p >> 13)) >> 25
          var2 = (self._P8 * p) >> 19
          p = ((p + var1 + var2) >> 8) + (self._P7 << 4)
          self._p = p / 256.0  # Pa

      def read(self):
          # One conversion per call; temperature and pressure come from the
          # same data burst, so the pair is consistent.
          self._ensure_fresh()
          self._gauge()
          self._calc_t_fine()
          self._calc_pressure()
          self._t = ((self._t_fine * 5 + 128) >> 8) / 100.  # °C
          return self._t, self._p

      def use_case(self, uc):
          pm, oss, iir, sb = _BMP280_CASE_MATRIX[uc]
          p_os, t_os, self._wait_ms = _BMP280_OS_MATRIX[oss]
          self._power = pm
          self._ctrl_value = pm + (p_os << 2) + (t_os << 5)
          self._write(_R_CFG, (iir << 2) + (sb << 5))
          self._write(_R_CTRL, self._ctrl_value)
  ```
- [x] Verify sensor ID/calibration access: the driver reads the chip ID and calibration coefficients successfully from the real hardware. (Done: driver constructed on the Pico and produced valid readings.)

  Example verification (illustrative only):

  ```python
  from machine import I2C, Pin
  from bmp280 import BMP280

  bus = I2C(0, sda=Pin(16), scl=Pin(17))  # use pins from the wiring record
  bmp = BMP280(bus, addr=0x76)  # use the address found by the bus scan
  print(hex(bmp.chip_id[0]))  # BMP280: 0x58 (chip_id returns bytes)
  ```
- [x] Fill in the sensor fields in the local (gitignored) `pico/config.py` copy with the confirmed values: `SENSOR_MODEL`, `I2C_ID` (the I2C address actually observed), `I2C_SDA_PIN`, `I2C_SCL_PIN`. (Done: BMP280, 0x76, pin 0, pin 1.)

## 3. Real sensor reads and log

- [x] Create a sensor read script (e.g. `pico/read_sensor.py`) that reads temperature and pressure. (Done: `pico/read_sensor.py`.)

  **Device layout:** the contents of `pico/` are placed at the filesystem root of the Pico W, so imports resolve from the root (each file is copied with `mpremote cp` to the remote path `:`; note that mpremote 1.29.0 has no `sync` command — use `cp`, where a local path has no leading `:` and a remote path has a leading `:`).

  | File on device | Source |
  |---|---|
  | `config.py` | local `pico/config.py` (gitignored) |
  | `bmp280.py` | `pico/bmp280.py` |
  | `read_sensor.py` | `pico/read_sensor.py` |

  Example read script (illustrative only):

  ```python
  # pico/read_sensor.py — example
  import time
  from machine import I2C, Pin
  import config
  from bmp280 import BMP280

  bus = I2C(0, sda=Pin(config.I2C_SDA_PIN), scl=Pin(config.I2C_SCL_PIN))
  bmp = BMP280(bus, addr=config.I2C_ID)

  start = time.time()
  for _ in range(5):
      t_c, p_pa = bmp.read()  # one conversion per call; pressure returned in Pa
      print("{:8.2f}s  T={:6.2f} °C  P={:8.2f} Pa".format(time.time() - start, t_c, p_pa))
      time.sleep(1)
  ```
- [x] Deploy and run on the Pico, capturing the log (run from the repo root, using the serial port from the hardware record): (Done: deployed via `mpremote cp` to the device root, run on `port:COM8`, log captured as UTF-8.)

  ```bash
  # Deploy the scripts to the device filesystem root (contents of pico/)
  mpremote cp pico/config.py :
  mpremote cp pico/bmp280.py :
  mpremote cp pico/read_sensor.py :

  # Run on the Pico and capture the log
  mpremote exec "exec(open('read_sensor.py').read())" > data/m02_sensor_log.txt 2>&1
  ```

  To target the recorded port explicitly, prefix with `connect port:<PORT>`, e.g. `mpremote connect port:COM3 exec "exec(open('read_sensor.py').read())"`.
- [x] Verify `data/m02_sensor_log.txt` contains the values and units (elapsed seconds, temperature in °C, pressure in Pa). The log records compensated readings; raw ADC counts stay inside the driver. (Done: UTF-8 log, e.g. `0.00s  T= 23.60 °C  P=102565.69 Pa`.)
- [x] Verify the log shows plausible readings with units: temperature in roughly 15–35 °C and pressure in roughly 95000–110000 Pa (indoor lab values; investigate any out-of-range or obviously invalid values). (Done: 23.59–23.60 °C, 102564.22–102566.51 Pa.)
- [x] Confirm readings are stable/repeatable across a short sampling run (e.g. multiple 1 s samples; each `read()` triggers its own conversion, so samples are independent). (Done: 10 samples, drift ~0.01 °C / ~2.3 Pa.)

## 4. Milestone acceptance

- [ ] `docs/m02_hardware_record.md` exists with the confirmed model, voltage, wiring, and I2C address.
- [x] `data/m02_sensor_log.txt` exists with real, plausible temperature and pressure readings, with units (gitignored; covered by the evidence link).
- [x] Local `pico/config.py` sensor fields are set to the verified values (gitignored; covered by the evidence link).
- [x] All committable work is committed; the gitignored artifacts (sensor log, local config) are referenced in the evidence link rather than committed.
- [x] If anything is blocked, record the blocker and next action in the "Blockers and decisions" table in `docs/implementation_milestones.md`.
- [ ] Mark M02 complete in `docs/implementation_milestones.md` with the owner and evidence links (hardware record + sensor log).

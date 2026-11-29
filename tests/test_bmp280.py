"""CPython runtime checks using timed I2C registers; no Pico is accessed."""
import contextlib
import importlib.util
import io
from pathlib import Path
import struct
import sys
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CALIBRATION = (27504, 26435, -1000, 36477, -10685, 3024, 2855,
               140, -7, 15500, -14600, 6000)


class Clock:
    period = 4096

    def __init__(self):
        self.ms = 0

    def ticks_ms(self):
        return self.ms % self.period

    def ticks_add(self, value, delta):
        return (value + delta) % self.period

    def ticks_diff(self, end, start):
        return (end - start + self.period // 2) % self.period - self.period // 2

    def sleep_ms(self, duration):
        self.ms += duration


class Bus:
    def __init__(self, clock, chip_id=0x58, p1=36477):
        self.clock = clock
        self.chip_id = chip_id
        self.regs = {0xF3: 0, 0xF4: 0, 0xF5: 0}
        coefficients = list(CALIBRATION)
        coefficients[3] = p1
        self.regs.update(enumerate(struct.pack("<HhhHhhhhhhhh", *coefficients), 0x88))
        self.reset_until = 0
        self.due = None
        self.completed = self.triggers = self.bursts = 0
        self.writes = []
        self.stuck_conversion = False
        self.stuck_nvm = False
        self.raw_temperature = 519888
        self.data = (0x80000 << 4).to_bytes(3, "big") * 2

    def scan(self):
        return [0x76]

    def _update(self):
        if self.due is not None and self.clock.ms >= self.due and not self.stuck_conversion:
            self.data = ((415148 + self.completed) << 4).to_bytes(3, "big")
            self.data += (self.raw_temperature << 4).to_bytes(3, "big")
            self.completed += 1
            if self.regs[0xF4] & 3 == 3:
                self.due = self.clock.ms + 7
            else:
                self.due = None
                self.regs[0xF4] &= ~3

    def readfrom_mem(self, address, register, size):
        if address != 0x76:
            raise OSError("no sensor at this address")
        self._update()
        if register == 0xD0:
            return bytes([self.chip_id])
        if register == 0xF3:
            flags = int(self.clock.ms < self.reset_until or self.stuck_nvm)
            flags |= 8 if self.due is not None else 0
            return bytes([flags])
        if register == 0xF7:
            self.bursts += 1
            if self.completed == 0:
                raise AssertionError("data read before first conversion completed")
            return self.data[:size]
        if 0x88 <= register <= 0x9E and self.clock.ms < self.reset_until:
            raise AssertionError("calibration read before NVM ready")
        return bytes(self.regs.get(register + i, 0) for i in range(size))

    def writeto_mem(self, address, register, data):
        self._update()
        self.writes.append((register, bytes(data)))
        if register == 0xE0:
            self.reset_until = self.clock.ms + 4
            self.regs[0xF4] = 0
            self.due = None
            return
        if register == 0xF5 and self.regs[0xF4] & 3:
            raise AssertionError("configuration written outside sleep mode")
        self.regs[register] = data[0]
        if register == 0xF4 and data[0] & 3:
            self.triggers += 1
            self.due = self.clock.ms + 7


def load_module(name, relative_path):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SensorTests(unittest.TestCase):
    def setUp(self):
        modules = {"micropython": types.SimpleNamespace(const=lambda n: n),
                   "ustruct": struct}
        with patch.dict(sys.modules, modules):
            self.driver = load_module("bmp280_test", "pico/bmp280.py")
        self.clock = Clock()
        self.driver.time = self.clock
        self.bus = Bus(self.clock)

    def test_reference_values_and_fresh_atomic_pairs(self):
        sensor = self.driver.BMP280(self.bus, use_case=self.driver.BMP280_CASE_WEATHER)
        self.assertEqual(sensor.chip_id, b"\x58")
        self.assertEqual(self.bus.triggers, 0)
        first = sensor.read()
        second = sensor.read()
        self.assertAlmostEqual(first[0], 25.08, places=2)
        self.assertAlmostEqual(first[1], 100653.2539, places=3)
        self.assertNotEqual(first[1], second[1])
        self.assertEqual(self.bus.completed, 2)
        self.assertEqual(self.bus.triggers, 2)
        self.assertEqual(self.bus.bursts, 2)

    def test_wrong_id_rejected_before_writes(self):
        self.bus.chip_id = 0x60
        with self.assertRaisesRegex(ValueError, "chip ID mismatch"):
            self.driver.BMP280(self.bus)
        self.assertEqual(self.bus.writes, [])

    def test_zero_calibration_rejected(self):
        with self.assertRaisesRegex(ValueError, "P1=0"):
            self.driver.BMP280(Bus(self.clock, p1=0))

    def test_nvm_wait_is_bounded(self):
        self.bus.stuck_nvm = True
        with self.assertRaisesRegex(OSError, "timeout"):
            self.driver.BMP280(self.bus)
        self.assertLessEqual(self.clock.ms, 102)

    def test_conversion_timeout_across_tick_wrap(self):
        sensor = self.driver.BMP280(self.bus, use_case=self.driver.BMP280_CASE_WEATHER)
        self.clock.ms = self.clock.period - 3
        self.bus.stuck_conversion = True
        start = self.clock.ms
        with self.assertRaisesRegex(OSError, "timeout"):
            sensor.read()
        self.assertLessEqual(self.clock.ms - start, 107)
        self.assertEqual(self.bus.bursts, 0)

    def test_oversampling_updates_both_fields_and_preserves_mode(self):
        sensor = self.driver.BMP280(self.bus, use_case=self.driver.BMP280_CASE_WEATHER)
        sensor.oversample(self.driver.BMP280_OS_ULTRAHIGH)
        self.assertEqual((sensor.press_os, sensor.temp_os), (5, 2))
        sensor.read()
        self.assertEqual(self.bus.completed, 1)
        self.assertEqual(self.bus.regs[0xF4] & 3, 0)

    def test_normal_mode_and_reconfiguration(self):
        sensor = self.driver.BMP280(self.bus)
        self.assertEqual(sensor.power_mode, self.driver.BMP280_POWER_NORMAL)
        self.assertAlmostEqual(sensor.read()[0], 25.08, places=2)
        sensor.use_case(self.driver.BMP280_CASE_WEATHER)
        sensor.read()
        sensor.sleep()
        with self.assertRaisesRegex(OSError, "sleep mode"):
            sensor.read()

    def test_skipped_channel_is_rejected_without_rejecting_valid_adc_values(self):
        sensor = self.driver.BMP280(self.bus, use_case=self.driver.BMP280_CASE_WEATHER)
        self.bus.raw_temperature = 0x80000
        self.assertAlmostEqual(sensor.read()[0], 26.46, places=2)
        sensor.temp_os = self.driver.BMP280_TEMP_OS_SKIP
        with self.assertRaisesRegex(OSError, "sampling must be enabled"):
            sensor.read()

    def test_individual_oversampling_setters_adjust_read_wait(self):
        sensor = self.driver.BMP280(self.bus, use_case=self.driver.BMP280_CASE_WEATHER)
        sensor.temp_os = self.driver.BMP280_TEMP_OS_16
        sensor.press_os = self.driver.BMP280_PRES_OS_16
        start = self.clock.ms
        sensor.read()
        self.assertGreaterEqual(self.clock.ms - start, 76)

    def test_logger_uses_config_and_takes_ten_fresh_samples(self):
        settings = types.SimpleNamespace(SENSOR_MODEL="BMP280", I2C_ID=0,
                                         I2C_ADDRESS=0x76, I2C_SDA_PIN=0,
                                         I2C_SCL_PIN=1, SAMPLING_MS=1000)
        calls = []

        def make_i2c(*args, **kwargs):
            calls.append((args, kwargs))
            return self.bus

        modules = {"config": settings, "bmp280": self.driver,
                   "machine": types.SimpleNamespace(I2C=make_i2c, Pin=lambda n: n)}
        with patch.dict(sys.modules, modules):
            logger = load_module("logger_test", "pico/read_sensor.py")
        logger.time = self.clock
        logger.os = types.SimpleNamespace(uname=lambda: ("rp2", "Pico W"))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            logger.main()
        self.assertEqual(calls, [((0,), {"scl": 1, "sda": 0})])
        self.assertEqual(self.bus.completed, 10)
        self.assertEqual(self.bus.bursts, 10)
        self.assertIn("chip_id=0x58 address=0x76", output.getvalue())
        self.assertIn("Driver: m02-fresh-read-v1", output.getvalue())
        self.assertIn("Samples: 10", output.getvalue())
        self.assertEqual(output.getvalue().count(" Pa"), 10)
        self.assertFalse(logger.is_valid(float("nan"), 100000))
        self.assertFalse(logger.is_valid(25, float("inf")))


if __name__ == "__main__":
    unittest.main()

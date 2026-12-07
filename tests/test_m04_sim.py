"""Opt-in M04 simulation test: pico/mqtt_tls.py on the MicroPython Unix port.

Set MQTT_INTEGRATION_TESTS=1 to run; requires micropython, OpenSSL and the
Mosquitto tools. The first run downloads umqtt.simple into ignored data/sim/.
Simulation only: it is not Pico W hardware evidence.
"""

import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pc"))
import sim_m04  # noqa: E402


@unittest.skipUnless(os.environ.get("MQTT_INTEGRATION_TESTS") == "1", "opt-in simulation test")
class M04SimulationTests(unittest.TestCase):
    def test_positive_and_negative_cases(self):
        try:
            sim_m04.find_tools()
        except SystemExit as missing:
            self.skipTest(str(missing))
        result = subprocess.run([sys.executable, str(ROOT / "pc" / "sim_m04.py")],
                                capture_output=True, text=True, timeout=240)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ALL CASES MATCHED", result.stdout)
        for case in ("valid", "wrong_ca", "hostname_not_in_san", "expired_certificate",
                     "wrong_password", "verification_disabled"):
            self.assertRegex(result.stdout, r"(?m)^{}\s.*\sOK$".format(case))


class ReportParsingTests(unittest.TestCase):
    def test_parse_report_keeps_only_m04_lines(self):
        stdout = "noise\nM04 result=PASS\nM04 payload=M04 id a=b\nM04 broken\n"
        self.assertEqual(sim_m04.parse_report(stdout),
                         {"result": "PASS", "payload": "M04 id a=b"})


if __name__ == "__main__":
    unittest.main()

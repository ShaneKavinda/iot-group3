"""Host checks for the M15 padding evidence helper."""
import importlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(ROOT / "pc"), *sys.path]):
    check_m15 = importlib.import_module("check_m15")


class M15EvidenceTests(unittest.TestCase):
    def test_summary_marks_exact_d1_sizes_and_wire_distinction(self):
        defense = check_m15.load_defense()
        summary = check_m15.build_summary(defense)
        self.assertEqual(summary["padding_target_bytes"], 320)
        self.assertEqual(
            summary["host_encoded_application_bytes"]["d1_padded"]["telemetry"], 320)
        self.assertEqual(
            summary["host_encoded_application_bytes"]["d1_padded"]["alarm"], 320)
        natural = summary["host_encoded_application_bytes"]["b0_natural"]
        self.assertNotEqual(natural["telemetry"], natural["alarm"])
        wire = summary["published_b0_wire_vs_application"]["observed_ipv4_length_bytes"]
        self.assertGreater(wire["alarm_typical"], natural["alarm"])

    def test_cli_writes_summary(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "m15_summary.json"
            self.assertEqual(check_m15.main(["--output", str(output)]), 0)
            self.assertTrue(output.is_file())


if __name__ == "__main__":
    unittest.main()

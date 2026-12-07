"""M05 evidence checks: failures cannot masquerade as absent plaintext."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from pc import verify_tls_capture as capture

TSHARK = shutil.which("tshark") or r"C:\Program Files\Wireshark\tshark.exe"


class CaptureTests(unittest.TestCase):
    def test_tool_error_is_not_zero_matches(self):
        result = subprocess.CompletedProcess([], 3, stdout="", stderr="private filter")
        with patch.object(capture.subprocess, "run", return_value=result):
            with self.assertRaisesRegex(capture.CaptureError, "exit 3"):
                capture.run_tshark("tshark", "missing.pcap", "-Y", "mqtt")
        with patch.object(capture.subprocess, "run", side_effect=subprocess.TimeoutExpired([], 30)):
            with self.assertRaises(capture.CaptureError):
                capture.run_tshark("tshark", "capture.pcap")

    def test_empty_marker_is_rejected(self):
        for value in ("", " ", None):
            with self.subTest(value=value), self.assertRaises(capture.CaptureError):
                capture.search_capture("tshark", "capture.pcap", {"username": value})

    def test_reassembly_keeps_directions_separate(self):
        output = "Follow: tcp,raw\n6162\n\t6364\n6566\n"
        self.assertEqual(capture.stream_bytes(output), [b"abef", b"cd"])
        with self.assertRaises(capture.CaptureError):
            capture.stream_bytes("Follow: tcp,raw\n")

    def test_failed_analysis_replaces_old_pass_report(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "report.json"
            output.write_text('{"pass":true}')
            arguments = ["--capture", "missing.pcap", "--pico-ip", "192.0.2.1",
                         "--broker-ip", "192.0.2.2", "--payload-log", "missing.txt",
                         "--config", "missing.json", "--output", str(output)]
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(capture.main(arguments), 1)
            self.assertFalse(json.loads(output.read_text())["pass"])

    def test_tls12_cannot_pass_tls13_policy(self):
        def fake_tshark(executable, path, *arguments):
            if "tls.handshake.version" in arguments:
                return "0x0303\t\n"
            if "ip.src" in arguments:
                return "192.0.2.1\t192.0.2.2\t40000\t8883\t0\n"
            display_filter = arguments[1]
            return "1\n" if display_filter in (
                "tls.handshake.type == 1", "tls.handshake.type == 2",
                "tls.record.content_type == 23 or tls.record.opaque_type == 23") else ""
        with patch.object(capture, "check_control", return_value={}), \
                patch.object(capture, "run_tshark", side_effect=fake_tshark):
            with self.assertRaisesRegex(capture.CaptureError, "requires.*TLS 1.3"):
                capture.verify_capture("tshark", "capture.pcap", "192.0.2.1",
                                       "192.0.2.2", {"MQTT": "MQTT"})


@unittest.skipUnless(Path(TSHARK).is_file() or shutil.which(TSHARK), "TShark unavailable")
class TSharkRuntimeTests(unittest.TestCase):
    def test_split_marker_control_and_missing_capture(self):
        result = capture.check_control(TSHARK, {"topic": "iot/group3", "nonce": "abcdef12"})
        self.assertEqual(result["synthetic split marker"]["frames"], 0)
        self.assertEqual(result["synthetic split marker"]["stream_occurrences"], 1)
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(capture.CaptureError):
                capture.search_capture(TSHARK, Path(directory) / "absent.pcap", {"MQTT": "MQTT"})

    def test_plaintext_capture_cannot_pass_tls_gate(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "plaintext.pcap"
            capture.write_control(path, {"MQTT": "MQTT"})
            with self.assertRaisesRegex(capture.CaptureError, "TLS/capture integrity"):
                capture.verify_capture(TSHARK, path, "192.0.2.1", "192.0.2.2", {"MQTT": "MQTT"})


if __name__ == "__main__":
    unittest.main()

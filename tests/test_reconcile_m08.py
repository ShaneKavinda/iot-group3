"""Host tests for the M08 sent/received reconciliation script."""
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load_reconcile():
    spec = importlib.util.spec_from_file_location(
        "reconcile_m08_test", ROOT / "pc" / "reconcile_m08.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


DEVICE_LOG = """\
M07 publish_attempt session_id=s1 seq=0 kind=telemetry event_id=none topic=t qos=0 payload_bytes=150
M07 publish_result=call_returned session_id=s1 seq=0
M07 publish_attempt session_id=s1 seq=1 kind=telemetry event_id=none topic=t qos=0 payload_bytes=150
M07 publish_result=call_returned session_id=s1 seq=1
M07 publish_attempt session_id=s1 seq=2 kind=telemetry event_id=none topic=t qos=0 payload_bytes=150
M07 publish_result=failed session_id=s1 seq=2 error=[Errno 32] EPIPE
M08 connection=lost session_id=s1
M07 publish_attempt session_id=s1 seq=3 kind=telemetry event_id=none topic=t qos=0 payload_bytes=150
M08 reconnect=ok session_id=s1 reconnect_count=1
M07 publish_result=call_returned session_id=s1 seq=3
""".splitlines()


def receipt(seq, session="s1"):
    return json.dumps({"valid": True, "session_id": session, "seq": seq,
                       "received_at_utc": "t"})


class ReconcileTests(unittest.TestCase):
    def setUp(self):
        self.module = load_reconcile()

    def test_classifies_received_failed_and_silently_lost(self):
        # seq 1 returned on the Pico but never arrived: the silent QoS 0 loss.
        receipts = [receipt(0), receipt(3),
                    json.dumps({"valid": False, "received_at_utc": "t", "error": "x"}),
                    json.dumps({"event": "subscriber_connect", "received_at_utc": "t"})]
        sessions, events = self.module.parse_device_log(DEVICE_LOG)
        received, invalid, sub_events = self.module.parse_receipts(receipts)
        row = self.module.reconcile(sessions, received)["s1"]
        self.assertEqual(row["attempted"], 4)
        self.assertEqual(row["received"], [0, 3])
        self.assertEqual(row["failed_on_device"], [2])
        self.assertEqual(row["lost_after_send"], [1])
        self.assertEqual((row["unexpected"], row["duplicates"]), ([], []))
        self.assertEqual(invalid, 1)
        self.assertEqual(len(events), 2)  # connection=lost and reconnect=ok
        self.assertEqual(len(sub_events), 1)

    def test_unexpected_and_duplicate_receipts(self):
        sessions, _ = self.module.parse_device_log(DEVICE_LOG)
        received, _, _ = self.module.parse_receipts(
            [receipt(0), receipt(0), receipt(9), receipt(5, session="other")])
        report = self.module.reconcile(sessions, received)
        self.assertEqual(report["s1"]["duplicates"], [0])
        self.assertEqual(report["s1"]["unexpected"], [9])
        self.assertEqual(report["other"]["unexpected"], [5])


if __name__ == "__main__":
    unittest.main()

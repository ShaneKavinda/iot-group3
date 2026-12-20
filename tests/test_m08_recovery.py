"""Checks that recovery evidence cannot pass with missing or inconsistent logs."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class RecoveryEvidenceTests(unittest.TestCase):
    def setUp(self):
        with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
            spec = importlib.util.spec_from_file_location('recovery', ROOT / 'pc/check_m08_recovery.py')
            self.module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.module)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name)

    def write(self, device, receipts):
        (self.out / 'device.log').write_text(device)
        (self.out / 'receipts.jsonl').write_text('\n'.join(json.dumps(r) for r in receipts))

    def test_empty_evidence_cannot_pass_either_case(self):
        self.write('', [])
        for case in ('wifi', 'watchdog'):
            with self.subTest(case=case):
                self.assertFalse(self.module.assess(case, self.out)['ok'])

    def test_watchdog_requires_cause_and_new_session_delivery(self):
        boot = 'M08 watchdog=enabled timeout_ms=8000\nM08_CHECK watchdog_reset=1\n'
        receipt = lambda s: {'valid': True, 'session_id': s, 'seq': 0}
        self.write(boot, [receipt('before')])
        self.assertFalse(self.module.assess('watchdog', self.out)['ok'])
        self.write(boot.replace('watchdog_reset=1', 'watchdog_reset=0'),
                   [receipt('before'), receipt('after')])
        self.assertFalse(self.module.assess('watchdog', self.out)['ok'])

    def test_wifi_requires_sampling_and_rejoined_receipt_session(self):
        text = ('M08 watchdog=enabled timeout_ms=8000\n'
                'M07 publish_attempt session_id=s seq=0\n'
                'M08_CHECK fault=wifi_down\n'
                'elapsed_s=20 sensor_errors=0\n'
                'M08 wifi=rejoin_started\n'
                'M08_CHECK wifi=available\n'
                'M08 reconnect=ok session_id=s\n'
                'M07 publish_attempt session_id=s seq=1\n'
                'M08_CHECK result=pass case=wifi\n')
        receipts = [{'valid': True, 'session_id': 's', 'seq': seq} for seq in (0, 1)]
        self.write(text, receipts)
        self.assertTrue(self.module.assess('wifi', self.out)['ok'])
        self.write(text.replace('elapsed_s=20 sensor_errors=0\n', ''), receipts)
        self.assertFalse(self.module.assess('wifi', self.out)['ok'])
        self.write(text, receipts + [receipts[0]])
        self.assertFalse(self.module.assess('wifi', self.out)['ok'])

    def test_boot_reconnect_does_not_replace_post_outage_recovery(self):
        device = ('M08 watchdog=enabled timeout_ms=8000\n'
                  'M08 reconnect=ok session_id=s\n'
                  'M07 publish_attempt session_id=s seq=0\n'
                  'M08_CHECK fault=wifi_down\n'
                  'elapsed_s=20 sensor_errors=0\n'
                  'M08 wifi=rejoin_started\n'
                  'M08_CHECK wifi=available\n'
                  'M08 reconnect=ok session_id=s\n'
                  'M07 publish_attempt session_id=s seq=1\n'
                  'M08_CHECK result=pass case=wifi\n')
        self.write(device, [{'valid': True, 'session_id': 's', 'seq': seq} for seq in (0, 1)])
        self.assertTrue(self.module.assess('wifi', self.out)['ok'])

    def test_watchdog_pass_needs_post_fault_reset_proof_and_delivery(self):
        device = ('M08 watchdog=enabled timeout_ms=8000\n'
                  'M08 boot reset_cause=3 watchdog_reset=1\n'
                  'M07 publish_attempt session_id=before seq=0\n'
                  'M08_CHECK fault=watchdog_starvation\n'
                  'M07 publish_attempt session_id=after seq=0\n'
                  'M08_CHECK watchdog_reset=1\n')
        receipts = [{'valid': True, 'session_id': s, 'seq': 0} for s in ('before', 'after')]
        self.write(device, receipts)
        self.assertTrue(self.module.assess('watchdog', self.out)['ok'])
        # A previous boot's WDT cause cannot substitute for the post-fault query.
        self.write(device.replace('M08_CHECK watchdog_reset=1\n', ''), receipts)
        self.assertFalse(self.module.assess('watchdog', self.out)['ok'])
        # A receipt from an unrelated old boot cannot substitute for a new attempt.
        self.write(device.replace('M07 publish_attempt session_id=after seq=0\n', ''), receipts)
        self.assertFalse(self.module.assess('watchdog', self.out)['ok'])

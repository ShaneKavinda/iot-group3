"""D3 runtime checks on simulated clocks; no physical acceptance claim."""
import importlib
import json
import sys
import unittest
from unittest.mock import patch

import test_m16

with patch.object(sys, 'path', [str(test_m16.ROOT / 'pc'), *sys.path]):
    check = importlib.import_module('check_m17')


class CombinedSlotTests(test_m16.SlotTests):
    """Exercise the full D2 burst, recovery and drift suite with D3 encoding."""

    MODE = 'D3'

    def test_payload_has_the_b0_schema_and_natural_size(self):
        self.run_loop([test_m16.COOL] * 7 + [test_m16.HOT] * 4)
        for _, message in self.sent:
            self.assertIsInstance(message.pop('pad'), str)
            self.assertEqual(message['schema_version'], 1)
        attempts = check.check_m16.fields(self.log.getvalue().splitlines(), 'M07 publish_attempt ')
        self.assertEqual({row['payload_bytes'] for row in attempts}, {'320'})
        self.assertEqual({row['topic'] for row in attempts}, {'iot/group3/sensor'})
        self.assertEqual({row['qos'] for row in attempts}, {'0'})


class CombinedRecordingTests(unittest.TestCase):
    """Reuse fixture construction without rerunning the existing D2 tests."""

    setUp = test_m16.RunCheckTests.setUp
    simulate = test_m16.RunCheckTests.simulate
    write_capture = test_m16.RunCheckTests.write_capture
    write_rows = test_m16.RunCheckTests.write_rows
    edit_receipts = test_m16.RunCheckTests.edit_receipts

    def d3_recording(self):
        self.simulate(mode='D3')
        self.write_capture()
        (self.folder / 'manifest.json').write_text(json.dumps({
            'defense_mode': 'D3', 'padding_target_bytes': 320}))

    def test_both_contracts_pass_on_the_same_recording(self):
        self.d3_recording()
        report = check.assess(self.folder)
        self.assertTrue(report['ok'], report['errors'])
        self.assertEqual(report['milestone'], 'M17')
        self.assertEqual(report['delivery']['received'], 30)
        self.assertEqual(report['padding']['received_payload_bytes'], [320])

    def test_wrong_payload_size_fails(self):
        self.d3_recording()
        self.edit_receipts(lambda rows: rows[0].update(payload_bytes=319))
        report = check.assess(self.folder)
        self.assertFalse(report['ok'])
        self.assertTrue(any('payload sizes' in error for error in report['errors']))

    def test_wrong_target_fails(self):
        self.d3_recording()
        (self.folder / 'manifest.json').write_text(json.dumps({
            'defense_mode': 'D3', 'padding_target_bytes': 321}))
        self.assertFalse(check.assess(self.folder)['ok'])

    def test_missing_capture_fails(self):
        self.simulate(mode='D3')
        self.assertFalse(check.assess(self.folder)['ok'])

    def test_padding_does_not_hide_an_extra_off_slot_publish(self):
        self.d3_recording()

        def extra(rows):
            row = dict(rows[0])
            instant = test_m16.datetime.fromisoformat(row['received_at_utc'])
            row['received_at_utc'] = test_m16.datetime.fromtimestamp(
                instant.timestamp() + 1, test_m16.timezone.utc).isoformat()
            rows.insert(1, row)

        self.edit_receipts(extra)
        report = check.assess(self.folder)
        self.assertFalse(report['ok'])
        self.assertTrue(any('More than one message' in error for error in report['errors']))

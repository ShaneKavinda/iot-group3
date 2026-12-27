"""Synthetic audit fixtures; these tests do not establish hardware acceptance."""
from datetime import datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class StabilityEvidenceTests(unittest.TestCase):
    def setUp(self):
        with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
            spec = importlib.util.spec_from_file_location('m09', ROOT / 'pc/check_m09.py')
            self.module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.module)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name)
        self.make_fixture()

    def make_fixture(self):
        lines = ['M08 boot reset_cause=3 watchdog_reset=1',
                 'M04 time_source=ntp', 'M08 publisher=ready reconnect=enabled connected=1',
                 'Sensor: BMP280 chip_id=0x58 address=0x76',
                 'ALARM_DEMO temporary=true local_only=0']
        started = datetime(2026, 12, 24, tzinfo=timezone.utc)
        receipts = [{'event': 'subscriber_connect', 'result': 'Success',
                     'received_at_utc': started.isoformat()}]
        sequence = 0
        for second in range(630):
            active = 21 <= second < 43
            lines.append(f'elapsed_s={second} valid=true invalid_count=0 sensor_errors=0 '
                         f'error=none alarm={str(active).lower()} led_state={int(active)} '
                         'free_heap_bytes=12000')
            kinds = []
            if second in (21, 43):
                state = 'activated' if active else 'cleared'
                lines.append(f'alarm_transition={state} elapsed_s={second} led_state={int(active)}')
                kinds.append('alarm')
            if second and second % 5 == 0:
                kinds.append('telemetry')
            for kind in kinds:
                event = f's-e{second}' if kind == 'alarm' else 'none'
                lines.append(f'M07 publish_attempt session_id=s seq={sequence} '
                             f'kind={kind} event_id={event}')
                receipts.append({'valid': True, 'session_id': 's', 'seq': sequence,
                                 'kind': kind, 'event_id': event if kind == 'alarm' else None,
                                 'received_at_utc': (started + timedelta(seconds=second)).isoformat()})
                sequence += 1
            if 'telemetry' in kinds:
                lines.append('M08 diag session_id=s free_heap_bytes=10000 queued_events=0 '
                             'reconnect_count=0 connected=1')
        lines.extend(['ALARM_DEMO restored=true', 'ALARM_DEMO defaults_reloaded=true'])
        (self.out / 'device.log').write_text('\n'.join(lines))
        (self.out / 'receipts.jsonl').write_text('\n'.join(json.dumps(row) for row in receipts))
        (self.out / 'subscriber.log').write_text(
            'M07 subscriber_tls=verified\nM07 subscriber_ready\n'
            'M07 received_at_utc=2026-12-24T00:00:21+00:00 kind=alarm event_id=s-e21 alarm=True\n'
            'M07 received_at_utc=2026-12-24T00:00:43+00:00 kind=alarm event_id=s-e43 alarm=False\n')
        (self.out / 'led-observation.json').write_text(json.dumps({
            'session_id': 's', 'led_on': True, 'led_off_after_on': True,
            'observer': 'synthetic fixture', 'statement': 'Synthetic ON then OFF fixture'}))

    def replace_device(self, before, after):
        path = self.out / 'device.log'
        path.write_text(path.read_text().replace(before, after))

    def test_complete_fixture_passes(self):
        self.assertTrue(self.module.assess(self.out)['ok'])

    def test_scheduled_simulated_input_cannot_establish_real_demo_acceptance(self):
        path = self.out / 'device.log'
        path.write_text('M10_READY {"origin":"simulated"}\n' + path.read_text())
        self.assertIn('Scheduled simulated input is not a real-demo M09 run',
                      self.module.assess(self.out)['errors'])

    def test_ten_minute_run_has_120_periodic_publications(self):
        path = self.out / 'device.log'
        kept = []
        for line in path.read_text().splitlines():
            if line.startswith('elapsed_s=') and float(line.split()[0].split('=')[1]) > 601:
                break
            kept.append(line)
        kept.extend(['ALARM_DEMO restored=true', 'ALARM_DEMO defaults_reloaded=true'])
        path.write_text('\n'.join(kept))
        receipts = self.out / 'receipts.jsonl'
        rows = [json.loads(line) for line in receipts.read_text().splitlines()]
        end = datetime(2026, 12, 24, tzinfo=timezone.utc) + timedelta(seconds=600)
        rows = [row for row in rows if datetime.fromisoformat(row['received_at_utc']) <= end]
        receipts.write_text('\n'.join(json.dumps(row) for row in rows))
        report = self.module.assess(self.out)
        self.assertTrue(report['ok'], report['errors'])
        self.assertEqual(report['telemetry_received'], 120)
        self.assertEqual(report['telemetry_receive_span_s'], 595)
        self.assertEqual(report['diagnostic_count'], 120)
        path.write_text(path.read_text().replace('M08 diag ', 'missing_diag ', 1))
        self.assertFalse(self.module.assess(self.out)['ok'])

    def test_empty_and_short_sample_logs_fail(self):
        path = self.out / 'device.log'
        original = path.read_text()
        for text in ('', original.replace('elapsed_s=629', 'elapsed_s=590')):
            path.write_text(text)
            self.assertFalse(self.module.assess(self.out)['ok'])

    def test_dropped_or_duplicate_receipt_fails(self):
        path = self.out / 'receipts.jsonl'
        lines = path.read_text().splitlines()
        for rows in (lines[:-1], lines + [lines[-1]]):
            path.write_text('\n'.join(rows))
            self.assertFalse(self.module.assess(self.out)['ok'])

    def test_receipt_span_and_gaps_are_checked_independently(self):
        path = self.out / 'receipts.jsonl'
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        for row in rows:
            row['received_at_utc'] = '2026-12-24T00:00:00+00:00'
        path.write_text('\n'.join(json.dumps(row) for row in rows))
        self.assertFalse(self.module.assess(self.out)['ok'])

    def test_faults_reset_errors_and_incomplete_cleanup_fail(self):
        path = self.out / 'device.log'
        original = path.read_text()
        for before, after in (('sensor_errors=0', 'sensor_errors=1'),
                              ('connected=1', 'connected=0'),
                              ('reconnect_count=0', 'reconnect_count=1'),
                              ('free_heap_bytes=12000', 'free_heap_bytes=0'),
                              ('ALARM_DEMO restored=true', 'M08 boot reset_cause=3'),
                              ('ALARM_DEMO defaults_reloaded=true', 'Traceback')):
            with self.subTest(fault=after):
                path.write_text(original.replace(before, after))
                self.assertFalse(self.module.assess(self.out)['ok'])

    def test_alarm_and_independent_observation_are_required(self):
        path = self.out / 'device.log'
        original = path.read_text()
        self.replace_device('alarm_transition=activated', 'missing_transition=activated')
        self.assertFalse(self.module.assess(self.out)['ok'])
        path.write_text(original)
        observation = self.out / 'led-observation.json'
        observation.write_text(json.dumps({'session_id': 'other', 'led_on': True,
                                          'led_off_after_on': True}))
        self.assertFalse(self.module.assess(self.out)['ok'])
        observation.unlink()
        self.assertFalse(self.module.assess(self.out)['ok'])

    def test_unrelated_alarm_event_and_subscriber_reconnect_fail(self):
        path = self.out / 'receipts.jsonl'
        original = path.read_text()
        path.write_text(original.replace('s-e21', 'other-event'))
        self.assertFalse(self.module.assess(self.out)['ok'])
        path.write_text(original + '\n' + json.dumps({'event': 'subscriber_disconnect',
                                                     'received_at_utc': '2026-12-24T00:00:01+00:00'}))
        self.assertFalse(self.module.assess(self.out)['ok'])

    def test_decoded_alarm_state_must_match_led_transition(self):
        path = self.out / 'subscriber.log'
        path.write_text(path.read_text().replace('alarm=True', 'alarm=False'))
        self.assertFalse(self.module.assess(self.out)['ok'])

    def test_controlled_boot_can_lose_its_first_usb_line_but_not_restart(self):
        self.replace_device('M08 boot reset_cause=3 watchdog_reset=1', '')
        self.assertTrue(self.module.assess(self.out)['ok'])
        self.replace_device('ALARM_DEMO restored=true', 'M08 publisher=ready reconnect=enabled connected=1')
        self.assertFalse(self.module.assess(self.out)['ok'])


if __name__ == '__main__':
    unittest.main()

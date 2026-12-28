"""Pilot collection orchestration tests; no serial, broker or Wi-Fi operations."""
import importlib
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
    pilot = importlib.import_module('run_m19_pilots')


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.reference = self.root / 'reference'
        (self.reference / 'pcaps').mkdir(parents=True)
        (self.reference / 'pcaps/capture-lifecycle.json').write_text(json.dumps({'config': {
            'interface': 'test', 'pico_ip': '192.0.2.1', 'broker_ip': '192.0.2.2'}}))
        for module in (pilot, sys.modules['generate_schedule']):
            context = patch.object(module, 'ROOT', self.root)
            context.start()
            self.addCleanup(context.stop)
        context = patch.object(pilot, 'source_hashes', return_value=dict.fromkeys(pilot.SOURCES, 'a' * 64))
        context.start()
        self.addCleanup(context.stop)
        context = patch.object(pilot.CaptureConfig, 'validate')
        context.start()
        self.addCleanup(context.stop)

    def prepare(self):
        return pilot.prepare(self.reference, seeds=[19001, 19002], order_seed=19)

    def simulate(self, path, fail_at=None, interrupt_at=None):
        """Exercise the complete sequencing and saved-state transitions."""
        calls = []

        def controller(settings, notify):
            index = len(calls)
            calls.append(settings)
            folder = self.root / ('run_' + str(index))
            folder.mkdir()

            def run():
                saved = json.loads(path.read_text())
                self.assertEqual(len(saved['assignments']), 8)
                self.assertEqual(saved['status'], 'collecting')
                notify('output', str(folder))
                if index == interrupt_at:
                    raise KeyboardInterrupt
                return dict(status='failed' if index == fail_at else 'captured', m11_ok=index != fail_at)
            return SimpleNamespace(run=run, output=folder)

        with patch.object(pilot.ExperimentSettings, 'validate'), \
                patch.object(pilot, 'ExperimentController', side_effect=controller), \
                patch.object(pilot, 'review', side_effect=lambda folder, *args:
                    dict(session_id=folder.name)):
            result = pilot.collect(path)
        return result, calls

    def test_prepared_plan_pairs_schedules_and_records_random_order(self):
        path = self.prepare()
        plan = json.loads(path.read_text())
        self.assertEqual(plan['status'], 'planned')
        self.assertTrue(plan['excluded_from_final_evaluation'])
        self.assertFalse(plan['protocol_frozen'])
        for block in (1, 2):
            rows = [row for row in plan['assignments'] if row['block'] == block]
            self.assertEqual(sorted(row['mode'] for row in rows), sorted(pilot.DEFENSE_MODES))
            self.assertEqual(len({row['schedule_sha256'] for row in rows}), 1)
            self.assertTrue((path.parent / rows[0]['schedule_file']).exists())
        self.assertEqual(len({row['schedule_sha256'] for row in plan['assignments']}), 2)

    def test_eight_runs_use_normal_scheduled_replay_and_new_sessions(self):
        path = self.prepare()
        result, calls = self.simulate(path)
        self.assertEqual(result['status'], 'collected')
        self.assertEqual(len(calls), 8)
        self.assertEqual({row.workload_mode for row in calls}, {'scheduled'})
        self.assertEqual({row.duration_s for row in calls}, {600})
        self.assertEqual(len({row['session_id'] for row in result['assignments']}), 8)
        self.assertTrue(result['pilot_review_pending'])
        self.assertFalse(result['protocol_frozen'])
        with self.assertRaisesRegex(ValueError, 'unstarted'):
            pilot.collect(path)

    def test_failed_run_stops_and_keeps_remaining_assignments_unstarted(self):
        path = self.prepare()
        result, calls = self.simulate(path, fail_at=1)
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(len(calls), 2)
        self.assertEqual(result['assignments'][0]['status'], 'collected')
        self.assertEqual(result['assignments'][1]['status'], 'failed')
        self.assertEqual(result['assignments'][2]['status'], 'planned')

    def test_interrupt_is_saved_and_does_not_start_another_run(self):
        path = self.prepare()
        with self.assertRaises(KeyboardInterrupt):
            self.simulate(path, interrupt_at=0)
        result = json.loads(path.read_text())
        self.assertEqual(result['status'], 'interrupted')
        self.assertEqual(result['assignments'][0]['status'], 'interrupted')
        self.assertEqual(result['assignments'][1]['status'], 'planned')

    def test_used_seed_or_changed_schedule_fails_before_hardware(self):
        path = self.prepare()
        with self.assertRaisesRegex(ValueError, 'unused'):
            self.prepare()
        plan = json.loads(path.read_text())
        schedule = path.parent / plan['assignments'][0]['schedule_file']
        schedule.write_text(schedule.read_text() + '\n')
        with patch.object(pilot, 'ExperimentController') as controller, self.assertRaisesRegex(ValueError, 'changed'):
            pilot.collect(path)
        controller.assert_not_called()

    def test_collection_rejects_reused_session_id(self):
        path = self.prepare()
        calls = []

        def controller(settings, notify):
            calls.append(settings)
            return SimpleNamespace(output=self.root, run=lambda: dict(status='captured', m11_ok=True))

        with patch.object(pilot.ExperimentSettings, 'validate'), \
                patch.object(pilot, 'ExperimentController', side_effect=controller), \
                patch.object(pilot, 'review', return_value=dict(session_id='same')):
            result = pilot.collect(path)
        self.assertEqual(len(calls), 2)
        self.assertEqual(result['status'], 'failed')
        self.assertIn('reused', result['error'])

    def test_review_dispatches_existing_mode_audits_and_detects_capture_tampering(self):
        path = self.prepare()
        plan = json.loads(path.read_text())
        folder = self.root / 'review'
        (folder / 'pcaps').mkdir(parents=True)
        (folder / 'metadata_only').mkdir()
        (folder / 'summary.json').write_text('{"ok": true, "session_id": "new"}')
        quality = {'ok': True}
        for name, key in (('pcaps/traffic.pcapng', 'capture_sha256'),
                          ('metadata_only/packets.csv', 'metadata_sha256')):
            (folder / name).write_bytes(b'synthetic test artifact')
            quality[key] = hashlib.sha256((folder / name).read_bytes()).hexdigest()
        (folder / 'pcaps/quality-report.json').write_text(json.dumps(quality))
        for row in plan['assignments'][:4]:
            (folder / 'manifest.json').write_text(json.dumps(dict(deployed_sha256=plan['source_sha256'],
                schedule_sha256=row['schedule_sha256'], defense_mode=row['mode'])))
            with patch.object(pilot, 'audit_run', return_value={}) as padded, \
                    patch.object(pilot.check_m16, 'assess', return_value={'ok': True}) as fixed, \
                    patch.object(pilot.check_m17, 'assess', return_value={'ok': True}) as combined:
                result = pilot.review(folder, row['mode'], plan, row)
            self.assertTrue(result['pilot_review_pending'])
            self.assertFalse(result['protocol_frozen'])
            self.assertEqual(padded.call_count, int(row['mode'] in ('B0', 'D1')))
            self.assertEqual(fixed.call_count, int(row['mode'] == 'D2'))
            self.assertEqual(combined.call_count, int(row['mode'] == 'D3'))
        (folder / 'pcaps/traffic.pcapng').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            pilot.review(folder, row['mode'], plan, row)

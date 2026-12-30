"""Synthetic M23 comparisons and output integrity; no real test labels."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pc'))
import check_m23
import m20_common as common
import m23_comparison as comparison
import run_m23 as runner
from train_attacker import seal


def fixture():
    """Construct eight matched blocks with different train/test cost patterns."""
    entries, records = [], []
    additive = ('real_sensor_samples valid_real_sensor_samples invalid_real_sensor_samples '
        'genuine_publish_attempts sent_genuine_messages publish_failures_logged '
        'delivered_unique_messages reading_bearing_delivered_messages telemetry_receipts alarm_receipts '
        'invalid_receipts failed_on_device lost_after_send unexpected_receipts duplicate_message_ids '
        'actual_events events_missing unexpected_event_ids duplicate_event_receipts explicit_queue_drops '
        'missed_slots stale_telemetry_slots reconnect_successes reconnect_attempts_logged '
        'disconnected_diagnostic_samples runtime_restarts_detected tracebacks_logged').split()
    for block in range(8):
        split = 'train' if block < 4 else 'validation' if block < 6 else 'test'
        for i, mode in enumerate(comparison.MODES):
            identity = dict(assignment_id=f'b{block}_{mode}', block_id=f'b{block}', mode=mode,
                split=split, session_id=f'PRIVATE-session-{block}-{mode}',
                schedule_sha256=f'PRIVATE-schedule-{block}', accepted_manifest_sha256=f'manifest-{block}-{mode}')
            entries.append(identity)
            reliability = dict.fromkeys(additive, 0)
            reliability.update(sent_genuine_messages=10, delivered_unique_messages=10,
                actual_events=2, event_bijection_verified=True, reset_cause_observations=None,
                min_sampled_free_heap_bytes=64 + i)
            value = (100 if i == 0 else 90) if split == 'test' else (100 if i == 0 else 150)
            records.append(dict(**identity, bandwidth=dict(start_s=15, end_s=615, duration_s=600,
                byte_layer='IPv4 total length', primary=dict(ipv4_bytes=value),
                whole_capture=dict(ipv4_bytes=value + 10)), reliability=reliability,
                continuous_ticks_verified=True, latency=dict(
                    latency_ms=dict(median=10 + i, p95=12 + i),
                    observations=[dict(latency_ms=10 + i, lower_ms=9 + i, upper_ms=11 + i,
                                       uncertainty_ms=1)])))
    from attacker_metrics import metrics
    import numpy as np
    good = metrics(np.array([0, 0, 0, 1]), np.array([0, 0, 0, 1]))
    weak = metrics(np.array([0, 0, 0, 1]), np.array([1, 1, 1, 1]))
    modes = {}
    names = ('rule', 'logistic_count_timing', 'logistic_size', 'logistic_combined', 'majority', 'schedule_position')
    for i, mode in enumerate(comparison.MODES):
        selected = 'logistic_combined' if mode == 'D2' else 'rule'
        models = {name: dict(pooled=deepcopy(weak if i else good), per_session={
            r['assignment_id']: deepcopy(weak if i else good) for r in entries
            if r['mode'] == mode and r['split'] == 'test'}) for name in names}
        modes[mode] = dict(primary=selected, models=models,
            random_reference=dict(pooled={key: dict(mean=.25 if key == 'f1' else .5)
                                         for key in ('f1', 'balanced_accuracy')}))
    return dict(records=entries), dict(records=records), dict(modes=modes)


class ComparisonTests(unittest.TestCase):
    """Validate scientific scopes and malformed evidence handling."""

    def setUp(self):
        self.dataset, self.costs, self.evaluation = fixture()

    def test_scopes_gain_and_nulls(self):
        joined, public = comparison.compare(self.dataset, self.costs, self.evaluation)
        self.assertEqual(len(joined), 32)
        self.assertEqual(public['inference']['D2']['primary'], 'logistic_combined')
        self.assertEqual(public['costs']['all']['D1']['sessions'], 8)
        test = public['costs']['test']['D1']
        self.assertEqual(test['sessions'], 2)
        self.assertEqual(test['paired_overhead_percent']['mean'], -10)
        self.assertEqual(test['ratio_of_totals_overhead_percent'], -10)
        self.assertEqual(public['costs']['all']['D1']['paired_overhead_percent']['mean'], 35)
        self.assertEqual(public['privacy_gain']['D1']['balanced_accuracy_reduction_pp'], 50)
        self.assertIsNone(test['reliability']['distinct_delivered_sensor_samples'])
        self.assertNotIn('PRIVATE', json.dumps(public))

    def test_negative_privacy_gain_is_retained(self):
        self.evaluation['modes']['B0']['models']['rule']['pooled']['f1'] = .1
        _, public = comparison.compare(self.dataset, self.costs, self.evaluation)
        self.assertLess(public['privacy_gain']['D1']['f1_reduction_pp'], 0)

    def test_bad_joins_and_measurements_fail(self):
        changes = [lambda: self.costs['records'].pop(),
            lambda: self.costs['records'].__setitem__(0, deepcopy(self.costs['records'][1])),
            lambda: self.costs['records'][0].__setitem__('schedule_sha256', 'wrong'),
            lambda: self.costs['records'][0]['bandwidth'].__setitem__('end_s', 616),
            lambda: self.costs['records'][0]['latency'].__setitem__('observations', []),
            lambda: self.evaluation['modes']['B0']['models']['rule']['per_session'].pop('b6_B0')]
        for change in changes:
            with self.subTest(change=change):
                self.dataset, self.costs, self.evaluation = fixture()
                change()
                with self.assertRaises((ValueError, KeyError)):
                    comparison.compare(self.dataset, self.costs, self.evaluation)


class PipelineTests(unittest.TestCase):
    """Exercise the saved run and checker with synthetic upstream audits."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='m23-test-', dir=common.ROOT / 'data')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def test_render_and_rebuild_then_reject_changed_outputs(self):
        dataset, costs, evaluation = fixture()
        records, public = comparison.compare(dataset, costs, evaluation)
        output = self.root / 'public'
        hashes = runner.publish(public, records, output)
        self.assertEqual(len(hashes), 15)
        rebuilt = runner.publish(public, records, self.root / 'rebuilt')
        self.assertEqual(hashes, rebuilt)
        for name in comparison.design()['required_figures']:
            self.assertTrue((output / (name + '.png')).read_bytes().startswith(b'\x89PNG'))
            text = (output / (name + '.svg')).read_text(encoding='utf-8')
            self.assertNotIn('PRIVATE', text)
            self.assertIn('<svg', text)
        with self.assertRaises(FileExistsError):
            runner.publish(public, records, output)

    def test_saved_pipeline_audit_tampering_and_overwrite(self):
        public_temp = tempfile.TemporaryDirectory(prefix='m23-test-', dir=common.ROOT / 'results')
        self.addCleanup(public_temp.cleanup)
        output, public_output = self.root / 'run', Path(public_temp.name) / 'published'
        data = fixture()
        audits = {'m21': {'ok': True}, 'm22': {'ok': True}}
        dataset_path = self.root / 'dataset.json'
        common.store(dataset_path, data[0])
        bindings = dict(dataset=dict(path=str(dataset_path), sha256=common.sha(dataset_path)))
        loaded = (*data, bindings, audits)

        def fake_render(public, records, folder):
            for name in comparison.design()['required_figures']:
                for ext in comparison.design()['plots']['formats']:
                    (folder / (name + '.' + ext)).write_text(name, encoding='utf-8')

        with patch.object(runner, 'load_inputs', return_value=loaded), patch.object(runner, 'render', fake_render):
            runner.analyze(self.root / 'm21', self.root / 'm22', output, public_output)
            self.assertTrue(check_m23.assess(output)['gate4_passed'])
            with self.assertRaisesRegex(ValueError, 'overwrite'):
                runner.analyze(self.root / 'm21', self.root / 'm22', output, public_output)
            target = public_output / 'inference.csv'
            original = target.read_bytes()
            target.write_bytes(original + b'altered')
            self.assertFalse(check_m23.assess(output)['ok'])
            target.write_bytes(original)
            (public_output / 'extra.txt').write_text('unexpected', encoding='utf-8')
            self.assertFalse(check_m23.assess(output)['ok'])
            (public_output / 'extra.txt').unlink()
            for field, value in (('source_sha256', {}), ('versions', {}), ('inputs', {'changed': 1})):
                path = output / 'analysis-manifest.json'
                original_manifest = common.read(path)
                changed = deepcopy(original_manifest)
                changed[field] = value
                common.store(path, changed)
                seal(path)
                self.assertFalse(check_m23.assess(output)['ok'])
                common.store(path, original_manifest)
                seal(path)
            report = output / 'comparisons.json'
            report.write_text('[]', encoding='utf-8')
            seal(report)  # Resealing cannot bypass the manifest binding.
            self.assertFalse(check_m23.assess(output)['ok'])

    def test_load_inputs_requires_fresh_audits(self):
        for folder in ('m21', 'm22'):
            (self.root / folder).mkdir()
        for folder, name in (('m21', 'test-report.json'), ('m22', 'cost-report.json'),
                             ('m22', 'analysis-manifest.json')):
            path = self.root / folder / name
            common.store(path, {})
            seal(path)
        bad = dict(ok=False, milestone_complete=False, errors=['synthetic tampering'])
        good = dict(ok=True, milestone_complete=True, errors=[])
        with patch.object(runner.check_m21, 'assess', return_value=bad) as fresh21, \
                patch.object(runner.check_m22, 'assess', return_value=good) as fresh22:
            with self.assertRaisesRegex(ValueError, 'audit failed'):
                runner.load_inputs(self.root / 'm21', self.root / 'm22')
            fresh21.assert_called_once()
            fresh22.assert_called_once()


if __name__ == '__main__':
    unittest.main()

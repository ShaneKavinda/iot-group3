"""M22 synthetic accounting, evidence boundaries and immutable rebuild tests."""
import copy
from datetime import datetime, timezone
import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
    metrics = importlib.import_module('m22_metrics')
    runner = importlib.import_module('run_m22')
    auditor = importlib.import_module('check_m22')


def store(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')


def evidence():
    records = [dict(record_type='M10_READY'), dict(record_type='M10_SAMPLE', valid=True,
        real_temp_c=20, real_pressure_pa=100000), dict(record_type='M10_EVENT', event_id='e1')]
    lines = ['elapsed_s=0.0 free_heap_bytes=64',
        'M08 diag session_id=s free_heap_bytes=128 reconnect_count=0 connected=1',
        'M09 capture_complete=true', 'M09 restored_config=true led_commanded=off']
    receipts, subscriber = [], []
    for seq, kind in enumerate(('telemetry', 'alarm')):
        event = None if kind == 'telemetry' else 'e1'
        at = datetime.fromtimestamp(100 + seq / 10, timezone.utc).isoformat()
        receipts.append(dict(received_at_utc=at, session_id='s', seq=seq, kind=kind,
            topic='t', device_id='p', payload_bytes=100, retained=False, valid=True, event_id=event))
        lines += ['M07 publish_attempt session_id=s seq={} kind={} topic=t qos=0 payload_bytes=100 event_id={}'.format(seq, kind, event or 'none'),
                  'M07 publish_result=call_returned session_id=s seq={}'.format(seq)]
        subscriber.append('M07 received_at_utc={} session_id=s seq={} kind={} topic=t device_id=p retained=False event_id={}'.format(at, seq, kind, event or 'none'))
    return records, receipts, lines, subscriber


def cost_record(block, mode):
    records, receipts, lines, _ = evidence()
    delays = metrics.latency([dict(event_id='e1', onset_epoch_s=100, uncertainty_s=.02, transition='activated')],
                            receipts, 0, 15, 615, .000001)
    wire = metrics.bandwidth([dict(direction='pico_to_broker', timestamp_s='20', ip_length_bytes=1000,
                                  tcp_payload_bytes=900, retransmission=0)], 15, 615)
    wire['primary']['ipv4_bytes'] = dict(B0=1000, D1=1100, D2=800, D3=900)[mode]
    return dict(block_id=block, mode=mode, assignment_id=block + '_' + mode,
        schedule_sha256=block, split='train', bandwidth=wire, latency=delays,
        reliability=metrics.reliability(records, receipts, lines, 's'), continuous_ticks_verified=True,
        source_artifacts={})


class AccountingTests(unittest.TestCase):
    def test_direction_layer_half_open_boundaries_and_retransmissions(self):
        rows = [dict(direction=d, timestamp_s=t, ip_length_bytes=b, tcp_payload_bytes=p, retransmission=r)
                for d, t, b, p, r in [('pico_to_broker', '14.999', 10, 0, 0),
                    ('pico_to_broker', '15', 40, 0, 0), ('broker_to_pico', '20', 99, 50, 0),
                    ('pico_to_broker', '614.999', 100, 60, 1), ('pico_to_broker', '615', 20, 0, 0)]]
        report = metrics.bandwidth(rows, 15, 615)
        self.assertEqual(report['primary'], dict(ipv4_bytes=140, packets=2, retransmitted_packets=1, tcp_payload_bytes=60))
        self.assertEqual(report['whole_capture']['ipv4_bytes'], 170)
        self.assertEqual(report['duration_s'], 600)

    def test_common_clock_latency_linear_p95_and_uncertainty(self):
        events = [dict(event_id=str(i), transition='activated', onset_epoch_s=100 + i, uncertainty_s=.02)
                  for i in range(3)]
        receipts = [dict(valid=True, kind='alarm', event_id=str(i),
            received_at_utc=datetime.fromtimestamp(100 + i + delay, timezone.utc).isoformat())
            for i, delay in enumerate((.1, .2, .3))]
        result = metrics.latency(events, receipts, 0, 15, 615, .000001)
        self.assertAlmostEqual(result['latency_ms']['median'], 200)
        self.assertAlmostEqual(result['latency_ms']['p95'], 290)
        self.assertAlmostEqual(result['max_uncertainty_ms'], 20.001)
        self.assertAlmostEqual(result['observations'][0]['lower_ms'], 79.999)

    def test_exact_capture_epoch_string_is_supported(self):
        event = dict(event_id='e1', transition='activated', onset_epoch_s=100, uncertainty_s=.02)
        _, receipts, _, _ = evidence()
        result = metrics.latency([event], receipts, '80.000000000', 15, 615, .000001)
        self.assertAlmostEqual(result['latency_ms']['median'], 100)

    def test_small_negative_latency_preserved_but_impossible_order_rejected(self):
        events = [dict(event_id='e1', transition='activated', onset_epoch_s=100.11, uncertainty_s=.02)]
        _, receipts, _, _ = evidence()
        result = metrics.latency(events, receipts, 0, 15, 615, .000001)
        self.assertAlmostEqual(result['latency_ms']['median'], -10)
        events[0]['onset_epoch_s'] = 101
        with self.assertRaisesRegex(ValueError, 'precedes'):
            metrics.latency(events, receipts, 0, 15, 615, .000001)

    def test_receipt_after_interval_keeps_onset_attribution(self):
        event = dict(event_id='e1', transition='cleared', onset_epoch_s=614.9, uncertainty_s=.02)
        receipt = dict(valid=True, kind='alarm', event_id='e1',
                       received_at_utc=datetime.fromtimestamp(616, timezone.utc).isoformat())
        report = metrics.latency([event], [receipt], 0, 15, 615, .000001)
        self.assertAlmostEqual(report['latency_ms']['median'], 1100)
        event['onset_epoch_s'] = 615
        self.assertEqual(metrics.latency([event], [receipt], 0, 15, 615, .000001)['events_outside_primary_interval'], 1)

    def test_duplicate_and_missing_alarm_receipts_fail(self):
        event = dict(event_id='e1', transition='activated', onset_epoch_s=100, uncertainty_s=.02)
        _, receipts, _, _ = evidence()
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            metrics.latency([event], receipts + [receipts[-1]], 0, 15, 615, .000001)
        with self.assertRaisesRegex(ValueError, 'lacks'):
            metrics.latency([event], receipts[:-1], 0, 15, 615, .000001)

    def test_receipt_timestamp_and_payload_tampering_fail(self):
        _, receipts, lines, subscriber = evidence()
        metrics.corroborate(receipts, subscriber, lines, 's')
        altered = copy.deepcopy(receipts)
        altered[0]['received_at_utc'] = altered[1]['received_at_utc']
        with self.assertRaisesRegex(ValueError, 'timestamps'):
            metrics.corroborate(altered, subscriber, lines, 's')
        altered = copy.deepcopy(receipts)
        altered[0]['payload_bytes'] = 321
        with self.assertRaisesRegex(ValueError, 'contract'):
            metrics.corroborate(altered, subscriber, lines, 's')

    def test_reliability_heap_counts_and_missing_instrumentation(self):
        records, receipts, lines, _ = evidence()
        result = metrics.reliability(records, receipts, lines, 's')
        self.assertEqual(result['min_sampled_free_heap_bytes'], 64)
        self.assertEqual(result['valid_real_sensor_samples'], 1)
        self.assertEqual(result['sent_genuine_messages'], 2)
        self.assertEqual(result['delivery_rate_percent'], 100)
        self.assertTrue(result['event_bijection_verified'])
        self.assertIsNone(result['distinct_delivered_sensor_samples'])
        self.assertIsNone(result['reset_cause_observations'])
        self.assertIsNone(result['merged_event_counter'])
        missing = metrics.reliability(records, receipts[:-1], lines, 's')
        self.assertEqual(missing['lost_after_send'], 1)
        self.assertEqual(missing['events_missing'], 1)
        self.assertFalse(missing['event_bijection_verified'])

    def test_initial_watchdog_boot_flag_is_not_a_runtime_reset(self):
        records, receipts, lines, _ = evidence()
        lines.insert(0, 'M08 boot reset_cause=3 watchdog_reset=1')
        result = metrics.reliability(records, receipts, lines, 's')
        self.assertEqual(result['runtime_restarts_detected'], 0)
        self.assertEqual(result['watchdog_boot_flags'], [1])

    def test_matched_overhead_and_negative_values(self):
        block = [cost_record('block_1', mode) for mode in ('B0', 'D1', 'D2', 'D3')]
        result = {r['mode']: r for r in metrics.paired(block)}
        self.assertEqual(result['D1']['overhead_percent'], 10)
        self.assertEqual(result['D2']['overhead_percent'], -20)
        self.assertEqual(result['D3']['overhead_bytes'], -100)
        for field in ('schedule_sha256', 'split'):
            changed = copy.deepcopy(block)
            changed[0][field] = 'different'
            with self.assertRaisesRegex(ValueError, 'Matched baseline'):
                metrics.paired(changed)
        with self.assertRaisesRegex(ValueError, 'exactly one'):
            metrics.paired(block[1:])


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / 'data')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state_path = self.root / 'state.json'
        self.dataset = self.root / 'dataset'
        self.run = self.root / 'run'
        store(self.state_path, {'synthetic': True})
        store(self.dataset / 'dataset-manifest.json', {'synthetic': True})
        self.records = [cost_record('block_' + str(b), mode)
                        for b in range(8) for mode in ('B0', 'D1', 'D2', 'D3')]
        self.state = dict(assignments=[dict(assignment_id=r['assignment_id'], block_id=r['block_id'], mode=r['mode'])
                                       for r in self.records])
        self.protocol = runner.common.read(runner.PROTOCOL)
        self.fixture_sources = {'synthetic': 'source-hash'}
        for context in (
                patch.object(runner, 'inputs', return_value=(self.state, {}, dict(records=self.state['assignments']))),
                patch.object(runner, 'design', return_value=self.protocol),
                patch.object(runner, 'sources', return_value=self.fixture_sources),
                patch.object(runner.subprocess, 'check_output', return_value='synthetic\n'),
                patch.object(runner, 'session_cost', side_effect=lambda p, s, r, e, o:
                    copy.deepcopy(next(c for c in self.records if c['assignment_id'] == r['assignment_id'])))):
            context.start()
            self.addCleanup(context.stop)

    def simulate(self):
        return runner.analyze(self.state_path, self.dataset, self.run)

    def test_build_32_sessions_and_independent_rebuild(self):
        result = self.simulate()
        self.assertEqual(len(result['records']), 32)
        self.assertEqual(len(result['pairs']), 32)
        self.assertEqual(result['modes']['D2']['paired_overhead_percent']['mean'], -20)
        self.assertEqual(result['modes']['B0']['reliability']['delivered_unique_messages'], 16)
        audited = auditor.assess(self.run)
        self.assertTrue(audited['ok'], audited['errors'])
        self.assertTrue(audited['milestone_complete'])
        with self.assertRaises(FileExistsError):
            self.simulate()

    def test_report_and_source_tampering_fail(self):
        self.simulate()
        with patch.object(runner, 'sources', return_value={'changed': 'hash'}):
            self.assertFalse(auditor.assess(self.run)['ok'])
        path = self.run / 'cost-report.json'
        document = runner.common.read(path)
        document['modes']['B0']['primary_ipv4_bytes']['mean'] += 1
        store(path, document)
        self.assertFalse(auditor.assess(self.run)['ok'])

    def test_changed_receipt_seal_is_detected_by_rebuild(self):
        receipt = self.root / 'receipts.jsonl'
        receipt.write_text('original\n', encoding='utf-8')
        for record in self.records:
            record['source_artifacts'] = dict(receipts=dict(path=str(receipt), sha256=runner.common.sha(receipt)))
        self.simulate()
        receipt.write_text('changed\n', encoding='utf-8')
        self.assertFalse(auditor.assess(self.run)['ok'])

    def test_changed_accepted_state_hash_fails(self):
        self.simulate()
        store(self.state_path, {'changed': True})
        self.assertFalse(auditor.assess(self.run)['ok'])

    def test_partial_or_failed_run_cannot_be_audited(self):
        self.run.mkdir()
        store(self.run / 'protocol.json', self.protocol)
        self.assertFalse(auditor.assess(self.run)['ok'])

    def test_actual_input_binding_rejects_an_unaccepted_dataset(self):
        # Exercise the real input gate with an isolated fake acceptance summary.
        with patch.object(runner, 'inputs', self.input_gate), \
                patch.object(runner.common, 'load_state', return_value=(self.state, {}, None)), \
                patch.object(runner, 'ROOT', self.root):
            store(self.root / 'results/m20_summary.json', dict(ok=False))
            with self.assertRaisesRegex(ValueError, 'accepted M20'):
                runner.inputs(self.state_path, self.dataset)

    input_gate = staticmethod(runner.inputs)


if __name__ == '__main__':
    unittest.main()

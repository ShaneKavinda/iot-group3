"""M12 host tests. Synthetic packet/evidence fixtures do not validate hardware."""
import copy
import csv
from decimal import Decimal
import importlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_m10 as m10_simulation

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
    windows = importlib.import_module('make_windows')
    labels = importlib.import_module('label_windows')
    dataset = importlib.import_module('build_dataset')
    metadata = importlib.import_module('extract_metadata')
PROTOCOL_PATH = ROOT / 'experiments/phase2_protocol.json'


def packet(timestamp, direction='pico_to_broker', length=60, payload=0, flags=16, **changes):
    return dict(timestamp_s=str(timestamp), flow_id='flow_0001', direction=direction,
                ip_length_bytes=length, tcp_payload_bytes=payload, tcp_flags=flags,
                retransmission=0, **changes)


def event(onset, uncertainty=0, **changes):
    result = dict(session_id='s', event_id='e', transition='activated',
                  onset_epoch_s=str(Decimal(1000) + Decimal(str(onset))), uncertainty_s=uncertainty)
    result.update(changes)
    return result


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.protocol = windows.load_protocol(PROTOCOL_PATH)
        self.packets = [packet(0, flags=2), packet(615)]

    def test_half_open_edges_and_empty_windows(self):
        self.packets[1:1] = [packet('14.999999999'), packet(15), packet('19.999999999'),
                              packet(20), packet('614.999999999')]
        result, start = windows.make_windows(self.packets, self.protocol)
        self.assertEqual(start, 15)
        self.assertEqual(len(result), 120)
        self.assertEqual([result[i]['pico_to_broker_packet_count'] for i in (0, 1, 119)], [2, 1, 1])
        empty = result[2]
        for key in ('packet_count', 'ip_bytes', 'tcp_payload_bytes', 'burst_count', 'burst_max_packets'):
            self.assertEqual(empty['pico_to_broker_' + key], 0)
        for key in ('ip_length_mean_bytes', 'ip_length_std_bytes', 'ip_length_max_bytes',
                    'interarrival_mean_s', 'interarrival_std_s'):
            self.assertIsNone(empty['pico_to_broker_' + key])

    def test_statistics_directions_bursts_and_retransmissions(self):
        self.packets[1:1] = [packet(15, length=100, payload=60), packet('15.25', length=200, payload=160),
                              packet('15.500000001', length=300, payload=260),
                              dict(packet(16, 'broker_to_pico', length=40), retransmission=1)]
        rows, _ = windows.make_windows(self.packets, self.protocol)
        first = rows[0]
        self.assertEqual(first['pico_to_broker_ip_bytes'], 600)
        self.assertEqual(first['pico_to_broker_tcp_payload_bytes'], 480)
        self.assertEqual(first['pico_to_broker_ip_length_mean_bytes'], 200)
        self.assertAlmostEqual(first['pico_to_broker_ip_length_std_bytes'], (20000 / 3) ** 0.5)
        self.assertEqual(first['pico_to_broker_burst_count'], 2)
        self.assertEqual(first['pico_to_broker_burst_max_packets'], 2)
        self.assertAlmostEqual(first['pico_to_broker_interarrival_mean_s'], .2500000005)
        self.assertEqual(first['broker_to_pico_ip_bytes'], 40)
        self.assertEqual(first['broker_to_pico_ip_length_std_bytes'], 0)
        self.assertIsNone(first['broker_to_pico_interarrival_mean_s'])

    def test_incomplete_or_reconnected_metadata_rejected(self):
        cases = [[], [packet(1, flags=2), packet(615)], [packet(0), packet(615)],
                 [packet(0, flags=18), packet(615)], [packet(0, flags=2), packet('614.999999999')],
                 [packet(0, flags=2), dict(packet(615), flow_id='flow_0002')]]
        for packets in cases:
            with self.subTest(packets=packets), self.assertRaises(ValueError):
                windows.make_windows(packets, self.protocol)

    def test_feature_loader_drops_identifiers_and_rejects_leakage(self):
        rows, _ = windows.make_windows(self.packets, self.protocol)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'windows.csv'
            windows.write_features(path, rows)
            loaded = windows.read_features(path)
            self.assertEqual(len(loaded), 120)
            self.assertEqual(len(loaded[0]), 20)
            self.assertEqual(loaded[0][0], 0)
            self.assertIsNone(loaded[0][3])
            for name in ('label', 'session_id', 'seed', 'timestamp_s', 'mode', 'origin'):
                with path.open('w', newline='') as destination:
                    writer = csv.DictWriter(destination, fieldnames=(*windows.WINDOW_COLUMNS, name))
                    writer.writeheader()
                    writer.writerow(dict(rows[0], **{name: 1}))
                with self.assertRaisesRegex(ValueError, 'forbidden'):
                    windows.read_features(path)
            for changes in ({'window_id': 9}, {'pico_to_broker_packet_count': None},
                            {'pico_to_broker_ip_bytes': float('nan')}):
                path.unlink()
                windows.write_features(path, [dict(rows[0], **changes)])
                with self.assertRaises(ValueError):
                    windows.read_features(path)
        self.assertEqual(windows.feature_schema(self.protocol), windows.feature_schema(self.protocol))


class LabelTests(unittest.TestCase):
    def setUp(self):
        self.protocol = windows.load_protocol(PROTOCOL_PATH)

    def test_edges_and_zero_uncertainty(self):
        events = [event(value, event_id=str(index)) for index, value in enumerate((14, 15, 20, 614.999, 615))]
        result = labels.label_windows(events, 's', 1000, Decimal(15), self.protocol)
        self.assertEqual([row['window_id'] for row in result if row['label'] == 1], [0, 1, 119])
        self.assertFalse(any(row['ambiguous'] for row in result))
        self.assertEqual(labels.prevalence(result)['positive'], 3)

    def test_uncertainty_excludes_both_sides_and_interval_endpoints(self):
        for onset, uncertainty, expected in ((20, .1, [0, 1]), (19.9, .1, [0, 1]),
                                              (20.1, .1, []), (14.9, .1, [0]),
                                              (615, .1, [119]), (22.5, .5, [])):
            with self.subTest(onset=onset):
                result = labels.label_windows([event(onset, uncertainty)], 's', 1000, Decimal(15), self.protocol)
                self.assertEqual([row['window_id'] for row in result if row['ambiguous']], expected)
                self.assertTrue(all(row['label'] is None for row in result if row['ambiguous']))
        result = labels.label_windows([event(20, .1), event(17, event_id='safe')], 's', 1000, Decimal(15), self.protocol)
        self.assertIsNone(result[0]['label'])  # Exclusion policy also applies when another onset is certain.
        self.assertEqual(labels.prevalence(result)['ambiguous_excluded'], 2)

    def test_invalid_or_mixed_events_rejected(self):
        cases = [[event(20, .50001)], [event(20, -1)], [event(20, float('nan'))],
                 [event(float('inf'))], [event(20, session_id='other')],
                 [event(20, transition='planned')], [event(20), event(21)]]
        for events in cases:
            with self.subTest(events=events), self.assertRaises(ValueError):
                labels.label_windows(events, 's', 1000, Decimal(15), self.protocol)


class DatasetTests(unittest.TestCase):
    def setUp(self):
        (ROOT / 'data').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / 'data')
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name)
        self.plan = self.output / 'reservation'
        with patch.object(dataset.time, 'time', return_value=1798113500):
            self.reserved = dataset.reserve(self.plan, PROTOCOL_PATH, list(range(101, 111)))
        self.protocol = windows.load_protocol(PROTOCOL_PATH)

    def simulate_session(self, assignment):
        session = self.output / assignment['assignment_id']
        private = session / 'events_private'
        private.mkdir(parents=True)
        document = dataset.load(self.plan / assignment['schedule_file'])
        fixture = SimpleNamespace(output=session, private=private, document=document)
        report, _, _ = m10_simulation.M10Tests.simulate(fixture)
        self.assertTrue(report['ok'], report['errors'])
        identifier = assignment['assignment_id']
        origin = 1798113598 + (0 if assignment['split'] == 'pilot' else 1000)
        for path in [session / 'device.log', session / 'receipts.jsonl',
                     private / 'device-private.jsonl', private / 'sync.jsonl']:
            text = path.read_text().replace('"session"', f'"{identifier}"')
            text = text.replace('session-e', identifier + '-e').replace('session_id=session ', f'session_id={identifier} ')
            path.write_text(text)
        reference_path = private / 'host-clock.json'
        reference = json.loads(reference_path.read_text())
        reference['epoch_s'] = origin + 2
        reference_path.write_text(json.dumps(reference))
        (session / 'manifest.json').write_text(json.dumps({
            'event_origin': 'simulated', 'schedule_sha256': assignment['schedule_sha256']}))
        packet_path = session / 'metadata_only/packets.csv'
        packet_path.parent.mkdir()
        packets = [packet(0, flags=2)] + [packet(second) for second in range(1, 631)]
        with packet_path.open('w', newline='') as destination:
            writer = csv.DictWriter(destination, fieldnames=metadata.COLUMNS)
            writer.writeheader()
            writer.writerows(packets)
        capture = session / 'pcaps/traffic.pcapng'
        capture.parent.mkdir()
        capture.write_bytes(b'SYNTHETIC fixture; not a validated physical capture')
        quality = dict(ok=True, schema=list(metadata.COLUMNS), metadata_sha256=dataset.digest(packet_path),
                       capture_sha256=dataset.digest(capture), packets_dropped=0, excluded_frames=0,
                       truncated_frames=0, missing_segments=0, fragmented_packets=0,
                       reconnect_flows=0, flow_count=1, selected_frames=len(packets), tls={'ok': True},
                       capture_epoch_origin_s=str(origin), lifecycle=dict(
                           state='closed', recording_complete=True, ready_observed=True, forced_stop=False,
                           stop_requested=True, returncode=0, started_epoch_s=origin - 8,
                           finished_epoch_s=origin + 642))
        (capture.parent / 'quality-report.json').write_text(json.dumps(quality))
        return session

    def test_reservation_lock_and_seed_order(self):
        plan, protocol = dataset.load_plan(self.plan)
        self.assertEqual([row['seed'] for row in plan['assignments']], list(range(101, 111)))
        self.assertEqual([row['split'] for row in plan['assignments']], ['pilot'] * 2 + ['train'] * 4 + ['validation'] * 2 + ['test'] * 2)
        with self.assertRaises(FileExistsError):
            dataset.reserve(self.plan, PROTOCOL_PATH, list(range(101, 111)))
        with self.assertRaisesRegex(ValueError, 'distinct'):
            dataset.reserve(self.output / 'bad', PROTOCOL_PATH, [1] * 10)
        path = self.plan / 'split-manifest.json'
        path.write_text(path.read_text() + '\n')
        with self.assertRaisesRegex(ValueError, 'Locked'):
            dataset.load_plan(self.plan)

    def test_split_leakage_by_each_identity_rejected(self):
        for key in ('seed', 'schedule_sha256', 'realized_sha256', 'schedule_family'):
            assignments = copy.deepcopy(self.reserved['assignments'])
            assignments[-1][key] = assignments[2][key]
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'leakage'):
                dataset.validate_assignments(assignments, self.protocol)
        first = dataset.generate(1)
        paired = copy.deepcopy(first)
        paired['seed'] = 2
        for key in ('on_c', 'off_c', 'high_c', 'low_c'):
            paired[key] += 1
        for row in paired['steps']:
            row['temp_c'] += 1
        self.assertEqual(dataset.schedule_identity(first), dataset.schedule_identity(paired))

    def test_complete_synthetic_dataset_runtime_and_reproduction(self):
        bindings = {row['assignment_id']: str(self.simulate_session(row)) for row in self.reserved['assignments']}
        first = dataset.build(self.plan, bindings, self.output / 'dataset')
        self.assertTrue(first['ok'])
        self.assertFalse(first['accepted_for_training'])  # Pilot rules have not been frozen.
        self.assertTrue(first['split_disjointness_verified'])
        self.assertFalse(first['preprocessing_fitted'])
        self.assertEqual(len(first['sessions']), 10)
        for split in dataset.SPLITS:
            self.assertGreater(first['splits'][split]['positive'], 0)
            self.assertGreater(first['splits'][split]['negative'], 0)
        second = dataset.build(self.plan, bindings, self.output / 'reproduction')
        self.assertEqual(first, second)
        features = self.output / 'dataset/test/test_01/metadata_only/windows.csv'
        model_values = windows.read_features(features)
        self.assertEqual(len(model_values), 120)
        self.assertEqual(len(model_values[0]), len(windows.FEATURE_COLUMNS))
        with self.assertRaises(FileExistsError):
            dataset.build(self.plan, bindings, self.output / 'dataset')
        # The audit recomputes ground truth instead of trusting stale derived labels.
        source = Path(bindings['test_01']) / 'events_private/events.jsonl'
        source.write_text('invalid stale derived labels')
        self.assertEqual(first, dataset.build(self.plan, bindings, self.output / 'fresh-labels'))
        pilot_bindings = {key: value for key, value in bindings.items() if key.startswith('pilot_')}
        frozen_path = self.output / 'frozen'
        with patch.object(dataset.time, 'time', return_value=1798114300):
            frozen = dataset.freeze(self.plan, pilot_bindings, frozen_path,
                                    'Synthetic pilot feasibility test; no hardware acceptance.')
        accepted = dataset.build(frozen_path, bindings, self.output / 'frozen-dataset')
        self.assertTrue(accepted['accepted_for_training'])
        self.assertEqual(frozen['assignments'], self.reserved['assignments'])
        with patch.object(dataset.time, 'time', return_value=1798116000):
            dataset.freeze(self.plan, pilot_bindings, self.output / 'late-freeze', 'Synthetic late review')
        with self.assertRaisesRegex(ValueError, 'predates split reservation'):
            dataset.build(self.output / 'late-freeze', bindings, self.output / 'retrospective-holdout')
        # Changing already-reviewed pilot evidence invalidates the frozen build.
        path = Path(bindings['pilot_01']) / 'manifest.json'
        path.write_text(path.read_text() + '\n')
        with self.assertRaisesRegex(ValueError, 'Pilot evidence differs'):
            dataset.build(frozen_path, bindings, self.output / 'bad-pilot')
        self.assertFalse((self.output / 'bad-pilot').exists())

    def test_defended_run_is_not_accepted_as_baseline(self):
        assignment = self.reserved['assignments'][0]
        session = self.simulate_session(assignment)
        path = session / 'manifest.json'
        manifest = json.loads(path.read_text())
        for mode in ('D1', 'D2'):
            path.write_text(json.dumps(dict(manifest, defense_mode=mode)))
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, 'mode differs'):
                dataset.prepare_session(assignment, session, self.protocol)
        path.write_text(json.dumps(dict(manifest, defense_mode='B0')))
        dataset.prepare_session(assignment, session, self.protocol)

    def test_artifact_or_clock_failure_cannot_release_dataset(self):
        assignment = self.reserved['assignments'][0]
        session = self.simulate_session(assignment)
        packet_path = session / 'metadata_only/packets.csv'
        original = packet_path.read_bytes()
        packet_path.write_bytes(original + b'\n')
        with self.assertRaisesRegex(ValueError, 'M11'):
            dataset.prepare_session(assignment, session, self.protocol)
        packet_path.write_bytes(original)
        reference_path = session / 'events_private/host-clock.json'
        reference = json.loads(reference_path.read_text())
        reference['wall_clock_step_s'] = 1
        reference_path.write_text(json.dumps(reference))
        with self.assertRaisesRegex(ValueError, 'M10 audit failed'):
            dataset.prepare_session(assignment, session, self.protocol)

    def test_binding_completeness_and_duplicate_sessions(self):
        with self.assertRaisesRegex(ValueError, 'every reserved'):
            dataset.build(self.plan, {}, self.output / 'missing')
        assignments = self.reserved['assignments']
        bindings = {row['assignment_id']: str(self.output / row['assignment_id']) for row in assignments}
        def prepared(row, path, protocol):
            return [], [], {'session_id': 'same', 'capture_started_epoch_s': 1798114000}
        with patch.object(dataset, 'prepare_session', side_effect=prepared):
            with self.assertRaisesRegex(ValueError, 'Device session ID reused'):
                dataset.build(self.plan, bindings, self.output / 'duplicate')
            bindings[assignments[1]['assignment_id']] = bindings[assignments[0]['assignment_id']]
            with self.assertRaisesRegex(ValueError, 'directory reused'):
                dataset.build(self.plan, bindings, self.output / 'duplicate-path')

    def test_precollection_and_missing_class_gates(self):
        assignments = self.reserved['assignments']
        bindings = {row['assignment_id']: str(self.output / row['assignment_id']) for row in assignments}
        def prepared(row, path, protocol):
            return [], [{'label': 0, 'ambiguous': False}], {
                'session_id': row['assignment_id'], 'capture_started_epoch_s': 1798114000}
        with patch.object(dataset, 'prepare_session', side_effect=prepared):
            with self.assertRaisesRegex(ValueError, 'lacks both classes'):
                dataset.build(self.plan, bindings, self.output / 'one-class')
        def old_session(row, path, protocol):
            return [], [], {'session_id': row['assignment_id'], 'capture_started_epoch_s': 1798113000}
        with patch.object(dataset, 'prepare_session', side_effect=old_session):
            with self.assertRaisesRegex(ValueError, 'predates split reservation'):
                dataset.build(self.plan, bindings, self.output / 'old')
        self.assertFalse((self.output / 'one-class').exists())
        self.assertFalse((self.output / 'old').exists())

    def test_schedule_and_protocol_snapshots_cannot_change(self):
        path = self.plan / self.reserved['assignments'][0]['schedule_file']
        original = path.read_bytes()
        path.write_bytes(original + b'\n')
        with self.assertRaisesRegex(ValueError, 'schedule identity changed'):
            dataset.load_plan(self.plan)
        path.write_bytes(original)
        protocol_path = self.plan / 'protocol.json'
        protocol_path.write_text(protocol_path.read_text() + '\n')
        with self.assertRaisesRegex(ValueError, 'changed protocol snapshot'):
            dataset.load_plan(self.plan)
        for changes in ({'window_s': 5.0}, {'keep_ack_only_packets': 1}, {'split_counts': []}):
            protocol_path.write_text(json.dumps(dict(self.protocol, **changes)))
            with self.assertRaises(ValueError):
                windows.load_protocol(protocol_path)

    def test_observable_interval_requires_clock_interpolation(self):
        assignment = self.reserved['assignments'][0]
        session = self.simulate_session(assignment)
        quality = json.loads((session / 'pcaps/quality-report.json').read_text())
        # Valid M10 clocks bracket the device schedule, but cannot be extrapolated
        # to a capture whose observer reference is much earlier or later.
        for origin in ('1798113500', '1798113700'):
            with self.subTest(origin=origin), self.assertRaisesRegex(ValueError, 'bracket the observable'):
                labels.load_aligned_events(session, dict(quality, capture_epoch_origin_s=origin),
                                           Decimal(15), self.protocol)


if __name__ == '__main__':
    unittest.main()

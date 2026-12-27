"""M14 review logic on small synthetic inputs; no private data or hardware claim."""
import importlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
    review = importlib.import_module('review_baseline')
    plots = importlib.import_module('plot_baseline')


def session(name, split, labels, uncertainty=0.05):
    """5 s windows starting at 15 s: telemetry in each, plus an alarm in positives."""
    packets, onsets = [], []
    for index, label in enumerate(labels):
        left = 15 + 5 * index
        packets += [(left + 1.0, 'pico_to_broker', 343), (left + 1.05, 'broker_to_pico', 40)]
        if label:
            onsets.append((left + 3.0, 'activated' if len(onsets) % 2 == 0 else 'cleared'))
            packets.append((left + 3.1, 'pico_to_broker', 407))
    return review.Session(name, split, packets, 15.0, 15.0 + 5 * len(labels), list(labels),
                          onsets, uncertainty, [])


class ControlTests(unittest.TestCase):
    def test_onsets_pair_once_and_report_missing_and_extra_packets(self):
        delays, missed, extra = review.match_onsets([10, 20, 30], [5, 10.1, 30.2, 44], .05)
        np.testing.assert_allclose(delays, [.1, .2])
        self.assertEqual((missed, extra), (1, 2))

    def test_packet_before_onset_only_matches_within_clock_uncertainty(self):
        self.assertEqual(review.match_onsets([10], [9.97], .05)[1:], (0, 0))
        self.assertEqual(review.match_onsets([10], [9.90], .05)[1:], (1, 1))

    def test_signal_detects_a_label_without_matching_traffic(self):
        rows = [session(split + '_01', split, [1, 0, 1, 0]) for split in
                ('pilot', 'train', 'validation', 'test')]
        good = review.signal(rows, 407)['test']
        self.assertEqual((good['onsets'], good['matched_large_packets'],
                          good['windows_disagreeing_with_label']), (2, 2, 0))
        rows[-1].packets = [p for p in rows[-1].packets if p[2] != 407]
        bad = review.signal(rows, 407)['test']
        self.assertEqual((bad['onsets_without_large_packet'], bad['windows_disagreeing_with_label']), (2, 2))

    def test_position_reference_exposes_a_fixed_schedule(self):
        fixed = [0, 1, 0, 0, 0, 1, 0, 0]
        rows = [session(f'{split}_01', split, fixed) for split in ('train', 'validation', 'test')]
        self.assertEqual(review.position_reference(rows)['pooled']['f1'], 1.0)
        rows[-1] = session('test_01', 'test', [1, 0, 0, 1, 0, 0, 0, 0])
        self.assertEqual(review.position_reference(rows)['pooled']['f1'], 0.0)

    def test_position_reference_never_uses_test_labels_to_choose(self):
        rows = [session('train_01', 'train', [1, 1, 0, 0]), session('train_02', 'train', [1, 0, 0, 0]),
                session('validation_01', 'validation', [1, 0, 0, 0])]
        cutoffs = {review.position_reference(rows + [session('test_01', 'test', labels)])['cutoff']
                   for labels in ([1, 0, 0, 0], [1, 1, 0, 0], [0, 0, 1, 1])}
        self.assertEqual(cutoffs, {1.0})

    def test_rotated_labels_and_same_position_comparison(self):
        actual = np.zeros((2, 16), dtype=int)
        actual[0, [1, 11]] = actual[1, [3, 9]] = 1
        scores = review.shifted_labels(actual, actual)
        self.assertEqual(scores['unshifted_f1'], 1.0)
        self.assertLess(scores['max_shifted_f1'], 1.0)
        self.assertEqual(review.same_position_check(actual, actual)['errors'], 0)
        clock_only = np.tile(np.arange(16) % 8 == 1, (2, 1)).astype(int)
        self.assertGreater(review.same_position_check(clock_only, actual)['errors'], 0)


class GateTests(unittest.TestCase):
    def decide(self, **changes):
        strong, weak = {'f1': 1.0, 'balanced_accuracy': 1.0}, {'f1': .7, 'balanced_accuracy': .8}
        inputs = dict(problems=[], pcap_checked=True, comparison={'numerical_rule_passed': True},
                      model={'pooled': strong, 'per_session': {'test_01': strong}},
                      position={'pooled': weak, 'per_session': {'test_01': weak}},
                      signals={'test': {'onsets_without_large_packet': 0, 'large_packets_without_onset': 0}})
        inputs.update(changes)
        return review.gate_decision(**inputs)['passed']

    def test_gate_needs_every_condition(self):
        strong = {'f1': 1.0, 'balanced_accuracy': 1.0}
        self.assertTrue(self.decide())
        for change in (dict(problems=['changed file']), dict(pcap_checked=False),
                       dict(comparison={'numerical_rule_passed': False}),
                       dict(position={'pooled': strong, 'per_session': {'test_01': strong}}),
                       dict(signals={'test': {'onsets_without_large_packet': 1, 'large_packets_without_onset': 0}}),
                       dict(signals={'test': {'onsets_without_large_packet': 0, 'large_packets_without_onset': 1}})):
            with self.subTest(change=change):
                self.assertFalse(self.decide(**change))


class FigureTests(unittest.TestCase):
    def test_all_figures_render_from_sessions(self):
        score = {'f1': .5}
        result = {'threshold_ip_bytes': 407.0, 'random_reference_f1': {'mean': .25},
                  'test_models': {k: score for k in ('rule', 'logistic_count_timing', 'majority')},
                  'post_hoc_controls': {'schedule_position_reference': {'pooled': score}}}
        with tempfile.TemporaryDirectory() as directory:
            plots.render(result, [session('test_01', 'test', [0, 1, 0, 1] * 4)], directory)
            names = {p.name for p in Path(directory).iterdir() if p.stat().st_size > 1000}
        self.assertEqual(names, {'packet-size-timeline.png', 'packet-size-zoom.png', 'event-centred.png',
                                 'traffic-rate-test_01.png', 'controls.png'})


if __name__ == '__main__':
    unittest.main()

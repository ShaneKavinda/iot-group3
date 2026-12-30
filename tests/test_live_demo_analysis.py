"""Synthetic checks for diagnostic replay and honest timing/quality scopes."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pc'))
from analyze_live_demo import compare_predictions, receipt_correspondence
from make_windows import DIRECTIONS, summarize
from decimal import Decimal


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.models = Mock(rules=dict(warmup_s=15, window_s=5, burst_gap_s=.25))
        self.models.predict.return_value = dict(primary='rule', predicted_transition=0, detectors=dict(rule=0))
        self.packets = [dict(timestamp_s='0', flow_id='flow_0001', direction='pico_to_broker',
            tcp_flags=2, ip_length_bytes=40, tcp_payload_bytes=0),
            dict(timestamp_s='21', flow_id='flow_0001', direction='pico_to_broker',
                 tcp_flags=16, ip_length_bytes=40, tcp_payload_bytes=0)]
        features = {d + '_' + k: v for d in DIRECTIONS for k, v in summarize([], Decimal('.25')).items()}
        self.rows = [dict(window_id=0, start_s=15, end_s=20, mode='B0', features=features,
                         primary='rule', predicted_transition=0, detectors=dict(rule=0))]

    def test_exact_replay_without_receipt_labels(self):
        result = compare_predictions(self.rows, self.packets, self.models, 'B0')
        self.assertTrue(result[0]['features_match'])
        self.assertTrue(result[0]['predictions_match'])
        self.assertNotIn('event_id', self.models.predict.call_args.args[1])

    def test_changed_prediction_or_feature_is_detected(self):
        self.rows[0]['predicted_transition'] = 1
        self.rows[0]['features']['pico_to_broker_packet_count'] = 99
        result = compare_predictions(self.rows, self.packets, self.models, 'B0')
        self.assertFalse(result[0]['features_match'])
        self.assertFalse(result[0]['predictions_match'])

    def test_missing_coverage_and_bad_identity_fail(self):
        with self.assertRaisesRegex(ValueError, 'coverage'):
            compare_predictions(self.rows, self.packets[:1], self.models, 'B0')
        self.rows[0]['mode'] = 'D3'
        with self.assertRaises(ValueError):
            compare_predictions(self.rows, self.packets, self.models, 'B0')

    def test_receipt_correspondence_is_half_open_and_not_onset_accuracy(self):
        self.rows[0]['detectors']['rule'] = 1
        result = receipt_correspondence(self.rows, [20])['rule']
        self.assertEqual(result['positive_receipt_absent'], 1)
        self.assertNotIn('false_positive', result)
        result = receipt_correspondence(self.rows, [15])['rule']
        self.assertEqual(result['positive_receipt_present'], 1)

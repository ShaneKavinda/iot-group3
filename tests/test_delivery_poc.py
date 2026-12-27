"""Synthetic delivery-label/model tests; these fixtures are not physical evidence."""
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
    data = importlib.import_module('delivery_dataset')
    inference = importlib.import_module('delivery_inference')


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        (ROOT / 'data').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / 'data')
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name)
        self.dataset = self.output / 'dataset'
        self.protocol = data.load_protocol(ROOT / 'experiments/phase2_protocol.json')
        self.manifest = dict(label_target=data.TARGET, window_s=5, warmup_s=15, analysis_s=600,
                             feature_schema_sha256=data.feature_schema(self.protocol)['sha256'], sessions=[])
        for split in ('train', 'validation', 'physical'):
            path = self.dataset / split / (split + '_01')
            (path / 'metadata_only').mkdir(parents=True)
            (path / 'events_private').mkdir()
            rows, labels = [], []
            for index in range(8):
                target = index % 2
                row = dict.fromkeys(inference.FEATURE_COLUMNS, 0)
                row.update(window_id=index, pico_to_broker_packet_count=2 + target * 6,
                           pico_to_broker_ip_length_max_bytes=80 + target * 200,
                           pico_to_broker_burst_max_packets=1 + target * 5,
                           pico_to_broker_interarrival_std_s=None)
                if split == 'validation':
                    row['pico_to_broker_packet_count'] += 50
                rows.append(row)
                labels.append(dict(window_id=index, label=target, ambiguous=False))
            data.write_features(path / 'metadata_only/windows.csv', rows)
            (path / 'events_private/labels.json').write_text(json.dumps(labels))
            self.manifest['sessions'].append(dict(assignment_id=split + '_01', split=split,
                session_id=split + '_session', event_origin='real-demo' if split == 'physical' else 'simulated',
                features_sha256=data.digest(path / 'metadata_only/windows.csv'),
                labels_sha256=data.digest(path / 'events_private/labels.json')))
        (self.dataset / 'events_private').mkdir()
        (self.dataset / 'events_private/dataset-manifest.json').write_text(json.dumps(self.manifest))

    def receipt(self, seconds, sequence=0):
        return dict(session_id='s', seq=sequence, kind='alarm', event_id='e' + str(sequence),
                    valid=True, retained=False,
                    received_at_utc=datetime.fromtimestamp(1000 + seconds, timezone.utc).isoformat())

    def test_delivery_edges_use_host_receipt_and_exclude_end(self):
        receipts = [self.receipt(t, i) for i, t in enumerate((14.999, 15, 20, 614.999, 615))]
        labels, deliveries, outside = data.delivery_labels(receipts, 's', '1000', self.protocol)
        self.assertEqual([r['window_id'] for r in labels if r['label']], [0, 1, 119])
        self.assertEqual(outside, 2)
        self.assertEqual(len(deliveries), 5)

    def test_invalid_mixed_duplicate_and_naive_receipts_rejected(self):
        cases = [[dict(self.receipt(20), session_id='other')],
                 [dict(self.receipt(20), valid=False)], [dict(self.receipt(20), retained=True)],
                 [self.receipt(20), self.receipt(21)],
                 [dict(self.receipt(20), received_at_utc='2026-12-25T01:00:00')]]
        for receipts in cases:
            with self.subTest(receipts=receipts), self.assertRaises(ValueError):
                data.delivery_labels(receipts, 's', 1000, self.protocol)

    def test_selection_does_not_open_physical_files_and_scores_only_after_predictions(self):
        model = self.output / 'model'
        original_open = Path.open

        def no_physical(path, *args, **kwargs):
            if 'physical' in path.parts:
                raise AssertionError('Physical data opened during selection')
            return original_open(path, *args, **kwargs)

        with patch.object(Path, 'open', no_physical):
            lock = inference.train(self.dataset, model)
        bundle = inference.joblib.load(model / 'models.joblib')
        self.assertEqual(bundle['logistic'].named_steps['classifier'].n_features_in_, 20)
        self.assertEqual(bundle['logistic'].named_steps['scaler'].mean_[0], 5)
        index = inference.FEATURE_COLUMNS.index('pico_to_broker_interarrival_std_s')
        self.assertEqual(bundle['logistic'].named_steps['imputer'].statistics_[index], 0)
        evaluation = self.output / 'evaluation'

        def prediction_first(path, *args, **kwargs):
            if path.name == 'labels.json' and 'physical' in path.parts:
                self.assertTrue((evaluation / 'predictions.json').exists())
            return original_open(path, *args, **kwargs)

        with patch.object(Path, 'open', prediction_first), patch.object(inference, 'plot_timeline'):
            report = inference.evaluate(model, self.dataset, evaluation)
        self.assertEqual(report['metrics']['rule']['f1'], 1.0)
        self.assertEqual(report['model_lock_sha256'], data.digest(model / 'model-lock.json'))
        self.assertEqual(lock['reference_seeds'], list(range(13000, 14000)))
        self.assertFalse(report['model_retrained_on_physical'])

    def test_changed_lock_and_existing_output_are_rejected(self):
        model = self.output / 'model'
        inference.train(self.dataset, model)
        with self.assertRaisesRegex(ValueError, 'new private model'):
            inference.train(self.dataset, model)
        lock_path = model / 'model-lock.json'
        lock_path.write_text(lock_path.read_text() + ' ')
        with self.assertRaisesRegex(ValueError, 'lock changed'):
            inference.evaluate(model, self.dataset, self.output / 'evaluation')

    def test_changed_feature_or_label_join_is_rejected(self):
        path = self.dataset / 'train/train_01/metadata_only/windows.csv'
        path.write_text(path.read_text() + '\n')
        with self.assertRaisesRegex(ValueError, 'Feature hash'):
            inference.load_split(self.dataset, 'train')
        row = next(r for r in self.manifest['sessions'] if r['split'] == 'train')
        row['features_sha256'] = data.digest(path)
        labels_path = self.dataset / 'train/train_01/events_private/labels.json'
        labels = json.loads(labels_path.read_text())
        labels[1]['window_id'] = 0
        labels_path.write_text(json.dumps(labels))
        row['labels_sha256'] = data.digest(labels_path)
        (self.dataset / 'events_private/dataset-manifest.json').write_text(json.dumps(self.manifest))
        with self.assertRaisesRegex(ValueError, 'label join'):
            inference.load_split(self.dataset, 'train')


if __name__ == '__main__':
    unittest.main()

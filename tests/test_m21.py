"""Synthetic four-mode staged evaluation; no hardware or real test-label access."""
import importlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
    data = importlib.import_module('phase4_attacker_data')
    runner = importlib.import_module('run_m21')
    audit = importlib.import_module('check_m21')
    analysis = importlib.import_module('m21_analysis')
    models = importlib.import_module('attacker_models')
    windows = importlib.import_module('make_windows')
    metrics = importlib.import_module('attacker_metrics')


def store(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')


def fixture(root):
    protocol = data.read_json(ROOT / 'experiments/m21_protocol.json')
    protocol['C'], protocol['cutoffs'] = [.1], [.5]
    protocol['random_seeds'] = dict(start=13000, stop_exclusive=13003)
    phase4 = data.read_json(ROOT / 'experiments/phase4_protocol.json')
    store(root / 'experiments/phase4_protocol.json', phase4)
    protocol['phase4_protocol_sha256'] = data.digest(root / 'experiments/phase4_protocol.json')
    dataset = root / 'data/dataset'
    manifest = dict(accepted_for_evaluation=True, records=[],
        protocol_sha256=protocol['phase4_protocol_sha256'], reservations_sha256='synthetic-reservation')
    for block in range(8):
        split = 'train' if block < 4 else 'validation' if block < 6 else 'test'
        for mode_index, mode in enumerate(data.MODES):
            block_id = 'block_{:02d}'.format(block + 1)
            identifier = block_id + '_' + mode
            base = Path(mode) / split / identifier
            features = base / 'metadata_only/windows.csv'
            labels_path = base / 'events_private/labels.json'
            rows, labels = [], []
            for i in range(120):
                value = (20 if i % 4 == 0 else 2) + mode_index
                row = dict.fromkeys(windows.WINDOW_COLUMNS, float(value))
                row['window_id'] = i
                row['pico_to_broker_interarrival_std_s'] = None
                rows.append(row)
                ambiguous = i == 2 and block in (0, 6)
                labels.append(dict(window_id=i, label=None if ambiguous else int(i % 4 == 0), ambiguous=ambiguous))
            (dataset / features).parent.mkdir(parents=True)
            windows.write_features(dataset / features, rows)
            store((dataset / features).parent / 'feature-schema.json', phase4['feature_schema'])
            store(dataset / labels_path, labels)
            manifest['records'].append(dict(assignment_id=identifier, session_id=identifier + '_session',
                block_id=block_id, mode=mode, split=split, schedule_sha256=str(block),
                features=str(features), labels=str(labels_path),
                features_sha256=data.digest(dataset / features), labels_sha256=data.digest(dataset / labels_path),
                feature_schema_sha256=phase4['feature_schema']['sha256'], prevalence=data.prevalence(labels)))
    store(dataset / 'dataset-manifest.json', manifest)
    protocol['dataset_manifest_sha256'] = data.digest(dataset / 'dataset-manifest.json')
    store(root / 'results/m20_summary.json', dict(ok=True, milestone_complete=True, accepted_recordings=32,
        dataset_manifest_sha256=protocol['dataset_manifest_sha256'],
        protocol_sha256=protocol['phase4_protocol_sha256'], reservations_sha256='synthetic-reservation'))
    store(root / 'experiments/m21_protocol.json', protocol)
    return protocol, dataset


class M21Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.protocol, self.dataset = fixture(self.root)
        self.protocol_path = self.root / 'experiments/m21_protocol.json'
        self.run = self.root / 'data/run'
        for module, attribute, value in (
                (data, 'ROOT', self.root), (runner, 'ROOT', self.root),
                (data, 'PROTOCOL', self.protocol_path),
                (data, 'ACCESS_ROOT', self.root / 'data/access'),
                (runner, 'ACCESS_ROOT', self.root / 'data/access')):
            context = patch.object(module, attribute, value)
            context.start()
            self.addCleanup(context.stop)
        for context in (patch.object(runner, 'sources', return_value={'fixture': 'synthetic'}),
                        patch.object(runner.subprocess, 'check_output', return_value='synthetic\n')):
            context.start()
            self.addCleanup(context.stop)

    def reseal_manifest(self):
        path = self.dataset / 'dataset-manifest.json'
        self.protocol['dataset_manifest_sha256'] = data.digest(path)
        accepted = data.read_json(self.root / 'results/m20_summary.json')
        accepted['dataset_manifest_sha256'] = self.protocol['dataset_manifest_sha256']
        store(self.root / 'results/m20_summary.json', accepted)
        store(self.protocol_path, self.protocol)

    def complete(self):
        runner.select(self.dataset, self.run, self.protocol_path)
        runner.freeze(self.run)
        runner.predict_test(self.run)
        runner.score(self.run)

    def test_adapter_separates_modes_and_excludes_ambiguous(self):
        dataset = data.Dataset(self.dataset, self.protocol)
        features = dataset.load_features('B0', 'train')
        labeled = dataset.join_labels('B0', 'train', features)
        self.assertEqual(len(features.keys), 480)
        self.assertEqual(len(labeled.keys), 479)
        self.assertEqual(sum(labeled.excluded.values()), 1)
        self.assertEqual(labeled.matrix.shape[1], len(windows.FEATURE_COLUMNS))
        with self.assertRaisesRegex(ValueError, 'Mixed modes'):
            dataset.join_labels('D1', 'train', features)
        with self.assertRaisesRegex(ValueError, 'Test labels'):
            dataset.join_labels('B0', 'test', dataset.load_features('B0', 'test'))

    def test_cross_split_and_cross_mode_paths_rejected(self):
        path = self.dataset / 'dataset-manifest.json'
        document = data.read_json(path)
        document['records'][0]['features'] = document['records'][1]['features']
        store(path, document)
        self.reseal_manifest()
        with self.assertRaises(ValueError):
            data.Dataset(self.dataset, self.protocol)

    def test_paired_block_cannot_cross_split(self):
        path = self.dataset / 'dataset-manifest.json'
        document = data.read_json(path)
        document['records'][0]['split'] = 'test'
        store(path, document)
        self.reseal_manifest()
        with self.assertRaises(ValueError):
            data.Dataset(self.dataset, self.protocol)

    def test_forbidden_feature_column_and_changed_hash_fail(self):
        dataset = data.Dataset(self.dataset, self.protocol)
        row = dataset.sessions('B0', 'train')[0]
        path = dataset.artifact(row['features'])
        path.write_text(path.read_text().replace('window_id,', 'schedule_seed,'), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Feature hash'):
            dataset.load_features('B0', 'train')
        # Even with a new fixture hash, the canonical reader refuses the column.
        row['features_sha256'] = data.digest(path)
        with self.assertRaisesRegex(ValueError, 'feature column'):
            dataset.load_features('B0', 'train')

    def test_all_stages_audit_and_no_reselection_after_scoring(self):
        # Selection, freezing and prediction must not request test labels.
        with patch.object(data.Dataset, 'authorize_test', side_effect=AssertionError('early test access')):
            runner.select(self.dataset, self.run, self.protocol_path)
            runner.freeze(self.run)
            runner.predict_test(self.run)
        payload = data.read_json(self.run / 'test-predictions.json')
        self.assertEqual(set(payload), set(data.MODES))
        for mode, value in payload.items():
            self.assertEqual(len(value['keys']), 240)
            self.assertEqual(len(value['predictions']), 9)
            self.assertTrue(all(k['assignment_id'].endswith(mode) for k in value['keys']))
        runner.score(self.run)
        result = audit.assess(self.run)
        self.assertTrue(result['ok'], result['errors'])
        self.assertTrue(result['milestone_complete'])
        for mode in data.MODES:
            report = result['modes'][mode]['models']['logistic_combined']
            self.assertEqual(report['pooled']['support'], 239)
            self.assertEqual(len(report['held_out_sessions']), 2)
        runner.score(self.run)  # Idempotent, same bound prediction commit.
        with self.assertRaisesRegex(ValueError, 'already accessed'):
            runner.select(self.dataset, self.root / 'data/new_run', self.protocol_path)
        with self.assertRaisesRegex(ValueError, 'after test-label access'):
            runner.freeze(self.run)

    def test_stage_order_and_tampered_predictions_fail_closed(self):
        runner.select(self.dataset, self.run, self.protocol_path)
        with self.assertRaises(OSError):
            runner.predict_test(self.run)
        runner.freeze(self.run)
        with self.assertRaises(OSError):
            runner.score(self.run)
        runner.predict_test(self.run)
        path = self.run / 'test-predictions.json'
        payload = data.read_json(path)
        payload['B0']['predictions']['rule'][0] ^= 1
        store(path, payload)
        with self.assertRaisesRegex(ValueError, 'seal changed'):
            runner.score(self.run)
        self.assertFalse((self.run / 'test-label-access.json').exists())

    def test_tampered_scored_report_rejected(self):
        self.complete()
        path = self.run / 'test-report.json'
        document = data.read_json(path)
        document['modes']['B0']['models']['rule']['pooled']['f1'] = .12345
        store(path, document)
        self.assertFalse(audit.assess(self.run)['ok'])

    def test_preprocessing_is_fitted_only_on_training(self):
        dataset = data.Dataset(self.dataset, self.protocol)
        training = dataset.join_labels('B0', 'train', dataset.load_features('B0', 'train'))
        validation = dataset.join_labels('B0', 'validation', dataset.load_features('B0', 'validation'))
        validation.matrix += 1000
        bundle, _ = models.select_models(training, validation, self.protocol)
        pipeline = bundle['models']['logistic_combined']
        expected = np.nanmedian(training.matrix[:, 0])
        self.assertEqual(pipeline.named_steps['imputer'].statistics_[0], expected)
        self.assertLess(pipeline.named_steps['scaler'].mean_[0], 100)
        guessed = analysis.predict(dict(bundle, position=analysis.fit_position(training, validation, 120)),
                                   validation, self.protocol)
        self.assertEqual(guessed, analysis.predict(dict(bundle, position=analysis.fit_position(training, validation, 120)),
                                                 validation, self.protocol))

    def test_known_confusion_counts(self):
        result = metrics.metrics([0, 0, 1, 1], [0, 1, 0, 1])
        self.assertEqual(result['confusion_matrix'], [[1, 1], [1, 1]])
        self.assertEqual(result['f1'], .5)
        self.assertEqual(result['balanced_accuracy'], .5)

    def test_position_control_matches_m14_method(self):
        with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
            old = importlib.import_module('review_baseline')
        sessions = [SimpleNamespace(split=split, assignment=split + str(i), labels=[1, 0, 0, 0])
                    for split in ('train', 'validation', 'test') for i in range(2)]
        def split(name):
            rows = [s for s in sessions if s.split == name]
            return data.Split(np.empty((8, 0)),
                [dict(assignment_id=s.assignment, window_id=i) for s in rows for i in range(4)],
                np.asarray([v for s in rows for v in s.labels]), {s.assignment: 0 for s in rows})
        control = analysis.fit_position(split('train'), split('validation'), 4)
        test = split('test')
        result = metrics.report(test.labels, analysis.position_predict(control, test.keys), test.keys, test.excluded)
        expected = old.position_reference(sessions)
        self.assertEqual(control['cutoff'], expected['cutoff'])
        self.assertEqual(result['pooled'], expected['pooled'])

    def test_test_label_hash_is_verified_only_after_committed_predictions(self):
        runner.select(self.dataset, self.run, self.protocol_path)
        runner.freeze(self.run)
        runner.predict_test(self.run)
        path = self.dataset / 'B0/test/block_07_B0/events_private/labels.json'
        document = data.read_json(path)
        document[0]['label'] ^= 1
        store(path, document)
        with self.assertRaisesRegex(ValueError, 'Label hash changed'):
            runner.score(self.run)
        self.assertTrue((self.run / 'test-label-access.json').exists())
        self.assertFalse((self.run / 'test-report.json').exists())


if __name__ == '__main__':
    unittest.main()

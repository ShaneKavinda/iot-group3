"""M13 numerical and data-boundary tests; synthetic fixtures, no hardware claim."""
import copy
import csv
import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
import warnings
from unittest.mock import patch

import numpy as np
from sklearn.exceptions import ConvergenceWarning

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
    data = importlib.import_module('attacker_data')
    models = importlib.import_module('attacker_models')
    metrics = importlib.import_module('attacker_metrics')
    windows = importlib.import_module('make_windows')


def fixture(directory, informative=True, ambiguous=False):
    """Derived session-separated fixture; changes are pinned in its test protocol."""
    directory = Path(directory)
    protocol = data.read_json(ROOT / 'experiments/m13_protocol.json')
    protocol['random_seeds']['stop_exclusive'] = 13005
    protocol['permutation_seeds']['stop_exclusive'] = 14003
    protocol['C'] = [.01, .1]
    schema = windows.feature_schema(data.read_json(ROOT / 'experiments/phase2_protocol.json'))
    manifest = dict(ok=True, accepted_for_training=True, protocol_status='frozen_after_pilots',
                    protocol_sha256=protocol['m12_protocol_sha256'],
                    feature_schema_sha256=schema['sha256'], split_disjointness_verified=True,
                    pilots_excluded_from_evaluation=True, preprocessing_fitted=False,
                    splits={}, sessions=[])
    for split, assignments in protocol['split_assignments'].items():
        split_counts = dict(positive=0, negative=0, included=0, ambiguous_excluded=0)
        for assignment in assignments:
            identity = len(manifest['sessions']) + 1
            rng = np.random.default_rng(identity)
            labels = [dict(window_id=i, label=int(i % 4 == 0), ambiguous=False) for i in range(12)]
            if not informative:
                shuffled = rng.permutation([r['label'] for r in labels])
                for row, value in zip(labels, shuffled):
                    row['label'] = int(value)
            if ambiguous:
                labels[2].update(label=None, ambiguous=True)
            rows = []
            for i in range(12):
                value = 20 if i % 4 == 0 else 2
                row = dict(window_id=i)
                for direction in windows.DIRECTIONS:
                    row.update({direction + '_' + name: float(value) for name in windows.STATISTICS})
                    row[direction + '_interarrival_std_s'] = None
                rows.append(row)
            base = directory / split / assignment
            (base / 'metadata_only').mkdir(parents=True)
            (base / 'events_private').mkdir()
            feature_path = base / 'metadata_only/windows.csv'
            label_path = base / 'events_private/labels.json'
            windows.write_features(feature_path, rows)
            (base / 'metadata_only/feature-schema.json').write_text(json.dumps(schema), encoding='utf-8')
            label_path.write_text(json.dumps(labels), encoding='utf-8')
            counts = dict(positive=sum(r['label'] == 1 for r in labels),
                          negative=sum(r['label'] == 0 for r in labels),
                          ambiguous_excluded=sum(r['ambiguous'] for r in labels))
            counts['included'] = counts['positive'] + counts['negative']
            manifest['sessions'].append(dict(assignment_id=assignment, split=split,
                session_id='session_' + assignment, schedule_sha256=f'{identity:064x}',
                schedule_family='family_' + assignment, seed=identity, prevalence=counts,
                session_directory='FORBIDDEN_RAW_LINEAGE', features_sha256=data.digest(feature_path),
                labels_sha256=data.digest(label_path)))
            for name in split_counts:
                split_counts[name] += counts[name]
        manifest['splits'][split] = split_counts
    (directory / 'events_private').mkdir()
    repin(directory, protocol, manifest)
    return protocol, manifest


def repin(directory, protocol, manifest):
    path = Path(directory) / 'events_private/dataset-manifest.json'
    path.write_text(json.dumps(manifest), encoding='utf-8')
    protocol['dataset_manifest_sha256'] = data.digest(path)


class DataTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name)
        self.protocol, self.manifest = fixture(self.path)

    def test_feature_groups_and_explicit_split_access(self):
        dataset = data.Dataset(self.path, self.protocol)
        with patch.object(Path, 'open', autospec=True, side_effect=Path.open) as spy:
            split = dataset.join_labels('train', dataset.load_features('train'))
        paths = [str(call.args[0]) for call in spy.call_args_list]
        self.assertFalse(any('FORBIDDEN_RAW' in p or '\\pilot\\' in p or '\\test\\' in p for p in paths))
        self.assertEqual(split.matrix.shape, (48, 20))
        self.assertEqual([len(data.GROUPS[k]) for k in ('count_timing', 'size', 'combined')], [10, 10, 20])
        self.assertTrue(np.isnan(split.matrix[:, 7]).all())
        for forbidden in ('pilot', 'physical', '../train'):
            with self.assertRaises(ValueError):
                dataset.load_features(forbidden)

    def test_manifest_and_identity_rejections(self):
        path = self.path / 'events_private/dataset-manifest.json'
        path.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'manifest hash'):
            data.Dataset(self.path, self.protocol)
        for mutate in (
            lambda m: m.update(accepted_for_training=False),
            lambda m: m['sessions'][1].update(session_id=m['sessions'][0]['session_id']),
            lambda m: m['sessions'][1].update(schedule_family=m['sessions'][0]['schedule_family']),
            lambda m: m['sessions'][2].update(split='test'),
            lambda m: m['splits']['train'].update(ambiguous_excluded=1),
            lambda m: m.update(feature_schema_sha256='0' * 64),
        ):
            manifest = copy.deepcopy(self.manifest)
            mutate(manifest)
            repin(self.path, self.protocol, manifest)
            with self.assertRaises(ValueError):
                data.Dataset(self.path, self.protocol)

    def test_feature_hash_schema_and_header_rejections(self):
        dataset = data.Dataset(self.path, self.protocol)
        session = next(s for s in self.manifest['sessions'] if s['assignment_id'] == 'train_01')
        path = self.path / 'train/train_01/metadata_only/windows.csv'
        original = path.read_text()
        path.write_text(original + '\n')
        with self.assertRaisesRegex(ValueError, 'Feature hash'):
            dataset.load_features('train')
        for header in ('label,' + original, original.replace('window_id,pico_to_broker_packet_count',
                           'pico_to_broker_packet_count,window_id', 1)):
            path.write_text(header)
            session['features_sha256'] = data.digest(path)
            repin(self.path, self.protocol, self.manifest)
            with self.assertRaisesRegex(ValueError, 'column'):
                data.Dataset(self.path, self.protocol).load_features('train')
        path.write_text(original)
        session['features_sha256'] = data.digest(path)
        schema_path = path.with_name('feature-schema.json')
        schema = data.read_json(schema_path)
        schema['window_s'] = 10
        schema_path.write_text(json.dumps(schema))
        repin(self.path, self.protocol, self.manifest)
        with self.assertRaisesRegex(ValueError, 'schema'):
            data.Dataset(self.path, self.protocol).load_features('train')

    def test_label_join_and_exclusion_rejections(self):
        path = self.path / 'train/train_01/events_private/labels.json'
        original = data.read_json(path)
        session = next(s for s in self.manifest['sessions'] if s['assignment_id'] == 'train_01')
        mutations = [lambda r: r.append(r[0]), lambda r: r.pop(),
                     lambda r: r[0].update(label=None), lambda r: r[0].update(label=True),
                     lambda r: r[0].update(ambiguous=True),
                     lambda r: r[0].update(session_id='mixed'),
                     lambda r: r[0].update(window_id=99)]
        for mutate in mutations:
            rows = copy.deepcopy(original)
            mutate(rows)
            path.write_text(json.dumps(rows))
            session['labels_sha256'] = data.digest(path)
            repin(self.path, self.protocol, self.manifest)
            dataset = data.Dataset(self.path, self.protocol)
            with self.assertRaises(ValueError):
                dataset.join_labels('train', dataset.load_features('train'))
        path.write_text(json.dumps(original))
        session['labels_sha256'] = data.digest(path)
        repin(self.path, self.protocol, self.manifest)
        dataset = data.Dataset(self.path, self.protocol)
        features = dataset.load_features('train')
        features.keys[0]['session_id'] = 'mixed'
        with self.assertRaisesRegex(ValueError, 'Mixed'):
            dataset.join_labels('train', features)

    def test_ambiguity_is_excluded_and_counted(self):
        with tempfile.TemporaryDirectory() as temporary:
            protocol, _ = fixture(temporary, ambiguous=True)
            dataset = data.Dataset(temporary, protocol)
            for name in ('train', 'validation', 'test'):
                features = dataset.load_features(name)
                labeled = dataset.join_labels(name, features)
                self.assertEqual(len(features.keys) - len(labeled.keys), len(labeled.excluded))
                self.assertEqual(set(labeled.excluded.values()), {1})
                self.assertFalse(any(k['window_id'] == 2 for k in labeled.keys))


class MetricTests(unittest.TestCase):
    def test_hand_calculated_counts_and_flags(self):
        result = metrics.metrics([0, 0, 0, 1, 1], [0, 0, 1, 0, 1], 2)
        self.assertEqual(result['confusion_matrix'], [[2, 1], [1, 1]])
        self.assertEqual(result['precision'], .5)
        self.assertEqual(result['recall'], .5)
        self.assertEqual(result['f1'], .5)
        self.assertAlmostEqual(result['false_positive_rate'], 1 / 3)
        self.assertAlmostEqual(result['balanced_accuracy'], 7 / 12)
        self.assertEqual(result['excluded_windows'], 2)
        result = metrics.metrics([0, 0], [0, 0])
        self.assertIsNone(result['recall'])
        self.assertIsNone(result['balanced_accuracy'])
        self.assertEqual(result['f1'], 0)
        self.assertTrue(result['flags']['undefined_f1'])
        self.assertTrue(result['flags']['undefined_precision'])
        result = metrics.metrics([1], [1])
        self.assertIsNone(result['false_positive_rate'])
        self.assertIsNone(result['balanced_accuracy'])
        json.dumps(metrics.metrics([], []), allow_nan=False)
        with self.assertRaises(ValueError):
            metrics.metrics([1], [2])

    def test_pooled_counts_are_not_mean_session_metrics(self):
        keys = [dict(assignment_id='a'), *[dict(assignment_id='b') for _ in range(3)]]
        result = metrics.report([1, 1, 0, 0], [1, 0, 0, 0], keys, dict(a=1, b=2))
        self.assertEqual(result['pooled']['confusion_matrix'], [[2, 0], [1, 1]])
        self.assertAlmostEqual(result['pooled']['f1'], 2 / 3)
        self.assertEqual(result['pooled']['excluded_windows'], 3)
        self.assertNotEqual(result['pooled']['f1'], np.mean([
            row['f1'] for row in result['per_session'].values()]))

    def test_reference_quantiles_and_m14_rule(self):
        keys = [dict(assignment_id='a') for _ in range(4)]
        reports = [metrics.report([0, 0, 1, 1], predicted, keys, dict(a=0))
                   for predicted in ([0, 0, 0, 0], [0, 0, 1, 1])]
        summary = metrics.distribution(reports)
        self.assertEqual(summary['pooled']['f1']['mean'], .5)
        self.assertAlmostEqual(summary['pooled']['f1']['p95'], .95)
        self.assertAlmostEqual(summary['pooled']['f1']['p05'], .05)
        result = metrics.comparison(reports[1], reports[0], summary)
        self.assertTrue(result['numerical_rule_passed'])
        self.assertTrue(result['gate_2'].startswith('pending'))
        self.assertFalse(metrics.comparison(reports[0], reports[0], summary)['numerical_rule_passed'])


class ModelTests(unittest.TestCase):
    def test_rule_units_empty_maxima_and_equality(self):
        matrix = np.zeros((2, 20))
        matrix[:, [5, 15]] = np.nan
        matrix[1, [0, 10]] = [3, 4]
        matrix[1, 15] = 100
        matrix[1, [9, 19]] = [2, 5]
        scores = models.rule_scores(matrix)
        np.testing.assert_array_equal(scores['count'], [0, 7])
        np.testing.assert_array_equal(scores['length'], [0, 100])
        np.testing.assert_array_equal(scores['burst'], [0, 5])
        np.testing.assert_array_equal(models.rule_predict(
            dict(kind='threshold', score='count', threshold=7), matrix), [0, 1])
        for value in (0, 1):
            np.testing.assert_array_equal(models.rule_predict(dict(kind='constant', value=value), matrix),
                                          [value, value])

    def test_training_only_imputation_scaling_and_empty_column(self):
        matrix = np.tile(np.arange(20, dtype=float), (4, 1))
        matrix[:, 0] = [1, 2, 3, 4]
        matrix[:, 3] = [1, np.nan, 3, 5]
        matrix[:, 7] = np.nan
        pipeline = models.fit_logistic(matrix, [0, 0, 1, 1], 'combined', .1)
        imputer, scaler = pipeline.named_steps['imputer'], pipeline.named_steps['scaler']
        self.assertEqual(imputer.statistics_[3], 3)
        self.assertEqual(imputer.statistics_[7], 0)
        self.assertEqual(scaler.mean_[0], 2.5)
        self.assertEqual(scaler.mean_[7], 0)
        before = scaler.mean_.copy()
        validation = np.full((2, 20), 1e6)
        config = dict(group='combined', cutoff=.5)
        models.logistic_predict(pipeline, validation, config)
        np.testing.assert_array_equal(before, scaler.mean_)
        self.assertEqual(pipeline.named_steps['logistic'].n_features_in_, 20)
        for group, width in [('count_timing', 10), ('size', 10), ('combined', 20)]:
            self.assertEqual(models.project(matrix, group).shape, (4, width))
        with patch.object(pipeline, 'predict_proba', return_value=np.array([[.5, .5], [.5, .5]])):
            np.testing.assert_array_equal(models.logistic_predict(pipeline, validation, config), [1, 1])

    def test_convergence_and_feature_dimension_errors(self):
        matrix = np.zeros((4, 20))
        def nonconvergent(*args):
            warnings.warn('Synthetic failed convergence', ConvergenceWarning)
        with patch.object(models.Pipeline, 'fit', side_effect=nonconvergent):
            with self.assertRaises(ConvergenceWarning):
                models.fit_logistic(matrix, [0, 1, 0, 1], 'combined', 1)
        with self.assertRaisesRegex(ValueError, 'dimensions'):
            models.project(matrix[:, :-1], 'combined')

    def test_selection_order_and_deterministic_references(self):
        with tempfile.TemporaryDirectory() as temporary:
            protocol, _ = fixture(temporary)
            dataset = data.Dataset(temporary, protocol)
            training = dataset.join_labels('train', dataset.load_features('train'))
            validation = dataset.join_labels('validation', dataset.load_features('validation'))
            bundle, table = models.select_models(training, validation, protocol)
            self.assertEqual(bundle['primary'], 'rule')
            self.assertEqual(bundle['selected']['rule']['config'],
                             dict(kind='threshold', score='count', threshold=40))
            config = bundle['selected']['logistic_combined']['config']
            self.assertEqual(config['C'], .01)
            self.assertEqual(config['cutoff'], .5)
            constant_candidates = [r for r in table if r['config'].get('kind') == 'constant']
            self.assertEqual(len(constant_candidates), 2)
            self.assertEqual(bundle['prior'], .25)
            first = models.predictions(bundle, validation.matrix, protocol)
            second = models.predictions(bundle, validation.matrix, protocol)
            for name in first:
                np.testing.assert_array_equal(first[name], second[name])
            expected = (np.random.default_rng(13000).random(len(validation.keys)) < .25).astype(int)
            np.testing.assert_array_equal(first['random_13000'], expected)
            np.testing.assert_array_equal(first['majority'], np.zeros(len(validation.keys)))
            self.assertFalse(np.array_equal(first['random_13000'], first['random_13001']))
            for key, model in bundle['models'].items():
                if key.startswith('logistic_'):
                    self.assertEqual(model.named_steps['scaler'].n_samples_seen_, len(training.keys))

    def test_permutation_preserves_each_training_session(self):
        matrix = np.zeros((8, 20))
        keys = [dict(assignment_id=a) for a in ('a', 'b') for _ in range(4)]
        training = data.Split(matrix, keys, np.array([0, 0, 0, 1, 0, 1, 1, 1]), dict(a=0, b=0))
        config = dict(group='combined', C=.1, cutoff=.5)
        captured = []
        original = models.fit_logistic
        def capture(x, labels, group, strength):
            captured.append(labels.copy())
            return original(x, labels, group, strength)
        with patch.object(models, 'fit_logistic', side_effect=capture):
            result = models.permutation_check(training, training, config, [14000, 14001])
        self.assertEqual(result['seeds'], [14000, 14001])
        for labels in captured:
            self.assertEqual(sum(labels[:4]), 1)
            self.assertEqual(sum(labels[4:]), 3)
        np.testing.assert_array_equal(training.labels, [0, 0, 0, 1, 0, 1, 1, 1])


if __name__ == '__main__':
    unittest.main()

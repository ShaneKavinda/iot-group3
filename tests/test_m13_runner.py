"""M13 lifecycle regression tests using only synthetic derived sessions."""
import copy
import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import test_m13 as fixtures

data = fixtures.data
ROOT = fixtures.ROOT
with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
    runner = importlib.import_module('train_attacker')


class RunnerTests(unittest.TestCase):
    def setUp(self):
        (ROOT / 'data').mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=ROOT / 'data')
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.dataset = self.base / 'dataset'
        self.dataset.mkdir()
        self.protocol, self.manifest = fixtures.fixture(self.dataset)
        self.protocol_path = self.base / 'protocol.json'
        self.protocol_path.write_text(json.dumps(self.protocol))
        self.run = self.base / 'run'
        self.protocol_patch = patch.object(runner, 'load_protocol', return_value=self.protocol)
        self.protocol_patch.start()
        self.addCleanup(self.protocol_patch.stop)
        self.access_patch = patch.object(runner, 'ACCESS_ROOT', self.base / 'access')
        self.access_patch.start()
        self.addCleanup(self.access_patch.stop)

    def selected(self):
        return runner.select(self.dataset, self.protocol_path, self.run)

    def frozen(self):
        self.selected()
        return runner.freeze(self.run)

    def test_select_and_freeze_never_open_test_or_pilot(self):
        original_open = Path.open
        opened = []
        def guarded(path, *args, **kwargs):
            opened.append(path)
            relative = path.relative_to(self.dataset) if path.is_relative_to(self.dataset) else None
            if relative and relative.parts[0] in ('test', 'pilot'):
                raise AssertionError('Forbidden derived split access: ' + str(path))
            if 'FORBIDDEN_RAW' in str(path):
                raise AssertionError('Raw lineage access')
            return original_open(path, *args, **kwargs)
        with patch.object(Path, 'open', guarded):
            result = self.selected()
            self.assertEqual(result['stage'], 'selected')
            frozen = runner.freeze(self.run)
        self.assertEqual(frozen['stage'], 'frozen')
        lock = data.read_json(self.run / 'lock.json')
        self.assertEqual(lock['primary'], 'rule')
        self.assertIn('test_01', [r['assignment_id'] for r in lock['split_identities']])
        self.assertEqual(lock['model_details']['logistic_combined']['imputer_statistics'][7], 0)
        self.assertFalse((self.run / 'test-label-access.json').exists())
        self.assertFalse((self.base / 'access').exists())
        self.assertTrue(opened)

    def test_complete_lifecycle_reproduction_and_no_second_selection(self):
        self.frozen()
        events = []
        original = data.Dataset.join_labels
        def guarded(dataset, split, features):
            if split == 'test':
                events.append(split)
                self.assertTrue((self.run / 'test-label-access.json').exists())
                commit = data.read_json(self.run / 'prediction-commit.json')
                self.assertEqual(commit['predictions_sha256'], data.digest(self.run / 'test-predictions.json'))
                self.assertEqual(features.matrix.shape[1], 0)
            return original(dataset, split, features)
        with patch.object(data.Dataset, 'join_labels', guarded):
            result = runner.evaluate(self.run)
        self.assertEqual(events, ['test'])
        self.assertEqual(result['pooled']['confusion_matrix'], [[18, 0], [0, 6]])
        before = data.digest(self.run / 'test-predictions.json')
        with patch.object(runner, 'predictions', side_effect=AssertionError('Recomputed predictions')):
            self.assertTrue(runner.reproduce(self.run)['reproduced'])
            runner.evaluate(self.run)
        self.assertEqual(before, data.digest(self.run / 'test-predictions.json'))
        self.assertEqual(data.read_json(self.run / 'state.json')['stage'], 'scored')
        stages = [r['stage'] for r in data.read_json(self.run / 'state.json')['history']]
        self.assertEqual(stages, ['selected', 'frozen', 'predicted', 'scored'])
        report = data.read_json(self.run / 'test-report.json')
        self.assertEqual(len(report['random_draws']), 5)
        self.assertEqual(set(report['models']), {'rule', 'majority', 'logistic_count_timing',
                                                'logistic_size', 'logistic_combined'})
        with self.assertRaisesRegex(ValueError, 'already accessed'):
            runner.select(self.dataset, self.protocol_path, self.base / 'second-run')

    def test_interrupted_scoring_reuses_identical_predictions(self):
        self.frozen()
        original = data.Dataset.join_labels
        def fail(dataset, split, features):
            if split == 'test':
                raise OSError('Synthetic interrupted scoring')
            return original(dataset, split, features)
        with patch.object(data.Dataset, 'join_labels', fail):
            with self.assertRaisesRegex(OSError, 'interrupted'):
                runner.evaluate(self.run)
        marker = data.read_json(self.run / 'test-label-access.json')
        before = data.digest(self.run / 'test-predictions.json')
        with patch.object(runner, 'predictions', side_effect=AssertionError('Must use cached predictions')):
            self.assertEqual(runner.evaluate(self.run)['stage'], 'scored')
        self.assertEqual(before, data.digest(self.run / 'test-predictions.json'))
        self.assertEqual(marker, data.read_json(self.run / 'test-label-access.json'))

    def test_prediction_commit_survives_state_update_failure(self):
        self.frozen()
        original = runner.set_state
        def fail(run, stage):
            if stage == 'predicted':
                raise OSError('Synthetic state interruption')
            return original(run, stage)
        with patch.object(runner, 'set_state', fail):
            with self.assertRaises(OSError):
                runner.evaluate(self.run)
        self.assertTrue((self.run / 'prediction-commit.json').exists())
        self.assertFalse((self.run / 'test-label-access.json').exists())
        with patch.object(runner, 'predictions', side_effect=AssertionError('Must use cached predictions')):
            runner.evaluate(self.run)

    def test_lock_and_model_tampering_and_source_mismatch(self):
        self.frozen()
        for name in ('lock.json', 'models.joblib', 'protocol.json', 'selection.json'):
            path = self.run / name
            original = path.read_bytes()
            path.write_bytes(original + b' ')
            with self.assertRaises(ValueError):
                runner.evaluate(self.run)
            self.assertFalse((self.run / 'test-label-access.json').exists())
            path.write_bytes(original)
        with patch.object(runner, 'sources', return_value={'changed': 'source'}):
            with self.assertRaisesRegex(ValueError, 'Source-version'):
                runner.evaluate(self.run)
        with patch.object(runner, 'environment', return_value={'changed': 'version'}):
            with self.assertRaisesRegex(ValueError, 'environment'):
                runner.evaluate(self.run)

    def test_missing_lock_components_and_changed_selection(self):
        self.frozen()
        path = self.run / 'lock.json'
        lock = data.read_json(path)
        for key in ('model_details', 'artifact_sha256', 'primary', 'protocol'):
            modified = copy.deepcopy(lock)
            del modified[key]
            path.write_text(json.dumps(modified))
            runner.seal(path)
            with self.assertRaisesRegex(ValueError, 'lock components'):
                runner.evaluate(self.run)
        lock['primary'] = 'logistic_size'
        path.write_text(json.dumps(lock))
        runner.seal(path)
        with self.assertRaisesRegex(ValueError, 'selection changed'):
            runner.evaluate(self.run)

    def test_label_hash_failure_after_prediction_is_recoverable(self):
        self.frozen()
        path = self.dataset / 'test/test_01/events_private/labels.json'
        original = path.read_bytes()
        path.write_bytes(original + b' ')
        with self.assertRaisesRegex(ValueError, 'Label hash'):
            runner.evaluate(self.run)
        self.assertTrue((self.run / 'test-label-access.json').exists())
        before = data.digest(self.run / 'test-predictions.json')
        path.write_bytes(original)
        with patch.object(runner, 'predictions', side_effect=AssertionError('Prediction recovery violation')):
            runner.evaluate(self.run)
        self.assertEqual(before, data.digest(self.run / 'test-predictions.json'))

    def test_uninformative_and_ambiguous_fixture_lifecycle(self):
        another = self.base / 'uninformative'
        another.mkdir()
        protocol, _ = fixtures.fixture(another, informative=False, ambiguous=True)
        with patch.object(runner, 'load_protocol', return_value=protocol):
            runner.select(another, self.protocol_path, self.run)
            runner.freeze(self.run)
            result = runner.evaluate(self.run)
            self.assertEqual(result['pooled']['excluded_windows'], 2)
            self.assertEqual(result['pooled']['support'], 22)
            self.assertTrue(runner.reproduce(self.run)['reproduced'])
            validation = data.read_json(self.run / 'validation.json')
            self.assertEqual(validation['models']['rule']['pooled']['excluded_windows'], 2)

    def test_invalid_stage_order_and_existing_output(self):
        with self.assertRaises(OSError):
            runner.freeze(self.run)
        self.selected()
        with self.assertRaises(FileExistsError):
            self.selected()
        with self.assertRaises(OSError):
            runner.evaluate(self.run)
        runner.freeze(self.run)
        runner.freeze(self.run)
        runner.evaluate(self.run)
        with self.assertRaisesRegex(ValueError, 'after test-label'):
            runner.freeze(self.run)

    def test_changed_predictions_and_postaccess_models_are_rejected(self):
        self.frozen()
        runner.evaluate(self.run)
        for name in ('test-predictions.json', 'models.joblib', 'test-label-access.json', 'test-report.json'):
            path = self.run / name
            original = path.read_bytes()
            path.write_bytes(original + b' ')
            with self.assertRaises(ValueError):
                runner.reproduce(self.run)
            path.write_bytes(original)
        marker = self.run / 'test-label-access.json'
        entry = data.read_json(marker)
        entry['first_access_utc'] = 'changed'
        marker.write_text(json.dumps(entry))
        with self.assertRaisesRegex(ValueError, 'marker changed'):
            runner.evaluate(self.run)

    def test_cli_dispatch(self):
        for stage in ('freeze', 'evaluate', 'reproduce'):
            with patch.object(runner, stage, return_value={'ok': True}) as command:
                with patch('builtins.print'):
                    runner.main([stage, '--run', str(self.run)])
            command.assert_called_once_with(self.run)
        with patch.object(runner, 'select', return_value={'ok': True}) as command:
            with patch('builtins.print'):
                runner.main(['select', '--dataset', str(self.dataset), '--protocol', str(self.protocol_path),
                             '--output', str(self.run)])
        command.assert_called_once_with(self.dataset, self.protocol_path, self.run)

    def test_report_publication_failure_recovers_from_pending_file(self):
        self.frozen()
        original = runner.os.link
        def fail(source, target):
            if Path(target).name == 'test-report.json':
                raise OSError('Synthetic report publication interruption')
            return original(source, target)
        with patch.object(runner.os, 'link', fail):
            with self.assertRaisesRegex(OSError, 'publication'):
                runner.evaluate(self.run)
        self.assertTrue((self.run / 'test-report.json.pending').exists())
        self.assertFalse((self.run / 'test-report.json').exists())
        before = data.digest(self.run / 'test-predictions.json')
        runner.evaluate(self.run)
        self.assertEqual(before, data.digest(self.run / 'test-predictions.json'))
        self.assertTrue(runner.reproduce(self.run)['reproduced'])

    def test_single_class_selection_and_incomplete_selection_components_fail(self):
        for session in self.manifest['sessions']:
            if session['split'] != 'train':
                continue
            path = self.dataset / 'train' / session['assignment_id'] / 'events_private/labels.json'
            rows = data.read_json(path)
            for row in rows:
                row['label'] = 0
            path.write_text(json.dumps(rows))
            session['labels_sha256'] = data.digest(path)
            session['prevalence'].update(positive=0, negative=12)
        self.manifest['splits']['train'].update(positive=0, negative=48)
        fixtures.repin(self.dataset, self.protocol, self.manifest)
        with self.assertRaisesRegex(ValueError, 'both binary classes'):
            self.selected()
        self.assertFalse((self.run / 'selection.json').exists())

    def test_changed_test_schema_and_hashes_fail_before_label_access(self):
        self.frozen()
        for name in ('windows.csv', 'feature-schema.json'):
            path = self.dataset / 'test/test_01/metadata_only' / name
            original = path.read_bytes()
            changed = original + b' ' if name == 'windows.csv' else original.replace(b'"window_s": 5', b'"window_s": 9')
            path.write_bytes(changed)
            with self.assertRaises(ValueError):
                runner.evaluate(self.run)
            self.assertFalse((self.run / 'test-label-access.json').exists())
            path.write_bytes(original)

    def test_immutable_json_publication_rejects_overwrite(self):
        path = self.base / 'immutable.json'
        runner.write_json(path, {'first': True})
        before = data.digest(path)
        with self.assertRaises(FileExistsError):
            runner.write_json(path, {'first': False})
        self.assertEqual(before, data.digest(path))


if __name__ == '__main__':
    unittest.main()

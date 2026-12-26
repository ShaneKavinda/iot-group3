"""Frozen scheduled-to-physical alarm-delivery proof of concept; traffic features only."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import warnings

import joblib
import numpy as np
import sklearn
from sklearn.exceptions import ConvergenceWarning
from sklearn.dummy import DummyClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support, balanced_accuracy_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from delivery_dataset import TARGET, digest
from make_windows import ROOT, FEATURE_COLUMNS, read_features

SOURCE_FILES = ('delivery_dataset.py', 'delivery_inference.py', 'make_windows.py')


def load_split(dataset, split, with_labels=True):
    dataset = Path(dataset)
    manifest = json.loads((dataset / 'events_private/dataset-manifest.json').read_text())
    if manifest['label_target'] != TARGET or (manifest['window_s'], manifest['warmup_s'], manifest['analysis_s']) != (5, 15, 600):
        raise ValueError('Wrong delivery target or window protocol')
    identifiers = [row['session_id'] for row in manifest['sessions']]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError('Duplicate session identities')
    values, labels, keys = [], [], []
    for row in sorted(manifest['sessions'], key=lambda row: row['assignment_id']):
        if row['split'] != split:
            continue
        path = dataset / split / row['assignment_id']
        feature_path = path / 'metadata_only/windows.csv'
        if digest(feature_path) != row['features_sha256']:
            raise ValueError('Feature hash changed')
        matrix = read_features(feature_path)
        values.extend(matrix)
        keys.extend(dict(assignment_id=row['assignment_id'], window_id=index,
                         session_id=row['session_id']) for index in range(len(matrix)))
        if with_labels:
            label_path = path / 'events_private/labels.json'
            if digest(label_path) != row['labels_sha256']:
                raise ValueError('Label hash changed')
            rows = json.loads(label_path.read_text())
            if (len(rows) != len(matrix) or [r['window_id'] for r in rows] != list(range(len(matrix)))
                    or any(type(r['label']) is not int or r['label'] not in (0, 1)
                           or r['ambiguous'] is not False for r in rows)):
                raise ValueError('Incomplete, ambiguous or invalid delivery-label join')
            labels.extend(r['label'] for r in rows)
    if not values:
        raise ValueError('Empty split: ' + split)
    matrix = np.asarray([[np.nan if v is None else v for v in row] for row in values], dtype=float)
    return matrix, np.asarray(labels, dtype=int) if with_labels else None, keys, manifest


def metrics(actual, predicted):
    tn, fp, fn, tp = [int(x) for x in confusion_matrix(actual, predicted, labels=[0, 1]).ravel()]
    precision, recall, f1, _ = precision_recall_fscore_support(
        actual, predicted, average='binary', zero_division=0)
    return dict(precision=float(precision), recall=float(recall) if tp + fn else None,
                f1=float(f1), false_positive_rate=fp / (fp + tn) if fp + tn else None,
                balanced_accuracy=float(balanced_accuracy_score(actual, predicted))
                if tp + fn and tn + fp else None,
                confusion_matrix=[[tn, fp], [fn, tp]], positives=tp + fn, negatives=tn + fp)


def rank(actual, predicted):
    report = metrics(actual, predicted)
    if report['balanced_accuracy'] is None:
        raise ValueError('Selection requires both classes')
    return (report['f1'], report['balanced_accuracy'], -report['false_positive_rate'])


def rule_scores(matrix):
    def column(direction, suffix):
        return np.nan_to_num(matrix[:, FEATURE_COLUMNS.index(direction + '_' + suffix)], nan=0.0)
    return dict(total_packets=column('pico_to_broker', 'packet_count') + column('broker_to_pico', 'packet_count'),
                largest_packet=np.maximum(column('pico_to_broker', 'ip_length_max_bytes'),
                                          column('broker_to_pico', 'ip_length_max_bytes')),
                largest_burst=np.maximum(column('pico_to_broker', 'burst_max_packets'),
                                         column('broker_to_pico', 'burst_max_packets')))


def predictions(bundle, matrix):
    return dict(rule=(rule_scores(matrix)[bundle['rule']['score']] >= bundle['rule']['threshold']).astype(int),
                logistic=(bundle['logistic'].predict_proba(matrix)[:, 1] >= bundle['cutoff']).astype(int),
                majority=bundle['majority'].predict(matrix))


def train(dataset, output):
    output = Path(output).resolve()
    if not output.is_relative_to((ROOT / 'data').resolve()) or output.exists():
        raise ValueError('Choose a new private model directory under data/')
    X, y, train_keys, manifest = load_split(dataset, 'train')
    V, actual, validation_keys, _ = load_split(dataset, 'validation')
    if set(y) != {0, 1} or set(actual) != {0, 1}:
        raise ValueError('Both classes required in training/validation')
    if any(row['event_origin'] != 'simulated' for row in manifest['sessions']
           if row['split'] in ('train', 'validation')):
        raise ValueError('Transfer model selection must use scheduled sessions only')
    table, best_rule, best_logistic = [], None, None
    for name, scores in rule_scores(X).items():
        cuts = sorted({0.0, *map(float, scores), float(max(scores)) + 1}, reverse=True)
        for cut in cuts:
            predicted = (rule_scores(V)[name] >= cut).astype(int)
            score = rank(actual, predicted)
            table.append(dict(model='rule', feature=name, threshold=cut, metrics=metrics(actual, predicted)))
            if best_rule is None or score > best_rule[0]:
                best_rule = (score, dict(score=name, threshold=cut))
    for C in (0.01, 0.1, 1.0, 10.0):
        model = Pipeline([('imputer', SimpleImputer(strategy='median', keep_empty_features=True)),
                          ('scaler', StandardScaler()),
                          ('classifier', LogisticRegression(C=C, solver='lbfgs', max_iter=2000, tol=1e-4))])
        with warnings.catch_warnings():
            warnings.simplefilter('error', ConvergenceWarning)
            model.fit(X, y)
        probability = model.predict_proba(V)[:, 1]
        for cutoff in (0.75, 0.5, 0.25):
            predicted = (probability >= cutoff).astype(int)
            score = rank(actual, predicted)
            table.append(dict(model='logistic', C=C, cutoff=cutoff, metrics=metrics(actual, predicted)))
            if best_logistic is None or score > best_logistic[0]:
                best_logistic = (score, model, C, cutoff)
    primary = 'rule' if best_rule[0] >= best_logistic[0] else 'logistic'
    bundle = dict(rule=best_rule[1], logistic=best_logistic[1], C=best_logistic[2],
                  cutoff=best_logistic[3], prior=float(y.mean()), primary=primary,
                  majority=DummyClassifier(strategy='most_frequent').fit(X, y))
    output.mkdir(parents=True, exist_ok=False)
    joblib.dump(bundle, output / 'models.joblib')
    lock = dict(frozen_at_utc=datetime.now(timezone.utc).isoformat(), label_target=TARGET,
                purpose='scheduled_to_physical_delivery_poc', primary=primary,
                rule=bundle['rule'], C=bundle['C'], cutoff=bundle['cutoff'],
                prior=bundle['prior'], features=list(FEATURE_COLUMNS),
                feature_schema_sha256=manifest['feature_schema_sha256'],
                models_sha256=digest(output / 'models.joblib'),
                dataset_manifest_sha256=digest(Path(dataset) / 'events_private/dataset-manifest.json'),
                source_sha256={name: digest(ROOT / 'pc' / name) for name in SOURCE_FILES},
                sklearn_version=sklearn.__version__, numpy_version=np.__version__,
                joblib_version=joblib.__version__, reference_seeds=list(range(13000, 14000)),
                fit_session_ids=sorted({k['session_id'] for k in train_keys + validation_keys}),
                validation_metrics={name: metrics(actual, result)
                                    for name, result in predictions(bundle, V).items()},
                validation_search=table)
    (output / 'model-lock.json').write_text(json.dumps(lock, indent=2, allow_nan=False))
    (output / 'model-lock.sha256').write_text(digest(output / 'model-lock.json'))
    return lock


def evaluate(run, dataset, output):
    run, dataset, output = Path(run), Path(dataset), Path(output).resolve()
    if not output.is_relative_to((ROOT / 'data').resolve()) or output.exists():
        raise ValueError('Choose a new private evaluation directory under data/')
    if digest(run / 'model-lock.json') != (run / 'model-lock.sha256').read_text():
        raise ValueError('Model lock changed')
    lock = json.loads((run / 'model-lock.json').read_text())
    if (lock['label_target'] != TARGET or lock['models_sha256'] != digest(run / 'models.joblib')
            or lock['features'] != list(FEATURE_COLUMNS)
            or lock['sklearn_version'] != sklearn.__version__
            or lock['numpy_version'] != np.__version__ or lock['joblib_version'] != joblib.__version__
            or any(digest(ROOT / 'pc' / name) != value for name, value in lock['source_sha256'].items())):
        raise ValueError('Frozen model, source or environment changed')
    X, _, keys, manifest = load_split(dataset, 'physical', with_labels=False)
    if (manifest['feature_schema_sha256'] != lock['feature_schema_sha256']
            or any(row['event_origin'] != 'real-demo' for row in manifest['sessions'] if row['split'] == 'physical')
            or {k['session_id'] for k in keys} & set(lock['fit_session_ids'])):
        raise ValueError('Physical evaluation overlaps selection or has wrong schema/origin')
    bundle = joblib.load(run / 'models.joblib')
    predicted = predictions(bundle, X)
    output.mkdir(parents=True, exist_ok=False)
    records = [dict(key, **{name: int(values[i]) for name, values in predicted.items()})
               for i, key in enumerate(keys)]
    (output / 'predictions.json').write_text(json.dumps(records, indent=2))
    (output / 'label-access.json').write_text(json.dumps(dict(
        at_utc=datetime.now(timezone.utc).isoformat(), model_lock_sha256=digest(run / 'model-lock.json'),
        predictions_sha256=digest(output / 'predictions.json'))))
    # All predictions are committed before physical labels are opened.
    _, actual, label_keys, _ = load_split(dataset, 'physical', with_labels=True)
    if label_keys != keys:
        raise ValueError('Feature/label order changed during scoring')
    reports = {name: metrics(actual, result) for name, result in predicted.items()}
    random_reports = [metrics(actual, (np.random.default_rng(seed).random(len(X)) < lock['prior']).astype(int))
                      for seed in lock['reference_seeds']]
    random_summary = {name: dict(mean=float(np.mean([r[name] for r in random_reports])),
                                 p95=float(np.percentile([r[name] for r in random_reports], 95)))
                      for name in ('f1', 'balanced_accuracy')
                      if all(r[name] is not None for r in random_reports)}
    per_session = {}
    for session in sorted({k['session_id'] for k in keys}):
        mask = np.array([k['session_id'] == session for k in keys])
        per_session[session] = {name: metrics(actual[mask], result[mask]) for name, result in predicted.items()}
    report = dict(label_target=TARGET, purpose='exploratory_physical_transfer_poc',
                  primary=lock['primary'], physical_sessions=len(per_session), windows=len(keys),
                  feature_columns=len(FEATURE_COLUMNS), model_lock_sha256=digest(run / 'model-lock.json'),
                  dataset_manifest_sha256=digest(dataset / 'events_private/dataset-manifest.json'),
                  predictions_sha256=digest(output / 'predictions.json'),
                  metrics=reports, per_session=per_session, random_reference=random_summary,
                  model_retrained_on_physical=False, window_s=5,
                  limitation='Historical physical sessions; new independent physical holdouts still required')
    (output / 'metrics.json').write_text(json.dumps(report, indent=2, allow_nan=False))
    (output / 'random-reference.json').write_text(json.dumps(random_reports, indent=2, allow_nan=False))
    plot_timeline(X, actual, keys, predicted, output)
    return report


def plot_timeline(matrix, actual, keys, predicted, output):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    for session in sorted({key['session_id'] for key in keys}):
        mask = np.array([key['session_id'] == session for key in keys])
        left = np.array([15 + key['window_id'] * 5 for key in keys])[mask]
        fig, axes = plt.subplots(2, 1, figsize=(12, 5), sharex=True, constrained_layout=True)
        count = matrix[mask, FEATURE_COLUMNS.index('pico_to_broker_packet_count')]
        axes[0].step(left, count, where='post', color='#34495e')
        axes[0].set_ylabel('Pico packets / 5 s')
        series = [('Delivered alarm', actual[mask]), ('Rule prediction', predicted['rule'][mask]),
                  ('Logistic prediction', predicted['logistic'][mask])]
        for index, (name, values) in enumerate(series):
            selected = values.astype(bool)
            axes[1].barh(np.full(int(selected.sum()), index), np.full(int(selected.sum()), 5),
                         left=left[selected], height=0.55, label=name)
        axes[1].set_yticks(range(3), [name for name, _ in series])
        axes[1].set_xlabel('Seconds since first Pico TCP SYN; each bar is one 5 s window')
        axes[1].set_xlim(15, 615)
        axes[0].set_title('Physical alarm-delivery inference from encrypted traffic — ' + session)
        fig.savefig(output / (session + '-timeline.png'), dpi=160)
        plt.close(fig)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    selection = commands.add_parser('train')
    selection.add_argument('--dataset', type=Path, required=True)
    selection.add_argument('--output', type=Path, required=True)
    scoring = commands.add_parser('evaluate')
    scoring.add_argument('--run', type=Path, required=True)
    scoring.add_argument('--dataset', type=Path, required=True)
    scoring.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = train(args.dataset, args.output) if args.command == 'train' else evaluate(
            args.run, args.dataset, args.output)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, str(error) + '\n')
    print(json.dumps({key: value for key, value in result.items() if key != 'validation_search'}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

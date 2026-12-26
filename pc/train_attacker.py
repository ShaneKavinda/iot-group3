"""M13 select -> freeze -> predict -> score, with reproducible frozen artifacts."""
import argparse
from datetime import datetime, timezone
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import subprocess

import joblib
import numpy as np

from attacker_data import Dataset, FEATURE_COLUMNS, GROUPS, ROOT, Split, digest, load_protocol, read_json
from attacker_metrics import comparison, distribution, report
from attacker_models import permutation_check, predictions, select_models

SOURCE_FILES = ('attacker_data.py', 'attacker_models.py', 'attacker_metrics.py',
                'train_attacker.py', 'make_windows.py', 'extract_metadata.py', 'capture_tools.py')
ACCESS_ROOT = ROOT / 'data/m13_test_access'


def write_json(path, value):
    path = Path(path)
    if path.exists():
        raise FileExistsError('Refusing to overwrite immutable artifact: ' + str(path))
    encoded = json.dumps(value, indent=2, allow_nan=False) + '\n'
    pending = path.with_name(path.name + '.pending')
    with pending.open('w', encoding='utf-8', newline='\n') as target:
        target.write(encoded)
        target.flush()
        os.fsync(target.fileno())
    # Same-directory hard link publishes a complete file and fails if it exists.
    os.link(pending, path)
    pending.unlink()


def seal(path):
    pending = Path(str(path) + '.sha256.pending')
    pending.write_text(digest(path), encoding='ascii')
    pending.replace(Path(str(path) + '.sha256'))


def verify_seal(path):
    expected = Path(str(path) + '.sha256').read_text(encoding='ascii')
    if digest(path) != expected:
        raise ValueError('Artifact seal changed: ' + Path(path).name)
    return expected


def environment():
    return dict(python=platform.python_version(), **{
        name: importlib.metadata.version(name)
        for name in ('numpy', 'scipy', 'scikit-learn', 'joblib', 'threadpoolctl')})


def sources():
    paths = [ROOT / 'pc' / name for name in SOURCE_FILES]
    paths.append(ROOT / 'experiments/phase2_protocol.json')
    return {path.relative_to(ROOT).as_posix(): digest(path) for path in paths}


def set_state(run, stage):
    path = Path(run) / 'state.json'
    stages = ('selected', 'frozen', 'predicted', 'scored')
    if path.exists():
        old = read_json(path)
        if stages.index(old['stage']) > stages.index(stage):
            return
        history = old['history']
        if old['stage'] == stage:
            return
    else:
        history = []
    history.append(dict(stage=stage, utc=datetime.now(timezone.utc).isoformat()))
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(dict(stage=stage, history=history), indent=2), encoding='utf-8')
    temporary.replace(path)


def load_selection(run):
    run = Path(run)
    verify_seal(run / 'selection.json')
    selection = read_json(run / 'selection.json')
    expected_files = {'protocol.json', 'models.joblib', 'search.json',
                      'permutation.json', 'validation.json'}
    if set(selection['artifact_sha256']) != expected_files:
        raise ValueError('Missing selection lock components')
    if selection['source_sha256'] != sources() or selection['versions'] != environment():
        raise ValueError('Source-version or environment mismatch')
    for name, value in selection['artifact_sha256'].items():
        if digest(run / name) != value:
            raise ValueError('Selected artifact changed: ' + name)
    protocol = load_protocol(run / 'protocol.json')
    dataset = Dataset(selection['dataset'], protocol)
    if selection['dataset_manifest_sha256'] != protocol['dataset_manifest_sha256']:
        raise ValueError('Dataset binding changed')
    return selection, dataset, protocol


def model_details(bundle):
    details = {}
    for name, selected in bundle['selected'].items():
        value = dict(config=selected['config'])
        if name.startswith('logistic_'):
            steps = bundle['models'][name].named_steps
            value.update(imputer_statistics=steps['imputer'].statistics_.tolist(),
                         scaler_mean=steps['scaler'].mean_.tolist(),
                         scaler_scale=steps['scaler'].scale_.tolist(),
                         coefficients=steps['logistic'].coef_.tolist(),
                         intercept=steps['logistic'].intercept_.tolist(),
                         classes=steps['logistic'].classes_.tolist())
        details[name] = value
    details['majority'] = dict(classes=bundle['models']['majority'].classes_.tolist(),
                               prior=bundle['models']['majority'].class_prior_.tolist())
    return details


def select(dataset, protocol_path, output):
    protocol = load_protocol(protocol_path)
    dataset = Dataset(dataset, protocol)
    if (ACCESS_ROOT / (protocol['dataset_manifest_sha256'] + '.json')).exists():
        raise ValueError('Test labels already accessed; retuning requires fresh held-out recordings')
    output = Path(output).resolve()
    if not output.is_relative_to((ROOT / 'data').resolve()):
        raise ValueError('Choose a new private run directory under data/')
    output.mkdir(parents=True, exist_ok=False)
    # Persist the prospective design before loading validation observations.
    write_json(output / 'protocol.json', protocol)
    initial_sources, versions = sources(), environment()
    train = dataset.join_labels('train', dataset.load_features('train'))
    validation = dataset.join_labels('validation', dataset.load_features('validation'))
    bundle, table = select_models(train, validation, protocol)
    seeds = list(range(protocol['permutation_seeds']['start'],
                       protocol['permutation_seeds']['stop_exclusive']))
    diagnostic = permutation_check(train, validation,
                                   bundle['selected']['logistic_combined']['config'], seeds)
    observed = bundle['selected']['logistic_combined']['metrics']['pooled']
    diagnostic['review'] = dict(
        observed_validation={m: observed[m] for m in ('f1', 'balanced_accuracy')},
        flags={m: observed[m] <= diagnostic['summary']['pooled'][m]['p95']
               for m in ('f1', 'balanced_accuracy')},
        training_session_prevalence={a: float(np.mean([
            train.labels[i] for i, k in enumerate(train.keys) if k['assignment_id'] == a]))
            for a in train.excluded},
        evidence='Training-only preprocessing; numeric whitelist; within-session shuffles; no test access.',
        interpretation='Flags indicate weak validation separation from permuted labels; retain fixed choices. '
                       'This diagnostic does not establish significance or justify retuning on test.')
    joblib.dump(bundle, output / 'models.joblib')
    write_json(output / 'search.json', table)
    write_json(output / 'permutation.json', diagnostic)
    predicted = predictions(bundle, validation.matrix, protocol)
    validation_report = aggregate_predictions(dataset, 'validation', validation, predicted, bundle['primary'])
    write_json(output / 'validation.json', validation_report)
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    status = subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT, text=True)
    selection = dict(dataset=str(dataset.path), dataset_manifest_sha256=protocol['dataset_manifest_sha256'],
                     split_identities=dataset.manifest['sessions'],
                     protocol_sha256=digest(output / 'protocol.json'),
                     feature_columns=list(FEATURE_COLUMNS), feature_groups=GROUPS,
                     primary=bundle['primary'], selected=bundle['selected'], prior=bundle['prior'],
                     training_support=len(train.labels), validation_support=len(validation.labels),
                     both_classes_verified=True, model_details=model_details(bundle),
                     source_sha256=initial_sources, versions=versions,
                     git=dict(revision=revision, dirty=bool(status), status=status.splitlines()),
                     artifact_sha256={name: digest(output / name) for name in (
                         'protocol.json', 'models.joblib', 'search.json', 'permutation.json', 'validation.json')})
    if initial_sources != sources():
        raise ValueError('Sources changed during selection; retain partial run for investigation')
    write_json(output / 'selection.json', selection)
    seal(output / 'selection.json')
    set_state(output, 'selected')
    return dict(stage='selected', run=str(output), primary=bundle['primary'],
                permutation_flags=diagnostic['review']['flags'])


def freeze(run):
    run = Path(run).resolve()
    if (run / 'test-label-access.json').exists():
        raise ValueError('Cannot freeze after test-label access')
    if (run / 'lock.json').exists():
        verify_lock(run)
        set_state(run, 'frozen')
        return dict(stage='frozen', lock_sha256=digest(run / 'lock.json'))
    selection, dataset, protocol = load_selection(run)
    if not selection['both_classes_verified']:
        raise ValueError('Both training/validation classes must be verified')
    # Revalidate fit/selection splits, never test/pilot derived files.
    for split in ('train', 'validation'):
        data = dataset.join_labels(split, dataset.load_features(split))
        if set(data.labels.tolist()) != {0, 1}:
            raise ValueError('Both classes required before freezing')
    lock = dict(selection_sha256=digest(run / 'selection.json'),
                dataset_manifest_sha256=protocol['dataset_manifest_sha256'],
                artifact_sha256=selection['artifact_sha256'], source_sha256=selection['source_sha256'],
                versions=selection['versions'], protocol=protocol,
                split_identities=selection['split_identities'], primary=selection['primary'],
                model_details=selection['model_details'], prior=selection['prior'],
                frozen_utc=datetime.now(timezone.utc).isoformat())
    write_json(run / 'lock.json', lock)
    seal(run / 'lock.json')
    set_state(run, 'frozen')
    return dict(stage='frozen', lock_sha256=digest(run / 'lock.json'))


def verify_lock(run):
    run = Path(run).resolve()
    verify_seal(run / 'lock.json')
    lock = read_json(run / 'lock.json')
    required = {'selection_sha256', 'dataset_manifest_sha256', 'artifact_sha256', 'source_sha256',
                'versions', 'protocol', 'split_identities', 'primary', 'model_details', 'prior', 'frozen_utc'}
    if set(lock) != required:
        raise ValueError('Missing or unknown lock components')
    selection, dataset, protocol = load_selection(run)
    if (lock['selection_sha256'] != digest(run / 'selection.json') or lock['protocol'] != protocol
            or any(lock[k] != selection[k] for k in (
                'dataset_manifest_sha256', 'artifact_sha256', 'source_sha256', 'versions',
                'split_identities', 'primary', 'model_details', 'prior'))):
        raise ValueError('Frozen selection changed')
    return lock, dataset, protocol


def aggregate_predictions(dataset, split, data, predicted, primary):
    reports = {}
    draws = []
    for name, values in predicted.items():
        result = report(data.labels, values, data.keys, data.excluded)
        if name.startswith('random_'):
            draws.append(dict(seed=int(name.removeprefix('random_')), metrics=result))
        else:
            reports[name] = result
    random = distribution([row['metrics'] for row in draws])
    return dict(split=split, primary=primary, models=reports,
                random_reference=random, random_draws=draws,
                m14_comparison=comparison(reports[primary], reports['majority'], random),
                session_ids={r['assignment_id']: r['session_id'] for r in dataset.sessions(split)},
                feature_columns=len(FEATURE_COLUMNS), window_s=5,
                label_target='actual_activation_or_clearing_onset')


def predict_test(run, lock, dataset, protocol):
    run = Path(run)
    path = run / 'test-predictions.json'
    receipt = run / 'prediction-commit.json'
    if receipt.exists():
        verify_seal(receipt)
        commit = read_json(receipt)
        if (commit['lock_sha256'] != digest(run / 'lock.json')
                or commit['predictions_sha256'] != digest(path)):
            raise ValueError('Committed predictions or lock changed')
        # Recheck schemas and hashes without regenerating cached predictions.
        dataset.load_features('test')
        set_state(run, 'predicted')
        return
    if (run / 'test-label-access.json').exists():
        raise ValueError('Prediction commit missing after test-label access')
    data = dataset.load_features('test')
    bundle = joblib.load(run / 'models.joblib')
    values = predictions(bundle, data.matrix, protocol)
    payload = dict(keys=data.keys, predictions={name: row.tolist() for name, row in values.items()})
    if path.exists():
        if read_json(path) != payload:
            raise ValueError('Partial predictions differ; preserve run for investigation')
    else:
        write_json(path, payload)
    write_json(receipt, dict(lock_sha256=digest(run / 'lock.json'),
                             predictions_sha256=digest(path),
                             utc=datetime.now(timezone.utc).isoformat()))
    seal(receipt)
    set_state(run, 'predicted')


def mark_label_access(run, lock):
    run = Path(run).resolve()
    verify_seal(run / 'prediction-commit.json')
    commit = read_json(run / 'prediction-commit.json')
    binding = dict(run=str(run), lock_sha256=digest(run / 'lock.json'),
                   predictions_sha256=digest(run / 'test-predictions.json'),
                   prediction_commit_sha256=digest(run / 'prediction-commit.json'))
    if commit['lock_sha256'] != binding['lock_sha256'] or commit['predictions_sha256'] != binding['predictions_sha256']:
        raise ValueError('Prediction commit changed before label access')
    ACCESS_ROOT.mkdir(parents=True, exist_ok=True)
    ledger = ACCESS_ROOT / (lock['dataset_manifest_sha256'] + '.json')
    if ledger.exists():
        entry = read_json(ledger)
        if entry['binding'] != binding:
            raise ValueError('Dataset test labels already bound to another run or changed artifacts')
    else:
        entry = dict(binding=binding, first_access_utc=datetime.now(timezone.utc).isoformat())
        write_json(ledger, entry)
    marker = run / 'test-label-access.json'
    if marker.exists():
        if read_json(marker) != entry:
            raise ValueError('First test-label access marker changed')
    else:
        write_json(marker, entry)


def score_predictions(run, lock, dataset, protocol):
    run = Path(run)
    payload = read_json(run / 'test-predictions.json')
    keys, values = payload['keys'], payload['predictions']
    expected_keys = [dict(assignment_id=s['assignment_id'], session_id=s['session_id'], window_id=i)
                     for s in dataset.sessions('test')
                     for i in range(s['prevalence']['included'] + s['prevalence']['ambiguous_excluded'])]
    names = {'rule', 'majority', 'logistic_count_timing', 'logistic_size', 'logistic_combined'} | {
        'random_' + str(seed) for seed in range(protocol['random_seeds']['start'],
                                               protocol['random_seeds']['stop_exclusive'])}
    if keys != expected_keys or set(values) != names:
        raise ValueError('Prediction provenance or detector set changed')
    for row in values.values():
        if len(row) != len(keys) or any(type(v) is not int or v not in (0, 1) for v in row):
            raise ValueError('Malformed committed binary predictions')
    # No model or numeric traffic matrix is passed to the private label scorer.
    mark_label_access(run, lock)
    labeled = dataset.join_labels('test', Split(np.empty((len(keys), 0)), keys))
    if set(labeled.labels.tolist()) != {0, 1}:
        raise ValueError('Pooled test split requires both binary classes')
    included = {(k['assignment_id'], k['window_id']) for k in labeled.keys}
    keep = np.asarray([(k['assignment_id'], k['window_id']) in included for k in keys])
    predicted = {name: np.asarray(row, dtype=int)[keep] for name, row in values.items()}
    result = aggregate_predictions(dataset, 'test', labeled, predicted, lock['primary'])
    result.update(lock_sha256=digest(run / 'lock.json'),
                  predictions_sha256=digest(run / 'test-predictions.json'),
                  dataset_manifest_sha256=lock['dataset_manifest_sha256'],
                  protocol_sha256=digest(run / 'protocol.json'))
    return result


def evaluate(run):
    run = Path(run).resolve()
    lock, dataset, protocol = verify_lock(run)
    predict_test(run, lock, dataset, protocol)
    # Recheck bound sources/models immediately before any private label access.
    verify_lock(run)
    result = score_predictions(run, lock, dataset, protocol)
    path = run / 'test-report.json'
    if path.exists():
        if read_json(path) != result:
            raise ValueError('Scoring recovery differs from existing report')
    else:
        write_json(path, result)
    receipt = run / 'score-commit.json'
    binding = dict(report_sha256=digest(path), lock_sha256=digest(run / 'lock.json'),
                   predictions_sha256=digest(run / 'test-predictions.json'),
                   label_access_sha256=digest(run / 'test-label-access.json'))
    if receipt.exists():
        if read_json(receipt) != binding:
            raise ValueError('Score commit changed')
        verify_seal(receipt)
    else:
        write_json(receipt, binding)
        seal(receipt)
    set_state(run, 'scored')
    return dict(stage='scored', primary=lock['primary'],
                pooled=result['models'][lock['primary']]['pooled'], comparison=result['m14_comparison'])


def reproduce(run):
    run = Path(run).resolve()
    lock, dataset, protocol = verify_lock(run)
    verify_seal(run / 'score-commit.json')
    receipt = read_json(run / 'score-commit.json')
    for key, name in (('report_sha256', 'test-report.json'), ('lock_sha256', 'lock.json'),
                      ('predictions_sha256', 'test-predictions.json'),
                      ('label_access_sha256', 'test-label-access.json')):
        if receipt[key] != digest(run / name):
            raise ValueError('Scored artifact changed: ' + name)
    predict_test(run, lock, dataset, protocol)
    result = score_predictions(run, lock, dataset, protocol)
    if result != read_json(run / 'test-report.json'):
        raise ValueError('Recomputed metrics differ from frozen result')
    return dict(reproduced=True, report_sha256=digest(run / 'test-report.json'),
                predictions_sha256=digest(run / 'test-predictions.json'),
                primary=lock['primary'], scored_again=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    stages = parser.add_subparsers(dest='stage', required=True)
    selection = stages.add_parser('select')
    selection.add_argument('--dataset', type=Path, required=True)
    selection.add_argument('--protocol', type=Path, required=True)
    selection.add_argument('--output', type=Path, required=True)
    for name in ('freeze', 'evaluate', 'reproduce'):
        command = stages.add_parser(name)
        command.add_argument('--run', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.stage == 'select':
            result = select(args.dataset, args.protocol, args.output)
        else:
            result = {'freeze': freeze, 'evaluate': evaluate, 'reproduce': reproduce}[args.stage](args.run)
    except (ValueError, OSError) as exc:
        parser.exit(1, str(exc) + '\n')
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()

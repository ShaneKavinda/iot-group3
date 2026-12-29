"""M21 select -> freeze -> predict -> score, across all four modes together."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import subprocess

import joblib
import numpy as np

from attacker_data import Split, digest, read_json
from attacker_models import select_models
from m21_analysis import fit_position, predict, summarize
from phase4_attacker_data import ACCESS_ROOT, Dataset, MODES, PROTOCOL, ROOT, load_protocol
from train_attacker import environment, model_details, seal, verify_seal, write_json

SOURCE_FILES = ('phase4_attacker_data.py', 'm21_analysis.py', 'run_m21.py',
                'check_m21.py', 'attacker_data.py', 'attacker_models.py',
                'attacker_metrics.py', 'train_attacker.py', 'make_windows.py', 'label_windows.py')


def sources():
    paths = [ROOT / 'pc' / name for name in SOURCE_FILES]
    paths += [PROTOCOL, ROOT / 'experiments/phase4_protocol.json', ROOT / 'results/m20_summary.json']
    return {path.relative_to(ROOT).as_posix(): digest(path) for path in paths}


def select(dataset_path, output, protocol_path=PROTOCOL):
    protocol = load_protocol(protocol_path)
    ledger = ACCESS_ROOT / (protocol['dataset_manifest_sha256'] + '.json')
    if ledger.exists():
        raise ValueError('Test labels already accessed; reselection requires fresh held-out recordings')
    dataset = Dataset(dataset_path, protocol)
    output = Path(output).resolve()
    if not output.is_relative_to((ROOT / 'data').resolve()):
        raise ValueError('Use a new private run directory under data/')
    output.mkdir(parents=True, exist_ok=False)
    initial, versions = sources(), environment()
    write_json(output / 'protocol.json', protocol)
    bundles, selected, tables, validation_reports = {}, {}, {}, {}
    for mode in MODES:
        training = dataset.join_labels(mode, 'train', dataset.load_features(mode, 'train'))
        validation = dataset.join_labels(mode, 'validation', dataset.load_features(mode, 'validation'))
        bundle, table = select_models(training, validation, protocol)
        bundle['position'] = fit_position(training, validation, protocol['windows_per_session'])
        bundles[mode], tables[mode] = bundle, table
        validation_reports[mode] = summarize(validation, predict(bundle, validation, protocol), bundle['primary'])
        selected[mode] = dict(primary=bundle['primary'], selected=bundle['selected'], prior=bundle['prior'],
            position=bundle['position'], model_details=model_details(bundle),
            training_support=len(training.labels), validation_support=len(validation.labels))
    joblib.dump(bundles, output / 'models.joblib')
    write_json(output / 'search.json', tables)
    write_json(output / 'validation.json', validation_reports)
    if initial != sources() or versions != environment() or ledger.exists():
        raise ValueError('Sources/environment changed or test access occurred during selection')
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    status = subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT, text=True)
    result = dict(dataset=str(dataset.path), dataset_manifest_sha256=protocol['dataset_manifest_sha256'],
        modes=selected, source_sha256=initial, versions=versions,
        git=dict(revision=revision, dirty=bool(status), status=status.splitlines()),
        artifact_sha256={name: digest(output / name) for name in
                        ('protocol.json', 'models.joblib', 'search.json', 'validation.json')})
    write_json(output / 'selection.json', result)
    seal(output / 'selection.json')
    return dict(stage='selected', modes={m: selected[m]['primary'] for m in MODES})


def selection(run):
    run = Path(run).resolve()
    verify_seal(run / 'selection.json')
    selected = read_json(run / 'selection.json')
    if set(selected['artifact_sha256']) != {'protocol.json', 'models.joblib', 'search.json', 'validation.json'}:
        raise ValueError('Missing selection components')
    if selected['source_sha256'] != sources() or selected['versions'] != environment():
        raise ValueError('Analysis source or installed versions differ from selection')
    for name, value in selected['artifact_sha256'].items():
        if digest(run / name) != value:
            raise ValueError('Selected artifact changed: ' + name)
    protocol = load_protocol(run / 'protocol.json')
    if selected['dataset_manifest_sha256'] != protocol['dataset_manifest_sha256'] or set(selected['modes']) != set(MODES):
        raise ValueError('Selection dataset binding or modes changed')
    return selected, Dataset(selected['dataset'], protocol), protocol


def freeze(run):
    run = Path(run).resolve()
    selected, dataset, protocol = selection(run)
    if (ACCESS_ROOT / (protocol['dataset_manifest_sha256'] + '.json')).exists():
        raise ValueError('Cannot freeze after test-label access')
    result = dict(selection_sha256=digest(run / 'selection.json'),
                  dataset_manifest_sha256=protocol['dataset_manifest_sha256'])
    if (run / 'lock.json').exists():
        locked(run)
        return dict(stage='frozen')
    for mode in MODES:
        for split in ('train', 'validation'):
            data = dataset.join_labels(mode, split, dataset.load_features(mode, split))
            if set(data.labels.tolist()) != {0, 1}:
                raise ValueError('Both fitting/selection classes required per mode')
    result['frozen_utc'] = datetime.now(timezone.utc).isoformat()
    write_json(run / 'lock.json', result)
    seal(run / 'lock.json')
    return dict(stage='frozen', lock_sha256=digest(run / 'lock.json'))


def locked(run):
    run = Path(run).resolve()
    verify_seal(run / 'lock.json')
    lock = read_json(run / 'lock.json')
    selected, dataset, protocol = selection(run)
    if (lock['selection_sha256'] != digest(run / 'selection.json')
            or lock['dataset_manifest_sha256'] != protocol['dataset_manifest_sha256']):
        raise ValueError('Frozen selection binding changed')
    return selected, dataset, protocol


def predict_test(run):
    run = Path(run).resolve()
    selected, dataset, protocol = locked(run)
    path, receipt = run / 'test-predictions.json', run / 'prediction-commit.json'
    if receipt.exists():
        verify_seal(receipt)
        expected = dict(lock_sha256=digest(run / 'lock.json'), predictions_sha256=digest(path))
        if read_json(receipt) != expected:
            raise ValueError('Committed predictions or lock changed')
        for mode in MODES:
            dataset.load_features(mode, 'test')
        return dict(stage='predicted')
    if (run / 'test-label-access.json').exists():
        raise ValueError('Missing prediction commit after test-label access')
    bundles = joblib.load(run / 'models.joblib')
    if set(bundles) != set(MODES):
        raise ValueError('Missing per-mode models')
    payload = {}
    for mode in MODES:
        data = dataset.load_features(mode, 'test')
        payload[mode] = dict(keys=data.keys, predictions=predict(bundles[mode], data, protocol))
    publish(path, payload)
    publish(receipt, dict(lock_sha256=digest(run / 'lock.json'), predictions_sha256=digest(path)))
    return dict(stage='predicted')


def publish(path, value):
    """Immutable, idempotent artifact publication; interrupted stages can resume."""
    path = Path(path)
    if path.exists():
        verify_seal(path)
        if read_json(path) != value:
            raise ValueError('Existing artifact differs: ' + path.name)
    else:
        write_json(path, value)
        seal(path)


def mark_access(run, protocol):
    run = Path(run).resolve()
    receipt = run / 'prediction-commit.json'
    verify_seal(receipt)
    binding = dict(run=str(run), lock_sha256=digest(run / 'lock.json'),
        predictions_sha256=digest(run / 'test-predictions.json'), prediction_commit_sha256=digest(receipt))
    if read_json(receipt) != {key: binding[key] for key in ('lock_sha256', 'predictions_sha256')}:
        raise ValueError('Prediction commit changed before label access')
    ledger = ACCESS_ROOT / (protocol['dataset_manifest_sha256'] + '.json')
    ACCESS_ROOT.mkdir(parents=True, exist_ok=True)
    if ledger.exists():
        verify_seal(ledger)
        entry = read_json(ledger)
        if entry['binding'] != binding:
            raise ValueError('Test labels already bound to another run or changed predictions')
    else:
        entry = dict(binding=binding, first_access_utc=datetime.now(timezone.utc).isoformat())
        publish(ledger, entry)
    publish(run / 'test-label-access.json', entry)


def score_result(run, dataset, protocol, payload):
    run = Path(run)
    selected, _, _ = locked(run)
    if set(payload) != set(MODES):
        raise ValueError('All modes must be predicted before scoring')
    names = {'rule', 'majority', 'schedule_position', 'logistic_count_timing', 'logistic_size', 'logistic_combined'} | {
        'random_' + str(seed) for seed in range(protocol['random_seeds']['start'], protocol['random_seeds']['stop_exclusive'])}
    # Validate all modes and every vector before marking first label access.
    for mode in MODES:
        keys, values = payload[mode]['keys'], payload[mode]['predictions']
        expected = [dict(assignment_id=r['assignment_id'], session_id=r['session_id'], window_id=i)
                    for r in dataset.sessions(mode, 'test') for i in range(protocol['windows_per_session'])]
        if keys != expected or set(values) != names:
            raise ValueError('Prediction detector set or cross-mode/session identity changed')
        if any(len(v) != len(keys) or any(type(x) is not int or x not in (0, 1) for x in v) for v in values.values()):
            raise ValueError('Malformed committed binary predictions')
    mark_access(run, protocol)
    reports = {}
    for mode in MODES:
        keys, values = payload[mode]['keys'], payload[mode]['predictions']
        data = dataset.join_labels(mode, 'test', Split(np.empty((len(keys), 0)), keys),
                                   test_access=run / 'test-label-access.json')
        if set(data.labels.tolist()) != {0, 1}:
            raise ValueError('Both held-out classes required per mode')
        included = {(k['assignment_id'], k['window_id']) for k in data.keys}
        keep = np.asarray([(k['assignment_id'], k['window_id']) in included for k in keys])
        predictions = {name: np.asarray(v, dtype=int)[keep] for name, v in values.items()}
        reports[mode] = summarize(data, predictions, selected['modes'][mode]['primary'])
    return dict(modes=reports, dataset_manifest_sha256=protocol['dataset_manifest_sha256'],
                protocol_sha256=digest(run / 'protocol.json'), lock_sha256=digest(run / 'lock.json'),
                predictions_sha256=digest(run / 'test-predictions.json'))


def score(run):
    run = Path(run).resolve()
    _, dataset, protocol = locked(run)
    # Scoring cannot generate predictions implicitly: predict is an explicit stage.
    verify_seal(run / 'prediction-commit.json')
    verify_seal(run / 'test-predictions.json')
    result = score_result(run, dataset, protocol, read_json(run / 'test-predictions.json'))
    publish(run / 'test-report.json', result)
    publish(run / 'score-commit.json', dict(report_sha256=digest(run / 'test-report.json'),
        lock_sha256=digest(run / 'lock.json'), predictions_sha256=digest(run / 'test-predictions.json'),
        label_access_sha256=digest(run / 'test-label-access.json')))
    return dict(stage='scored', modes={mode: result['modes'][mode]['primary'] for mode in MODES})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    stages = parser.add_subparsers(dest='stage', required=True)
    command = stages.add_parser('select')
    command.add_argument('--dataset', type=Path, required=True)
    command.add_argument('--output', type=Path, required=True)
    command.add_argument('--protocol', type=Path, default=PROTOCOL)
    for stage in ('freeze', 'predict', 'score'):
        stages.add_parser(stage).add_argument('--run', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.stage == 'select':
            result = select(args.dataset, args.output, args.protocol)
        else:
            result = {'freeze': freeze, 'predict': predict_test, 'score': score}[args.stage](args.run)
        print(result)
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        parser.exit(1, str(error) + '\n')


if __name__ == '__main__':
    raise SystemExit(main())

"""M14 baseline review: try to disprove the M13 result, then decide Gate 2.

Read-only over the private recordings. Nothing here trains, tunes or rescores a
model: committed M13 predictions are re-checked, and the raw captures are
re-processed to confirm that they really produce the published features.
The test labels were already opened by M13, so every control is post hoc.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import json
from pathlib import Path, PurePosixPath
import sys
import tempfile

import numpy as np

from attacker_data import Dataset, digest, load_protocol, read_json
from attacker_metrics import metrics
from attacker_models import rule_predict
from build_dataset import load_plan, prepare_session
from capture_tools import CaptureConfig, ROOT
from extract_metadata import extract, read_metadata
from label_windows import load_aligned_events
from make_windows import FEATURE_COLUMNS, write_features
from train_attacker import aggregate_predictions

EPISODE_WINDOWS = 8  # M10 schedules place one on/off pair per 40 s (eight 5 s windows).
LINEAGE_ONLY_IN_MANIFEST = {'session_directory', 'features_sha256', 'labels_sha256'}


@dataclass
class Session:
    assignment: str
    split: str
    packets: list       # (capture time s, direction, IPv4 length bytes)
    start_s: float      # analysis interval start, capture-relative
    end_s: float
    labels: list
    onsets: list        # (capture time s, 'activated' or 'cleared'); private
    uncertainty_s: float
    problems: list


def recapture_problems(directory):
    """Re-extract metadata from the PCAP; an identical CSV hash is required."""
    quality = read_json(directory / 'pcaps/quality-report.json')
    config = CaptureConfig('', **quality['config'])
    with tempfile.TemporaryDirectory(prefix='m14-') as temporary:
        fresh = extract(directory / 'pcaps/traffic.pcapng', temporary, config, quality['lifecycle'])
    if not fresh['ok']:
        return ['PCAP re-extraction failed: ' + '; '.join(fresh['errors'])]
    if fresh['metadata_sha256'] != digest(directory / 'metadata_only/packets.csv'):
        return ['PCAP re-extraction differs from the saved packet metadata']
    return []


def load_session(assignment, directory, protocol, dataset, expected, check_pcap=True):
    """Rebuild one session from raw evidence and compare it with the dataset."""
    problems = []
    windows, labels, lineage = prepare_session(assignment, directory, protocol)
    for key in set(expected) - LINEAGE_ONLY_IN_MANIFEST:
        if lineage.get(key) != expected[key]:
            problems.append('Lineage differs from the accepted manifest: ' + key)
    saved = Path(dataset) / assignment['split'] / assignment['assignment_id']
    with tempfile.TemporaryDirectory(prefix='m14-') as temporary:
        rebuilt = Path(temporary) / 'windows.csv'
        write_features(rebuilt, windows)
        if not digest(rebuilt) == digest(saved / 'metadata_only/windows.csv') == expected['features_sha256']:
            problems.append('Rebuilt features differ from the accepted dataset')
    label_path = saved / 'events_private/labels.json'
    if digest(label_path) != expected['labels_sha256'] or read_json(label_path) != labels:
        problems.append('Rebuilt labels differ from the accepted dataset')
    if check_pcap:
        problems += recapture_problems(directory)
    quality = read_json(directory / 'pcaps/quality-report.json')
    start = float(lineage['analysis_start_capture_s'])
    events = load_aligned_events(directory, quality, int(start), protocol)['aligned_events']
    origin = float(quality['capture_epoch_origin_s'])
    return Session(
        assignment['assignment_id'], assignment['split'],
        [(float(p['timestamp_s']), p['direction'], int(p['ip_length_bytes']))
         for p in read_metadata(directory / 'metadata_only/packets.csv')],
        start, float(lineage['analysis_end_capture_s']), [row['label'] for row in labels],
        [(row['onset_epoch_s'] - origin, row['transition']) for row in events],
        lineage['clock_uncertainty_s'], problems)


def load_sessions(data, check_pcap=True):
    """Load all ten sessions; `data` is the team's private data directory."""
    data = Path(data)
    reservation, protocol = load_plan(data / 'm12_frozen_plan_v1')
    bindings = read_json(data / 'm12-bindings.json')
    manifest = read_json(data / 'm12_dataset_v1/events_private/dataset-manifest.json')
    expected = {row['assignment_id']: row for row in manifest['sessions']}

    def load(assignment):
        name = assignment['assignment_id']
        directory = data / 'experiments' / PurePosixPath(bindings[name]).name
        return load_session(assignment, directory, protocol, data / 'm12_dataset_v1',
                            expected[name], check_pcap)

    # TShark dominates the run time; four at once keeps the computer usable.
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(load, reservation['assignments']))


def match_onsets(onsets, large, uncertainty, limit_s=5.0):
    """Pair each onset with the next unused large packet; both lists sorted, seconds.

    Returns (delays_s, unmatched onsets, large packets without an onset).
    """
    delays, missed, extra, index = [], 0, 0, 0
    for onset in onsets:
        while index < len(large) and large[index] < onset - uncertainty:
            extra += 1
            index += 1
        if index < len(large) and large[index] - onset <= limit_s:
            delays.append(large[index] - onset)
            index += 1
        else:
            missed += 1
    return delays, missed, extra + len(large) - index


def signal(sessions, threshold):
    """Packet-level link between logged onsets and large packets, per split."""
    result = {}
    for split in ('pilot', 'train', 'validation', 'test'):
        rows = [s for s in sessions if s.split == split]
        delays, missed, extra, sizes, wrong = [], 0, 0, {}, 0
        for s in rows:
            sent = [(t, n) for t, d, n in s.packets if d == 'pico_to_broker' and s.start_s <= t < s.end_s]
            for _, n in sent:
                sizes[n] = sizes.get(n, 0) + 1
            large = [t for t, n in sent if n >= threshold]
            found = match_onsets([t for t, _ in s.onsets], large, s.uncertainty_s)
            delays, missed, extra = delays + found[0], missed + found[1], extra + found[2]
            width = (s.end_s - s.start_s) / len(s.labels)
            flagged = {int((t - s.start_s) // width) for t in large}
            wrong += sum((i in flagged) != bool(v) for i, v in enumerate(s.labels) if v is not None)
        result[split] = {
            'onsets': sum(len(s.onsets) for s in rows), 'matched_large_packets': len(delays),
            'onsets_without_large_packet': missed, 'large_packets_without_onset': extra,
            'delay_median_s': round(float(np.median(delays)), 3) if delays else None,
            'delay_max_s': round(max(delays), 3) if delays else None,
            'max_clock_uncertainty_s': round(max(s.uncertainty_s for s in rows), 3),
            'windows_disagreeing_with_label': wrong,
            'pico_ip_length_counts': {str(k): sizes[k] for k in sorted(sizes)}}
    return result


def position_reference(sessions):
    """Guess from window position alone: how much does the schedule give away?

    Frequencies come from training labels and the cutoff from validation labels;
    no traffic is used. Post hoc control: it was not part of the frozen M13 plan.
    """
    def labels(split):
        rows = np.array([s.labels for s in sessions if s.split == split], dtype=float)
        if np.isnan(rows).any():
            raise ValueError('Position control requires unambiguous windows')
        return rows

    rate = labels('train').mean(axis=0)
    validation, test = labels('validation'), labels('test')
    def score(actual, cutoff):
        return metrics(actual.ravel().astype(int), np.tile(rate >= cutoff, len(actual)).astype(int))
    cutoffs = [c for c in sorted(set(rate), reverse=True) if c > 0]
    best = max(cutoffs, key=lambda c: score(validation, c)['f1'])
    names = [s.assignment for s in sessions if s.split == 'test']
    return {'cutoff': float(best), 'pooled': score(test, best),
            'per_session': {n: score(row[None], best) for n, row in zip(names, test)}}


def shifted_labels(predicted, actual):
    """F1 after rotating each session's labels; a real link must need zero shift."""
    predicted, actual = np.asarray(predicted), np.asarray(actual)
    scores = {k: metrics(np.roll(actual, k, axis=1).ravel(), predicted.ravel())['f1']
              for k in range(actual.shape[1])}
    others = {k: v for k, v in scores.items() if k}
    whole = [v for k, v in others.items() if k % EPISODE_WINDOWS == 0]
    return {'unshifted_f1': scores[0], 'mean_shifted_f1': float(np.mean(list(others.values()))),
            'max_shifted_f1': max(others.values()), 'max_shift_windows': max(others, key=others.get),
            'mean_f1_at_whole_40s_episodes': float(np.mean(whole)) if whole else None}


def same_position_check(predicted, actual):
    """Compare only windows at the same place in the 40 s cycle, where time cannot help."""
    predicted, actual = np.asarray(predicted), np.asarray(actual)
    phase = np.arange(actual.shape[1]) % EPISODE_WINDOWS
    rows = {}
    for value in range(EPISODE_WINDOWS):
        truth, guess = actual[:, phase == value].ravel(), predicted[:, phase == value].ravel()
        if set(truth.tolist()) == {0, 1}:
            rows[str(value)] = {'positive': int(truth.sum()), 'negative': int((truth == 0).sum()),
                                'errors': int((truth != guess).sum())}
    return {'mixed_phases': rows, 'windows': sum(r['positive'] + r['negative'] for r in rows.values()),
            'errors': sum(r['errors'] for r in rows.values())}


def check_m13(run, dataset, published):
    """Re-check the frozen M13 evidence without refitting or unpickling models."""
    run, problems = Path(run), []
    lock, receipt = read_json(run / 'lock.json'), read_json(run / 'prediction-commit.json')
    for name, key in (('lock.json', 'lock_sha256'), ('test-predictions.json', 'predictions_sha256'),
                      ('test-report.json', 'report_sha256'), ('selection.json', 'selection_sha256')):
        if digest(run / name) != published[key]:
            problems.append('M13 artifact differs from published evidence: ' + name)
    for name, value in lock['artifact_sha256'].items():
        if digest(run / name) != value:
            problems.append('M13 locked artifact changed: ' + name)
    for name, value in lock['source_sha256'].items():
        if digest(ROOT / name) != value:
            problems.append('M13 source changed since the freeze: ' + name)
    access = read_json(run / 'test-label-access.json')['first_access_utc']
    if not lock['frozen_utc'] < receipt['utc'] < access:
        problems.append('Freeze, prediction and label-access order is wrong')
    features = dataset.load_features('test')
    saved = read_json(run / 'test-predictions.json')
    if saved['keys'] != features.keys:
        problems.append('Prediction window order changed')
    rule = rule_predict(lock['model_details']['rule']['config'], features.matrix)
    if saved['predictions']['rule'] != rule.tolist():
        problems.append('Primary rule does not reproduce its saved predictions')
    labeled = dataset.join_labels('test', features)
    if len(labeled.keys) != len(features.keys):
        raise ValueError('Controls require the accepted test split without exclusions')
    predicted = {k: np.asarray(v, dtype=int) for k, v in saved['predictions'].items()}
    report = aggregate_predictions(dataset, 'test', labeled, predicted, lock['primary'])
    original = read_json(run / 'test-report.json')
    if any(report[key] != original[key] for key in report):
        problems.append('Recomputed M13 metrics differ from the frozen report')
    return problems, lock, report, predicted, labeled, features


def missed_by_timing(features, labels, predicted):
    """Explain timing-only misses: did the window contain any extra Pico packets?"""
    count = features.matrix[:, FEATURE_COLUMNS.index('pico_to_broker_packet_count')]
    usual = float(np.median(count[labels == 0]))
    missed = (labels == 1) & (predicted == 0)
    return {'missed_event_windows': int(missed.sum()), 'usual_event_free_packet_count': usual,
            'missed_with_usual_packet_count': int((missed & (count == usual)).sum()),
            'detected_with_usual_packet_count': int(((labels == 1) & (predicted == 1) & (count == usual)).sum())}


def gate_decision(problems, pcap_checked, comparison, model, position, signals):
    """Frozen M13/M14 numerical rule plus the review conditions of M14."""
    def beats(a, b):
        return a['f1'] > b['f1'] and a['balanced_accuracy'] > b['balanced_accuracy']
    checks = {
        'evidence_rebuilt_without_differences': not problems,
        'pcap_reextraction_performed': pcap_checked,
        'frozen_numerical_rule': comparison['numerical_rule_passed'],
        'beats_schedule_position_reference_pooled_and_per_session': (
            beats(model['pooled'], position['pooled'])
            and all(beats(v, position['per_session'][k]) for k, v in model['per_session'].items())),
        'every_test_onset_followed_by_large_packet': signals['test']['onsets_without_large_packet'] == 0,
        'no_unexplained_large_packet_in_test': signals['test']['large_packets_without_onset'] == 0}
    return {'checks': checks, 'passed': all(checks.values())}


def compact(result):
    keys = ('precision', 'recall', 'f1', 'false_positive_rate', 'balanced_accuracy', 'confusion_matrix')
    return {key: result[key] for key in keys}


def review(data, check_pcap=True):
    """Run every check. Returns (public aggregate report, sessions for plotting)."""
    data = Path(data)
    published = read_json(ROOT / 'results/m13_summary.json')
    dataset = Dataset(data / 'm12_dataset_v1', load_protocol(ROOT / 'experiments/m13_protocol.json'))
    problems, lock, m13, predicted, labeled, features = check_m13(data / 'm13_v1', dataset, published)
    sessions = load_sessions(data, check_pcap)
    problems += [s.assignment + ': ' + p for s in sessions for p in s.problems]
    threshold = lock['model_details']['rule']['config']['threshold']
    count = len(dataset.sessions('test'))
    primary = predicted[lock['primary']].reshape(count, -1)
    actual = labeled.labels.reshape(count, -1)
    signals, position = signal(sessions, threshold), position_reference(sessions)
    model = m13['models'][lock['primary']]
    result = {
        'milestone': 'M14', 'mode': 'B0', 'primary': lock['primary'], 'threshold_ip_bytes': threshold,
        'dataset_manifest_sha256': published['dataset_manifest_sha256'],
        'm13_report_sha256': published['report_sha256'],
        'source_sha256': {'pc/' + n: digest(ROOT / 'pc' / n) for n in ('review_baseline.py', 'plot_baseline.py')},
        'integrity': {'sessions_rebuilt': len(sessions), 'pcap_reextracted': check_pcap, 'problems': problems},
        'signal': signals,
        'test_models': {k: compact(v['pooled']) for k, v in m13['models'].items()},
        'random_reference_f1': m13['random_reference']['pooled']['f1'],
        'post_hoc_controls': {
            'schedule_position_reference': {
                'cutoff': position['cutoff'], 'pooled': compact(position['pooled']),
                'per_session': {k: compact(v) for k, v in position['per_session'].items()}},
            'rotated_labels': shifted_labels(primary, actual),
            'same_position_windows': same_position_check(primary, actual),
            'timing_only_misses': missed_by_timing(features, labeled.labels, predicted['logistic_count_timing'])},
        'gate_2': gate_decision(problems, check_pcap, m13['m14_comparison'], model, position, signals)}
    return result, sessions


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, default=ROOT / 'data', help='Private team data directory')
    parser.add_argument('--output', type=Path, default=ROOT / 'results/phase2_baseline_summary.json')
    parser.add_argument('--figures', type=Path, help='Also write the review figures to this directory')
    parser.add_argument('--skip-pcap', action='store_true', help='Skip TShark; Gate 2 then cannot pass')
    args = parser.parse_args(argv)
    result, sessions = review(args.data, not args.skip_pcap)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    if args.figures:
        from plot_baseline import render
        render(result, sessions, args.figures)
    print(json.dumps({'integrity': result['integrity'], 'gate_2': result['gate_2']}, indent=2))
    return 0 if result['gate_2']['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())

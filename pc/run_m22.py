"""Build immutable M22 costs from accepted M20 raw evidence, never new runs."""
import argparse
import importlib.metadata
from pathlib import Path
import platform
import subprocess

from build_phase4_dataset import verify_attempt
from extract_metadata import read_metadata
from make_windows import write_features
from m10_evidence import assess as assess_clock, rows
import m20_common as common
import m22_metrics as metrics
from train_attacker import seal, verify_seal, write_json

ROOT = common.ROOT
PROTOCOL = ROOT / 'experiments/m22_protocol.json'
SOURCES = ('run_m22.py', 'check_m22.py', 'm22_metrics.py', 'm20_common.py',
           'build_phase4_dataset.py', 'm10_evidence.py', 'check_m09.py', 'check_m16.py',
           'check_m17.py', 'm15_evidence.py', 'run_m19_pilots.py', 'reconcile_m08.py',
           'capture_tools.py', 'extract_metadata.py', 'make_windows.py', 'label_windows.py',
           'train_attacker.py', 'attacker_data.py', 'generate_schedule.py', 'build_dataset.py')


def design():
    protocol = common.read(PROTOCOL)
    phase4, _, _ = common.frozen()
    if (protocol['revision'] != 'm22-costs-v1' or protocol['modes'] != ['B0', 'D1', 'D2', 'D3']
            or protocol['sessions'] != 32 or protocol['paired_blocks'] != 8
            or protocol['phase4_protocol_sha256'] != common.sha(common.PROTOCOL)
            or protocol['bandwidth'] != dict(byte_layer='IPv4 total length', direction='pico_to_broker',
                anchor='first_pico_syn', start_s=phase4['window_rules']['warmup_s'],
                end_s=phase4['window_rules']['warmup_s'] + phase4['window_rules']['analysis_s'],
                boundary='half_open', keep_ack_only_packets=True, keep_retransmissions=True,
                secondary_scope='whole selected capture including connection setup and closure')
            or protocol['latency']['receipt_resolution_s'] != 0.000001):
        raise ValueError('Unsupported M22 accounting rules or changed phase-4 protocol')
    return protocol


def sources():
    paths = [ROOT / 'pc' / name for name in SOURCES]
    paths += [PROTOCOL, common.PROTOCOL, ROOT / 'results/m19_summary.json', ROOT / 'results/m20_summary.json']
    return {path.relative_to(ROOT).as_posix(): common.sha(path) for path in paths}


def inputs(state_path, dataset_path):
    state_path, dataset_path = common.private_path(state_path), common.private_path(dataset_path)
    state, phase4, _ = common.load_state(state_path)
    protocol, accepted = design(), common.read(ROOT / 'results/m20_summary.json')
    manifest_path = dataset_path / 'dataset-manifest.json'
    if (accepted.get('ok') is not True or accepted.get('milestone_complete') is not True
            or accepted['accepted_recordings'] != 32
            or common.sha(manifest_path) != accepted['dataset_manifest_sha256']
            or common.sha(manifest_path) != protocol['dataset_manifest_sha256']):
        raise ValueError('M22 requires the accepted M20 dataset')
    manifest = common.read(manifest_path)
    if (manifest.get('accepted_for_evaluation') is not True or len(manifest['records']) != 32
            or manifest['state_sha256'] != common.sha(state_path)
            or manifest['protocol_sha256'] != protocol['phase4_protocol_sha256']
            or manifest['reservations_sha256'] != state['reservations_sha256']
            or manifest['attempts'] != state['assignments']):
        raise ValueError('Dataset and collection state no longer match M20 acceptance')
    for row, entry in zip(state['assignments'], manifest['records']):
        if (row['status'] != 'accepted' or any(row[k] != entry[k] for k in
                ('assignment_id', 'block_id', 'mode', 'split', 'schedule_sha256'))
                or row['attempts'][-1]['manifest_sha256'] != entry['accepted_manifest_sha256']):
            raise ValueError('Changed accepted assignment or reserved order')
        for key in ('features', 'labels'):
            path = (dataset_path / entry[key]).resolve()
            if not path.is_relative_to(dataset_path) or common.sha(path) != entry[key + '_sha256']:
                raise ValueError('Accepted derived artifact changed or escaped dataset')
    return state, phase4, manifest


def session_cost(protocol, state, assignment, entry, output):
    output = Path(output)
    checked, accepted = verify_attempt(protocol, state, assignment, output)
    if checked['session_id'] != entry['session_id']:
        raise ValueError('Accepted dataset session differs from raw evidence')
    rebuilt = output / 'rebuilt-windows.csv'
    write_features(rebuilt, checked['windows'])
    if common.sha(rebuilt) != entry['features_sha256']:
        raise ValueError('Fresh metadata no longer reproduces accepted feature table')
    folder = common.private_path(assignment['attempts'][-1]['run_directory'])
    aligned = assess_clock(folder)
    if not aligned['ok']:
        raise ValueError('Fresh M10 calibration/reconciliation failed')
    receipt_path = folder / 'receipts.jsonl'
    receipts, records = rows(receipt_path), rows(folder / 'events_private/device-private.jsonl')
    lines = (folder / 'device.log').read_text(encoding='utf-8').splitlines()
    metrics.corroborate(receipts, (folder / 'subscriber.log').read_text(encoding='utf-8').splitlines(),
                        lines, checked['session_id'])
    accounting = design()
    scope = accounting['bandwidth']
    wire = metrics.bandwidth(read_metadata(output / 'metadata_only/packets.csv'), scope['start_s'], scope['end_s'])
    if wire['primary']['ipv4_bytes'] != sum(r['pico_to_broker_ip_bytes'] for r in checked['windows']):
        raise ValueError('Primary byte accounting disagrees with frozen metadata windows')
    delays = metrics.latency(aligned['aligned_events'], receipts, checked['capture']['capture_epoch_origin_s'],
        scope['start_s'], scope['end_s'], accounting['latency']['receipt_resolution_s'])
    if not delays['observations']:
        raise ValueError('No eligible calibrated event latencies')
    return dict(assignment_id=assignment['assignment_id'], block_id=assignment['block_id'],
        split=assignment['split'], mode=assignment['mode'], schedule_sha256=assignment['schedule_sha256'],
        session_id=checked['session_id'], bandwidth=wire, latency=delays,
        reliability=metrics.reliability(records, receipts, lines, checked['session_id']),
        continuous_ticks_verified=True, clock_mapping=aligned['clock_mapping'],
        tick_wraps_observed=aligned['tick_wraps_observed'], tshark_version=checked['capture']['tshark_version'],
        accepted_manifest_sha256=assignment['attempts'][-1]['manifest_sha256'],
        source_artifacts=dict(accepted['artifacts'], receipts=dict(path=str(receipt_path), sha256=common.sha(receipt_path))))


def analyze(state_path, dataset_path, output):
    output = common.private_path(output)
    state_path, dataset_path = common.private_path(state_path), common.private_path(dataset_path)
    state, phase4, dataset = inputs(state_path, dataset_path)
    initial, protocol = sources(), design()
    state_sha, dataset_sha = common.sha(state_path), common.sha(dataset_path / 'dataset-manifest.json')
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / 'protocol.json', protocol)
    records = []
    for row, entry in zip(state['assignments'], dataset['records']):
        record = session_cost(phase4, state, row, entry, output / 'reviews' / row['assignment_id'])
        records.append(record)
        print('M22 reviewed ' + row['assignment_id'], flush=True)
    pairs = metrics.paired(records)
    if len(records) != 32 or len(pairs) != 32 or any(sum(r['mode'] == m for r in records) != 8 for m in protocol['modes']):
        raise ValueError('M22 requires all 32 sessions and eight complete paired blocks')
    report = dict(revision='m22-costs-v1', dataset_manifest_sha256=dataset_sha,
        state_sha256=state_sha, protocol_sha256=common.sha(PROTOCOL),
        records=records, pairs=pairs, modes=metrics.aggregate(records, pairs))
    if (initial != sources() or state_sha != common.sha(state_path)
            or dataset_sha != common.sha(dataset_path / 'dataset-manifest.json')):
        raise ValueError('Analysis sources or accepted inputs changed during measurement')
    for record in records:
        for artifact in record['source_artifacts'].values():
            if common.sha(common.private_path(artifact['path'])) != artifact['sha256']:
                raise ValueError('Raw evidence changed during measurement')
    write_json(output / 'cost-report.json', report)
    seal(output / 'cost-report.json')
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    status = subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT, text=True)
    manifest = dict(state=str(state_path), dataset=str(dataset_path), state_sha256=state_sha,
        dataset_manifest_sha256=dataset_sha, protocol_sha256=common.sha(output / 'protocol.json'),
        report_sha256=common.sha(output / 'cost-report.json'), source_sha256=initial,
        versions=dict(python=platform.python_version(), numpy=importlib.metadata.version('numpy')),
        git=dict(revision=revision, dirty=bool(status), status=status.splitlines()))
    write_json(output / 'analysis-manifest.json', manifest)
    seal(output / 'analysis-manifest.json')
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--dataset', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = analyze(args.state, args.dataset, args.output)
        print(dict(recordings=len(result['records']), modes=list(result['modes'])))
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        parser.exit(1, 'M22 stopped; partial output retained: ' + str(error) + '\n')


if __name__ == '__main__':
    raise SystemExit(main())

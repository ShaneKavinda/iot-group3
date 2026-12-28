"""Review paired pilots and freeze the four-mode protocol before M20 collection."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
import secrets

from build_dataset import schedule_identity
from capture_tools import CaptureConfig
from extract_metadata import extract, read_metadata
from generate_schedule import generate, load, save
from label_windows import label_windows, load_aligned_events, prevalence
from make_windows import make_windows, feature_schema, write_features
import run_m19_pilots as pilots

MODES = ('B0', 'D1', 'D2', 'D3')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def review_pilots(plan_path, output):
    """Regenerate metadata-only windows and private onset labels in all modes."""
    plan_path, output = Path(plan_path), Path(output)
    plan = json.loads(plan_path.read_text())
    if plan['status'] != 'collected' or len(plan['assignments']) != 8:
        raise ValueError('Require a completed eight-run pilot plan')
    rules = json.loads((pilots.ROOT / 'experiments/phase2_protocol.json').read_text())
    rules = {key: value for key, value in rules.items() if key not in
             ('mode', 'revision', 'status', 'split_counts', 'extension_rule')}
    sessions, summary, patterns, sources, contracts = set(), [], set(), [], []
    for index, row in enumerate(plan['assignments']):
        folder = Path(row['run_directory'])
        if row['status'] != 'collected':
            raise ValueError('Uncollected pilot assignment')
        pilots.review(folder, row['mode'], plan, row)
        destination = output / ('pilot_{:02d}_{}'.format(row['block'], row['mode']))
        life = json.loads((folder / 'pcaps/capture-lifecycle.json').read_text())
        quality = extract(folder / 'pcaps/traffic.pcapng', destination, CaptureConfig(**life['config']), life)
        saved = json.loads((folder / 'pcaps/quality-report.json').read_text())
        if not quality['ok'] or any(quality[key] != saved[key] for key in ('capture_sha256', 'metadata_sha256')):
            raise ValueError('Fresh capture/metadata extraction differs or failed')
        windows, start = make_windows(read_metadata(destination / 'metadata_only/packets.csv'), rules)
        evidence = load_aligned_events(folder, quality, start, rules)
        session = evidence['session_id']
        if session in sessions:
            raise ValueError('Pilot session reused')
        sessions.add(session)
        labels = label_windows(evidence['aligned_events'], session, quality['capture_epoch_origin_s'], start, rules)
        counts = prevalence(labels)
        if not counts['positive'] or not counts['negative']:
            raise ValueError('Pilot lacks both classes after ambiguity exclusion')
        write_features(destination / 'metadata_only/windows.csv', windows)
        (destination / 'events_private/labels.json').write_text(json.dumps(labels, indent=2))
        lines = (folder / 'device.log').read_text().splitlines()
        attempts = pilots.check_m16.fields(lines, 'M07 publish_attempt ')
        contract = {(item['topic'], int(item['qos'])) for item in attempts}
        if len(contract) != 1 or next(iter(contract))[1] != 0:
            raise ValueError('Pilot topic/QoS differs from the primary protocol')
        contracts.append(next(iter(contract)))
        diagnostics = pilots.check_m16.fields(lines, 'M08 diag ')
        if any(int(item['reconnect_count']) or item['connected'] != '1' for item in diagnostics):
            raise ValueError('Primary pilot contains a reconnect/disconnected diagnostic')
        if any('event=dropped' in line for line in lines):
            raise ValueError('Primary pilot contains queue overflow')
        manifest = json.loads((folder / 'manifest.json').read_text())
        target = plan['settings']['padding_target_bytes'] if row['mode'] in ('D1', 'D3') else None
        if (manifest.get('padding_target_bytes') != target
                or manifest['on_c'] != plan['settings']['on_c']
                or manifest['off_c'] != plan['settings']['off_c']):
            raise ValueError('Pilot padding or thresholds differ from planned controls')
        sources.append(manifest['deployed_sha256'])
        patterns.add(schedule_identity(load(folder / 'events_private/schedule.json')))
        heap = [int(item['free_heap_bytes']) for item in pilots.check_m16.fields(lines, 'elapsed_s=') + diagnostics]
        summary.append(dict(block=row['block'], mode=row['mode'], session_id=session,
            schedule_sha256=manifest['schedule_sha256'],
            run_directory=str(folder.resolve().relative_to(pilots.ROOT.resolve())).replace('\\', '/'),
            windows=len(windows), prevalence=counts,
            min_sampled_heap_bytes=min(heap), max_queue=max(int(item['queued_events']) for item in diagnostics),
            clock_uncertainty_s=evidence['clock_mapping']['uncertainty_s'],
            capture_sha256=quality['capture_sha256'], metadata_sha256=quality['metadata_sha256'],
            features_sha256=sha(destination / 'metadata_only/windows.csv'),
            labels_sha256=sha(destination / 'events_private/labels.json')))
    if (len(set(contracts)) != 1 or any(source != plan['source_sha256'] for source in sources)
            or any(Counter(row['mode'] for row in summary if row['block'] == block) != Counter(MODES)
                   for block in (1, 2)) or len(patterns) != 2):
        raise ValueError('Pilots are not two source-matched, paired four-mode blocks')
    if any(len({row['schedule_sha256'] for row in summary if row['block'] == block}) != 1 for block in (1, 2)):
        raise ValueError('Each pilot block must replay exactly one schedule')
    return plan, rules, summary, patterns, dict(topic=contracts[0][0], qos=0)


def reserve(output, used_seeds, used_patterns, order_seed, settings=None):
    """Reserve eight independent paired schedule blocks and balanced mode order."""
    rng = random.Random(order_seed)
    base = list(MODES)
    rng.shuffle(base)
    offsets = list(range(4)) * 2
    rng.shuffle(offsets)
    rows = []
    splits = ['train'] * 4 + ['validation'] * 2 + ['test'] * 2
    for index, split in enumerate(splits):
        while True:
            seed = secrets.randbits(32)
            controls = settings or dict(duration_s=600, episodes=15, on_c=22.5, off_c=22.0)
            document = generate(seed, **{key: controls[key] for key in ('duration_s', 'episodes', 'on_c', 'off_c')})
            pattern = schedule_identity(document)
            if seed not in used_seeds and pattern not in used_patterns:
                break
        used_seeds.add(seed)
        used_patterns.add(pattern)
        name = 'block_{:02d}.json'.format(index + 1)
        digest = save(document, output / 'schedules' / name)
        offset = offsets[index]
        rows.append(dict(block_id='block_{:02d}'.format(index + 1), split=split, seed=seed,
            schedule_file='schedules/' + name, schedule_sha256=digest, realized_sha256=pattern,
            mode_order=base[offset:] + base[:offset]))
    rng.shuffle(rows)
    for index, row in enumerate(rows):
        row['collection_position'] = index + 1
    return rows


def freeze(plan_path, output, order_seed):
    """Write immutable private evidence and public protocol/template artifacts."""
    output = Path(output).resolve()
    if not output.is_relative_to((pilots.ROOT / 'data').resolve()):
        raise ValueError('Store private freeze evidence under data/')
    public = pilots.ROOT / 'experiments'
    destinations = [public / 'phase4_protocol.json', public / 'phase4_manifest.example.json']
    if any(path.exists() for path in destinations):
        raise ValueError('Frozen protocol/template already exists; preserve the existing freeze')
    output.mkdir(parents=True, exist_ok=False)
    plan, rules, reviewed, patterns, contract = review_pilots(plan_path, output)
    known_patterns = set(patterns)
    for path in (pilots.ROOT / 'data/experiments').glob('*/events_private/schedule.json'):
        known_patterns.add(schedule_identity(load(path)))
    reserved = reserve(output, pilots.known_seeds(), known_patterns, order_seed, plan['settings'])
    frozen_at = datetime.now(timezone.utc).isoformat()
    reservation = dict(schema_version=1, revision='m19-phase4-v1', reserved_at_utc=frozen_at,
        order_seed=order_seed, blocks=reserved,
        assignments=[dict(assignment_id=block['block_id'] + '_' + mode,
            block_id=block['block_id'], split=block['split'], mode=mode,
            schedule_file=block['schedule_file'], schedule_sha256=block['schedule_sha256'],
            seed=block['seed']) for block in reserved for mode in block['mode_order']])
    reservation_path = output / 'reservations.json'
    reservation_path.write_text(json.dumps(reservation, indent=2) + '\n')
    protocol = dict(schema_version=1, revision='m19-phase4-v1', status='frozen_after_pilots',
        frozen_at_utc=frozen_at, modes=list(MODES), settings=plan['settings'],
        publication_contract=contract, window_rules=rules, feature_schema=feature_schema(rules),
        source_sha256=plan['source_sha256'], split_counts_per_mode=dict(train=4, validation=2, test=2),
        final_recordings=32, pilots_excluded=True, order_seed=order_seed,
        reservations_file=str(reservation_path.relative_to(pilots.ROOT)).replace('\\', '/'),
        reservations_sha256=sha(reservation_path), network_controls=dict(smps='No SMPS',
            requirements='Record adapter setting, AP/channel/location and interface per session; retain the same bench.'),
        byte_layer='IPv4 total length', latency_method='USB affine clock mapping; report uncertainty',
        references=['majority', 'random', 'M14 schedule-only'],
        exclusion_rules=['Missing evidence or mismatched sources/configuration/schedule',
            'M10/M11/mode-contract audit failure or clock uncertainty > 0.5 s',
            'Runtime reset, reconnect, publication failure, unexplained loss or queue overflow',
            'Keep retransmissions; permit only M11-reviewed recovered TCP gaps',
            'Exclude individual ambiguous windows using the unchanged uncertainty-edge rule'],
        rerun_policy='Retain rejected attempts; repeat the same reserved mode/block with a fresh session; never move splits.',
        extensions='None; no additional modes, QoS variants, window sizes or model tuning in M19.')
    template = dict(template_not_record=True, protocol_revision=protocol['revision'],
        assignment_id='REPLACE_WITH_RESERVED_BLOCK_AND_MODE', block_id='REPLACE_WITH_BLOCK_ID',
        split='REPLACE_WITH_RESERVED_SPLIT', mode='REPLACE_WITH_B0_D1_D2_D3',
        session_id='REPLACE_WITH_ACTUAL_DEVICE_SESSION', run_directory='data/experiments/REPLACE',
        schedule_sha256='REPLACE_FROM_PRIVATE_RESERVATION', source_sha256=plan['source_sha256'],
        event_origin='simulated', sampling_ms=1000, publish_ms=5000, filter_window=3,
        padding_target_bytes=None, padding_rule='320 for D1/D3; null for B0/D2',
        mqtt_topic=contract['topic'], mqtt_qos=0, tls_peer_verified=None,
        network=dict(smps=None, ap=None, channel=None, location=None, capture_interface=None),
        artifacts={name:dict(path=None, sha256=None) for name in
            ('pcap', 'metadata', 'private_events', 'clock', 'subscriber', 'device_log', 'run_manifest')},
        versions=dict(python=None, firmware=None, mqtt_client=None, tshark=None),
        faults=[], accepted=None, exclusion_reason=None)
    review = dict(milestone='M19', ok=True, milestone_complete=True, pilots=reviewed,
        pilot_plan_sha256=sha(plan_path), settings_changed=False,
        heap_decision='Retain tested settings: no exhaustion/resets/publication failures. B0/D1 headroom remains small; sampled heap is not transient margin.',
        network_limit='Pilot driver settings were not saved; do not retrospectively attribute timing to No SMPS. Record settings for final runs.',
        final_recordings=32, independent_blocks=8, protocol_sha256=None,
        audit_source_sha256={name:sha(Path(__file__).parent / name) for name in
            ('freeze_m19.py', 'make_windows.py', 'label_windows.py', 'run_m19_pilots.py')})
    for path, value in zip(destinations, (protocol, template)):
        with path.open('x', encoding='utf-8') as stream:
            stream.write(json.dumps(value, indent=2) + '\n')
    review['protocol_sha256'] = sha(destinations[0])
    (output / 'review.json').write_text(json.dumps(review, indent=2) + '\n')
    (pilots.ROOT / 'results/m19_summary.json').write_text(json.dumps(review, indent=2) + '\n')
    return dict(ok=True, milestone_complete=True, frozen_protocol=str(destinations[0]),
                private_review=str(output / 'review.json'), reservations=str(reservation_path))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pilot-plan', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--order-seed', type=int, default=19019)
    args = parser.parse_args(argv)
    try:
        result = freeze(args.pilot_plan, args.output, args.order_seed)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print('M19 freeze failed: ' + str(error))
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

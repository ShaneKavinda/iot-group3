"""Reserve independent schedules before collection; audit and build M12 datasets."""
import argparse
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import time

from generate_schedule import generate, encode, load
from extract_metadata import read_metadata, COLUMNS
from capture_tools import CaptureError
from make_windows import load_protocol, feature_schema, make_windows, write_features, ROOT
from label_windows import load_aligned_events, label_windows, prevalence

SPLITS = ('pilot', 'train', 'validation', 'test')


def digest(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda: source.read(1048576), b''):
            result.update(block)
    return result.hexdigest()


def schedule_identity(document):
    # Ignore seed, temperatures, JSON formatting and IDs: catch replay/paired
    # variants with the same realized timing pattern as one schedule family.
    pattern = {key: document[key] for key in ('analysis_ms', 'sampling_ms', 'filter_window')}
    pattern['steps'] = [(row['at_ms'] - document['warmup_ms'], row['transition'])
                        for row in document['steps'][1:]]
    return hashlib.sha256(json.dumps(pattern, sort_keys=True).encode()).hexdigest()


def validate_assignments(assignments, protocol):
    owners, identifiers = {}, set()
    counts = dict.fromkeys(SPLITS, 0)
    required = {'assignment_id', 'split', 'seed', 'schedule_sha256', 'schedule_family',
                'realized_sha256', 'schedule_file'}
    for row in assignments:
        if set(row) != required or row['split'] not in SPLITS:
            raise ValueError('Unknown assignment fields or split')
        identifier = row['assignment_id']
        if (not isinstance(identifier, str) or re.fullmatch(r'[a-z]+_\d{2,}', identifier) is None
                or identifier in identifiers):
            raise ValueError('Invalid or duplicate assignment ID')
        identifiers.add(identifier)
        counts[row['split']] += 1
        if type(row['seed']) is not int or not 0 <= row['seed'] <= 4294967295:
            raise ValueError('Invalid schedule seed')
        for key in ('schedule_sha256', 'schedule_family', 'realized_sha256'):
            if not isinstance(row[key], str) or re.fullmatch('[0-9a-f]{64}', row[key]) is None:
                raise ValueError('Invalid schedule identity')
        for key in ('seed', 'schedule_sha256', 'schedule_family', 'realized_sha256'):
            identity = (key, row[key])
            if identity in owners and owners[identity] != row['split']:
                raise ValueError(f'Schedule leakage across splits: {key}')
            owners[identity] = row['split']
    if counts != protocol['split_counts']:
        raise ValueError('Split counts differ from reserved protocol')


def reserve(output, protocol_path, seeds):
    protocol = load_protocol(protocol_path)
    if protocol['status'] != 'provisional_pending_two_pilots':
        raise ValueError('Reserve a provisional protocol, then freeze it using audited pilots')
    counts = protocol['split_counts']
    if (len(seeds) != sum(counts.values()) or len(set(seeds)) != len(seeds)
            or any(type(seed) is not int for seed in seeds)):
        raise ValueError('Supply one distinct uint32 seed for every pilot/train/validation/test assignment')
    assignments, documents = [], []
    for split in SPLITS:
        for index in range(counts[split]):
            document = generate(seeds[len(assignments)], protocol['analysis_s'], protocol['episodes'])
            identifier = f'{split}_{index + 1:02d}'
            data = encode(document)
            family = schedule_identity(document)
            assignments.append({'assignment_id': identifier, 'split': split, 'seed': document['seed'],
                                'schedule_sha256': hashlib.sha256(data).hexdigest(),
                                'realized_sha256': family, 'schedule_family': family,
                                'schedule_file': f'events_private/{identifier}.json'})
            documents.append(data)
    validate_assignments(assignments, protocol)
    if len({row['realized_sha256'] for row in assignments}) != len(assignments):
        raise ValueError('Duplicate realized schedules; reserve fresh seeds')
    output = Path(output).resolve()
    if not output.is_relative_to((ROOT / 'data').resolve()):
        raise ValueError('Store private reservations under repository data/')
    output.mkdir(parents=True, exist_ok=False)
    (output / 'events_private').mkdir()
    (output / 'protocol.json').write_bytes(Path(protocol_path).read_bytes())
    plan = {'schema_version': 1, 'reserved_epoch_s': time.time(),
            'protocol_sha256': digest(output / 'protocol.json'), 'assignments': assignments}
    (output / 'split-manifest.json').write_text(json.dumps(plan, indent=2), encoding='utf-8')
    (output / 'plan-lock.json').write_text(json.dumps({'manifest_sha256': digest(output / 'split-manifest.json')})
                                        + '\n', encoding='utf-8')
    for row, data in zip(assignments, documents):
        (output / row['schedule_file']).write_bytes(data)
    return plan


def load_plan(directory):
    directory = Path(directory).resolve()
    plan = json.loads((directory / 'split-manifest.json').read_text(encoding='utf-8'))
    lock = json.loads((directory / 'plan-lock.json').read_text(encoding='utf-8'))
    if digest(directory / 'split-manifest.json') != lock['manifest_sha256']:
        raise ValueError('Locked split manifest was changed')
    expected = {'schema_version', 'reserved_epoch_s', 'protocol_sha256', 'assignments'}
    if 'pilot_review' in plan:
        expected.add('pilot_review')
    if (set(plan) != expected
            or plan['schema_version'] != 1 or type(plan['reserved_epoch_s']) not in (int, float)
            or not 0 < plan['reserved_epoch_s'] < float('inf')
            or digest(directory / 'protocol.json') != plan['protocol_sha256']):
        raise ValueError('Invalid plan or changed protocol snapshot')
    protocol = load_protocol(directory / 'protocol.json')
    if (protocol['status'] == 'frozen_after_pilots') != ('pilot_review' in plan):
        raise ValueError('Frozen protocol requires a recorded pilot review')
    validate_assignments(plan['assignments'], protocol)
    for row in plan['assignments']:
        expected = f"events_private/{row['assignment_id']}.json"
        if row['schedule_file'] != expected:
            raise ValueError('Schedule path differs from reservation')
        path = directory / expected
        document = load(path)
        if (digest(path) != row['schedule_sha256'] or document['seed'] != row['seed']
                or schedule_identity(document) != row['realized_sha256']):
            raise ValueError('Reserved schedule identity changed')
    return plan, protocol


def freeze(plan, bindings, output, review_note):
    """Keep assignments fixed; freeze after pilots and before nonpilot collection."""
    directory = Path(plan).resolve()
    reservation, protocol = load_plan(directory)
    if protocol['status'] != 'provisional_pending_two_pilots' or not review_note.strip():
        raise ValueError('Freeze a provisional plan with a nonempty pilot review note')
    pilots = [row for row in reservation['assignments'] if row['split'] == 'pilot']
    if set(bindings) != {row['assignment_id'] for row in pilots}:
        raise ValueError('Freeze requires bindings for exactly the reserved pilots')
    evidence = []
    for row in pilots:
        _, _, lineage = prepare_session(row, bindings[row['assignment_id']], protocol)
        if (lineage['capture_started_epoch_s'] <= reservation['reserved_epoch_s']
                or lineage['capture_finished_epoch_s'] > time.time()
                or not lineage['prevalence']['positive'] or not lineage['prevalence']['negative']):
            raise ValueError('Pilots must follow reservation and contain both classes')
        evidence.append(lineage)
    if len({row['session_id'] for row in evidence}) != len(pilots):
        raise ValueError('Pilot device sessions are duplicated')
    output = Path(output).resolve()
    if not output.is_relative_to((ROOT / 'data').resolve()):
        raise ValueError('Store private frozen plans under repository data/')
    output.mkdir(parents=True, exist_ok=False)
    (output / 'events_private').mkdir()
    for assignment in reservation['assignments']:
        path = assignment['schedule_file']
        (output / path).write_bytes((directory / path).read_bytes())
    protocol = dict(protocol, status='frozen_after_pilots', revision=protocol['revision'] + '-frozen')
    (output / 'protocol.json').write_text(json.dumps(protocol, indent=2), encoding='utf-8')
    reservation.update(reserved_epoch_s=time.time(), protocol_sha256=digest(output / 'protocol.json'),
                       pilot_review={'original_reserved_epoch_s': reservation['reserved_epoch_s'],
                                     'source_plan_sha256': digest(directory / 'split-manifest.json'),
                                     'note': review_note, 'sessions': evidence})
    (output / 'split-manifest.json').write_text(json.dumps(reservation, indent=2), encoding='utf-8')
    (output / 'plan-lock.json').write_text(json.dumps({'manifest_sha256': digest(output / 'split-manifest.json')})
                                        + '\n', encoding='utf-8')
    return reservation


def prepare_session(assignment, session, protocol):
    session = Path(session).resolve()
    packet_path = session / 'metadata_only/packets.csv'
    quality_path = session / 'pcaps/quality-report.json'
    quality = json.loads(quality_path.read_text(encoding='utf-8'))
    capture = session / 'pcaps/traffic.pcapng'
    lifecycle = quality['lifecycle']
    if (quality['ok'] is not True or quality['schema'] != list(COLUMNS)
            or quality['metadata_sha256'] != digest(packet_path)
            or quality['capture_sha256'] != digest(capture)
            or any(quality[key] != 0 for key in ('packets_dropped', 'excluded_frames',
                   'truncated_frames', 'missing_segments', 'fragmented_packets', 'reconnect_flows'))
            or quality['tls']['ok'] is not True or quality['flow_count'] != 1
            or lifecycle['state'] != 'closed' or lifecycle['recording_complete'] is not True
            or lifecycle['ready_observed'] is not True or lifecycle['forced_stop'] is not False
            or lifecycle['stop_requested'] is not True or lifecycle['returncode'] != 0):
        raise ValueError('M11 quality, lifecycle, or artifact hash audit failed')
    packets = read_metadata(packet_path)
    if quality['selected_frames'] != len(packets):
        raise ValueError('M11 metadata row count mismatch')
    origin = Decimal(str(quality['capture_epoch_origin_s']))
    opened = Decimal(str(lifecycle['started_epoch_s']))
    closed = Decimal(str(lifecycle['finished_epoch_s']))
    if (not all(value.is_finite() for value in (origin, opened, closed))
            or not 0 < opened <= origin or closed < origin + Decimal(packets[-1]['timestamp_s'])):
        raise ValueError('Capture timestamps do not bracket the metadata stream')
    windows, start = make_windows(packets, protocol)
    report = load_aligned_events(session, quality, start, protocol)
    schedule_path = session / 'events_private/schedule.json'
    document = load(schedule_path)
    manifest = json.loads((session / 'manifest.json').read_text(encoding='utf-8'))
    if (digest(schedule_path) != assignment['schedule_sha256']
            or report['schedule_sha256'] != assignment['schedule_sha256']
            or document['seed'] != assignment['seed']
            or schedule_identity(document) != assignment['realized_sha256']
            or document['analysis_ms'] != protocol['analysis_s'] * 1000
            or document['warmup_ms'] != protocol['warmup_s'] * 1000
            or manifest['event_origin'] != 'simulated' or manifest.get('defense_mode', 'B0') != 'B0'
            or manifest['schedule_sha256'] != assignment['schedule_sha256']):
        raise ValueError('Collected schedule/mode differs from preassigned experiment')
    labels = label_windows(report['aligned_events'], report['session_id'],
                          quality['capture_epoch_origin_s'], start, protocol)
    inside = sum(origin + start <= Decimal(str(row['onset_epoch_s'])) < (
        origin + start + protocol['analysis_s']) for row in report['aligned_events'])
    files = ['manifest.json', 'device.log', 'receipts.jsonl', 'subscriber.log',
             'events_private/schedule.json', 'events_private/host-clock.json',
             'events_private/sync.jsonl', 'events_private/device-private.jsonl',
             'pcaps/traffic.pcapng', 'pcaps/quality-report.json', 'metadata_only/packets.csv']
    lineage = {'assignment_id': assignment['assignment_id'], 'split': assignment['split'],
               'session_id': report['session_id'], 'session_directory': str(session),
               'schedule_sha256': assignment['schedule_sha256'], 'seed': assignment['seed'],
               'schedule_family': assignment['schedule_family'],
               'realized_sha256': assignment['realized_sha256'],
               'capture_started_epoch_s': lifecycle['started_epoch_s'],
               'capture_finished_epoch_s': lifecycle['finished_epoch_s'],
               'analysis_start_capture_s': str(start),
               'analysis_end_capture_s': str(start + protocol['analysis_s']),
               'clock_uncertainty_s': report['clock_mapping']['uncertainty_s'],
               'event_count': report['event_count'], 'prevalence': prevalence(labels),
               'events_in_analysis': inside, 'events_outside_analysis': report['event_count'] - inside,
               'input_sha256': {name: digest(session / name) for name in files}}
    return windows, labels, lineage


def build(plan, bindings, output):
    directory = Path(plan).resolve()
    reservation, protocol = load_plan(directory)
    assignments = reservation['assignments']
    if set(bindings) != {row['assignment_id'] for row in assignments}:
        raise ValueError('Bind every reserved assignment exactly once, including pilots')
    prepared, sessions, paths = [], set(), set()
    for row in assignments:
        path = Path(bindings[row['assignment_id']]).resolve()
        if path in paths:
            raise ValueError('Session directory reused in dataset')
        paths.add(path)
        windows, labels, lineage = prepare_session(row, path, protocol)
        if lineage['session_id'] in sessions:
            raise ValueError('Device session ID reused across assignments')
        sessions.add(lineage['session_id'])
        reserved_at = reservation['reserved_epoch_s']
        if row['split'] == 'pilot' and 'pilot_review' in reservation:
            review = reservation['pilot_review']
            reserved_at = review['original_reserved_epoch_s']
            saved = [item for item in review['sessions'] if item['assignment_id'] == row['assignment_id']]
            if len(saved) != 1 or saved[0] != lineage:
                raise ValueError('Pilot evidence differs from the frozen review')
        if lineage['capture_started_epoch_s'] <= reserved_at:
            raise ValueError('Collection predates split reservation; keep it exploratory')
        prepared.append((row, windows, labels, lineage))
    summaries = {}
    for split in SPLITS:
        labels = [label for row, _, rows, _ in prepared if row['split'] == split for label in rows]
        summaries[split] = prevalence(labels)
        if not summaries[split]['positive'] or not summaries[split]['negative']:
            raise ValueError(f'{split} lacks both classes; reserve fresh sessions under the extension rule')
    output = Path(output).resolve()
    if not output.is_relative_to((ROOT / 'data').resolve()):
        raise ValueError('Store private datasets under repository data/')
    output.mkdir(parents=True, exist_ok=False)
    schema = feature_schema(protocol)
    lineage_rows = []
    for assignment, windows, labels, lineage in prepared:
        destination = output / assignment['split'] / assignment['assignment_id']
        metadata, private = destination / 'metadata_only', destination / 'events_private'
        metadata.mkdir(parents=True)
        private.mkdir()
        write_features(metadata / 'windows.csv', windows)
        (metadata / 'feature-schema.json').write_text(json.dumps(schema, indent=2), encoding='utf-8')
        (private / 'labels.json').write_text(json.dumps(labels, indent=2), encoding='utf-8')
        lineage['features_sha256'] = digest(metadata / 'windows.csv')
        lineage['labels_sha256'] = digest(private / 'labels.json')
        lineage_rows.append(lineage)
    private = output / 'events_private'
    private.mkdir()
    result = {'ok': True, 'accepted_for_training': protocol['status'] == 'frozen_after_pilots',
              'protocol_revision': protocol['revision'], 'protocol_status': protocol['status'],
              'plan_sha256': digest(directory / 'split-manifest.json'),
              'protocol_sha256': reservation['protocol_sha256'],
              'analysis_source_sha256': {name: digest(ROOT / 'pc' / name) for name in (
                  'make_windows.py', 'label_windows.py', 'build_dataset.py',
                  'extract_metadata.py', 'm10_evidence.py', 'generate_schedule.py')},
              'feature_schema_sha256': schema['sha256'], 'splits': summaries,
              'split_disjointness_verified': True, 'pilots_excluded_from_evaluation': True,
              'preprocessing_fitted': False, 'sessions': lineage_rows}
    (private / 'dataset-manifest.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    reservation = commands.add_parser('reserve', help='Lock schedules/splits before collecting fresh runs')
    reservation.add_argument('--protocol', type=Path, default=ROOT / 'experiments/phase2_protocol.json')
    reservation.add_argument('--seeds', type=int, nargs='+', required=True,
                             help='Distinct seeds in pilot, train, validation, test order')
    reservation.add_argument('--output', type=Path, required=True)
    frozen = commands.add_parser('freeze', help='Review audited pilots and lock rules before collecting holdouts')
    frozen.add_argument('--plan', type=Path, required=True)
    frozen.add_argument('--bindings', type=Path, required=True, help='JSON bindings for reserved pilots only')
    frozen.add_argument('--review-note', required=True, help='Record the pilot feasibility/settings review')
    frozen.add_argument('--output', type=Path, required=True)
    dataset = commands.add_parser('build', help='Audit bound sessions and produce features/private labels')
    dataset.add_argument('--plan', type=Path, required=True)
    dataset.add_argument('--bindings', type=Path, required=True,
                         help='JSON object mapping assignment IDs to session directory paths')
    dataset.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'reserve':
            plan = reserve(args.output, args.protocol, args.seeds)
            print(f"Reserved {len(plan['assignments'])} independent schedules in {args.output}")
        else:
            bindings = json.loads(args.bindings.read_text(encoding='utf-8'))
            if not isinstance(bindings, dict) or any(not isinstance(value, str) for value in bindings.values()):
                raise ValueError('Bindings must map assignment IDs to session paths')
            if args.command == 'freeze':
                freeze(args.plan, bindings, args.output, args.review_note)
                print(f'Frozen plan saved in {args.output}; collect nonpilot assignments after this freeze.')
            else:
                result = build(args.plan, bindings, args.output)
                print(json.dumps({key: result[key] for key in ('ok', 'accepted_for_training', 'splits')}, indent=2))
    except (OSError, ValueError, KeyError, TypeError, IndexError, CaptureError) as error:
        parser.exit(1, f'M12 dataset rejected: {error}\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

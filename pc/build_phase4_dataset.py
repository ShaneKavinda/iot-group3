"""Build the frozen four-mode dataset; private labels never enter feature tables."""
import argparse
from collections import Counter
import json
from pathlib import Path

from make_windows import write_features, feature_schema
import m20_common as common


def verify_attempt(protocol, state, row, output):
    if row['status'] != 'accepted' or not row['attempts'] or row['attempts'][-1]['status'] != 'accepted':
        raise ValueError('Assignment lacks an accepted final attempt: ' + row['assignment_id'])
    for index, attempt in enumerate(row['attempts'], 1):
        if attempt['number'] != index or attempt['status'] not in ('accepted', 'rejected', 'interrupted'):
            raise ValueError('Attempt numbering or terminal status is invalid')
        if index < len(row['attempts']) and (attempt['status'] == 'accepted' or not attempt.get('error')):
            raise ValueError('Prior attempt was accepted or lacks an exclusion reason')
        if index > 1 and not attempt.get('retry_reason'):
            raise ValueError('Retry lacks an explicit reason')
        if attempt['status'] in ('rejected', 'interrupted'):
            if common.failure_evidence(attempt) != attempt.get('evidence_sha256'):
                raise ValueError('Excluded attempt evidence changed or lacks a seal')
    attempt = row['attempts'][-1]
    manifest_path = common.private_path(attempt['manifest'])
    if common.sha(manifest_path) != attempt['manifest_sha256']:
        raise ValueError('Accepted manifest hash changed')
    manifest = common.read(manifest_path)
    folder = common.private_path(attempt['run_directory'])
    reviewed = common.review(protocol, row, folder, output)
    directory = common.private_path(attempt['directory'])
    regenerated = common.manifest_for(protocol, row, folder, state,
        directory / 'network-before.json', directory / 'network-after.json', reviewed)
    if manifest != regenerated or attempt.get('session_id') != reviewed['session_id']:
        raise ValueError('Accepted manifest/session differs from fresh artifact review')
    return reviewed, manifest


def build(state_path, output):
    state, protocol, reserved_path = common.load_state(state_path)
    output = common.private_path(output)
    output.mkdir(parents=True, exist_ok=False)
    entries, sessions, folders, version_sets, known_sessions = [], set(), set(), set(), set()
    for row in state['assignments']:
        for attempt in row['attempts']:
            folder = attempt.get('run_directory')
            if folder and (Path(folder) / 'device.log').is_file():
                lines = (common.private_path(folder) / 'device.log').read_text(encoding='utf-8', errors='replace').splitlines()
                ids = {item['session_id'] for item in common.pilots.check_m16.fields(lines, 'M07 publish_attempt ')}
                private_events = Path(folder) / 'events_private/device-private.jsonl'
                if private_events.is_file():
                    ids.update(record['session_id'] for line in private_events.read_text(encoding='utf-8').splitlines()
                               if line.strip() for record in [json.loads(line)] if record.get('session_id'))
                if attempt.get('session_id'):
                    ids.add(attempt['session_id'])
                if ids & known_sessions:
                    raise ValueError('Device session reused across attempts')
                known_sessions.update(ids)
    for row in state['assignments']:
        identifier = row['assignment_id']
        destination = output / row['mode'] / row['split'] / identifier
        reviewed, manifest = verify_attempt(protocol, state, row, destination / 'review')
        sid, folder = reviewed['session_id'], manifest['run_directory']
        if sid in sessions or folder in folders:
            raise ValueError('Session or run directory reused across assignments')
        sessions.add(sid)
        folders.add(folder)
        version_sets.add(tuple(manifest['versions'][key] for key in ('firmware', 'mqtt_client', 'tls_library', 'tshark')))
        metadata, private = destination / 'metadata_only', destination / 'events_private'
        metadata.mkdir(parents=True)
        private.mkdir()
        write_features(metadata / 'windows.csv', reviewed['windows'])
        common.store(metadata / 'feature-schema.json', protocol['feature_schema'])
        common.store(private / 'labels.json', reviewed['labels'])
        entry = dict(assignment_id=identifier, block_id=row['block_id'], mode=row['mode'], split=row['split'],
            session_id=sid, schedule_sha256=row['schedule_sha256'], accepted_manifest_sha256=row['attempts'][-1]['manifest_sha256'],
            features=str((metadata / 'windows.csv').relative_to(output)),
            labels=str((private / 'labels.json').relative_to(output)), prevalence=reviewed['prevalence'],
            feature_schema_sha256=feature_schema(protocol['window_rules'])['sha256'])
        entry['features_sha256'] = common.sha(metadata / 'windows.csv')
        entry['labels_sha256'] = common.sha(private / 'labels.json')
        entries.append(entry)
    if len(version_sets) != 1:
        raise ValueError('Firmware/client/TLS/TShark versions differ across final runs')
    for mode in protocol['modes']:
        if Counter(row['split'] for row in entries if row['mode'] == mode) != Counter(protocol['split_counts_per_mode']):
            raise ValueError('Per-mode independent session counts differ from the frozen target')
        for split in protocol['split_counts_per_mode']:
            labels = [r['prevalence'] for r in entries if r['mode'] == mode and r['split'] == split]
            if not sum(r['positive'] for r in labels) or not sum(r['negative'] for r in labels):
                raise ValueError('A mode/split lacks both classes after frozen ambiguity exclusion')
    result = dict(schema_version=1, protocol_sha256=state['protocol_sha256'],
        reservations_sha256=state['reservations_sha256'], state_sha256=common.sha(state_path),
        accepted_for_evaluation=True, records=entries, attempts=state['assignments'])
    common.store(output / 'dataset-manifest.json', result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = build(args.state, args.output)
        print('Built {} accepted records: {}'.format(len(result['records']), args.output))
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        print('Dataset build failed; partial output retained: ' + str(error))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())

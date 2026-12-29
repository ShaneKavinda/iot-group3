"""Frozen M20 assignments, private provenance and per-run scientific checks."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from build_dataset import schedule_identity
from capture_tools import CaptureConfig
from experiment_control import ROOT, ExperimentSettings
from extract_metadata import extract, read_metadata
from generate_schedule import load
from label_windows import load_aligned_events, label_windows, prevalence
from make_windows import make_windows, feature_schema
import run_m19_pilots as pilots

PROTOCOL = ROOT / 'experiments/phase4_protocol.json'
TEMPLATE = ROOT / 'experiments/phase4_manifest.example.json'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def store(path, value):
    path = Path(path)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    temporary.replace(path)


def private_path(path):
    path = Path(path).resolve()
    if not path.is_relative_to((ROOT / 'data').resolve()):
        raise ValueError('M20 private files must stay under repository data/')
    return path


def failure_evidence(attempt):
    """Seal existing failed-attempt evidence, including partially written runs."""
    roots = [private_path(attempt['directory'])]
    if attempt.get('run_directory'):
        roots.append(private_path(attempt['run_directory']))
    return {str(path.resolve()): sha(path) for root in roots for path in root.rglob('*')
            if path.is_file()}


def frozen():
    """Verify the M19 seal and exact 32-assignment reservation structure."""
    protocol = read(PROTOCOL)
    seal = read(ROOT / 'results/m19_summary.json')
    if protocol['status'] != 'frozen_after_pilots' or sha(PROTOCOL) != seal['protocol_sha256']:
        raise ValueError('Frozen protocol differs from M19 acceptance')
    reservation_path = private_path(ROOT / protocol['reservations_file'])
    if sha(reservation_path) != protocol['reservations_sha256']:
        raise ValueError('Frozen reservation hash mismatch')
    reservation = read(reservation_path)
    modes = ['B0', 'D1', 'D2', 'D3']
    blocks, assignments = reservation['blocks'], reservation['assignments']
    if (protocol['modes'] != modes or len(blocks) != 8 or len(assignments) != 32
            or [b['collection_position'] for b in blocks] != list(range(1, 9))
            or len({b['block_id'] for b in blocks}) != 8
            or len({b['seed'] for b in blocks}) != 8
            or len({b['realized_sha256'] for b in blocks}) != 8
            or Counter(b['split'] for b in blocks) != Counter(train=4, validation=2, test=2)):
        raise ValueError('Invalid independent block counts, order or splits')
    expected = []
    for block in blocks:
        if sorted(block['mode_order']) != sorted(modes):
            raise ValueError('Each block must contain every mode exactly once')
        schedule = private_path(reservation_path.parent / block['schedule_file'])
        if (sha(schedule) != block['schedule_sha256'] or load(schedule)['seed'] != block['seed']
                or schedule_identity(load(schedule)) != block['realized_sha256']):
            raise ValueError('Reserved schedule changed')
        for mode in block['mode_order']:
            expected.append(dict(assignment_id=block['block_id'] + '_' + mode,
                block_id=block['block_id'], split=block['split'], mode=mode,
                schedule_file=block['schedule_file'], schedule_sha256=block['schedule_sha256'], seed=block['seed']))
    if assignments != expected or any(Counter(b['mode_order'][i] for b in blocks) != Counter(dict.fromkeys(modes, 2)) for i in range(4)):
        raise ValueError('Assignments differ from reserved order or balanced mode positions')
    if feature_schema(protocol['window_rules']) != protocol['feature_schema']:
        raise ValueError('Feature schema differs from frozen analysis rules')
    return protocol, reservation, reservation_path


def load_state(path):
    """Reject altered plans, protocol seals or duplicate/moved assignments."""
    state = read(private_path(path))
    protocol, reservation, reservation_path = frozen()
    if (state.get('purpose') != 'm20-final' or state.get('schema_version') != 1
            or state['protocol_sha256'] != sha(PROTOCOL)
            or state['reservations_sha256'] != sha(reservation_path)
            or state['template_sha256'] != sha(TEMPLATE) or len(state['assignments']) != 32):
        raise ValueError('State seals do not match frozen M19 artifacts')
    for row, expected in zip(state['assignments'], reservation['assignments']):
        if {key: row.get(key) for key in expected} != expected:
            raise ValueError('State assignment/order/split differs from frozen reservations')
    return state, protocol, reservation_path


def settings_for(protocol, state, assignment, reservation_path):
    return ExperimentSettings(**protocol['settings'], defense_mode=assignment['mode'],
        schedule_file=reservation_path.parent / assignment['schedule_file'],
        capture_config=CaptureConfig(**state['capture_config']))


def review(protocol, assignment, folder, output):
    """Re-extract original packets and regenerate unchanged private onset labels."""
    folder, output = private_path(folder), private_path(output)
    manifest = read(folder / 'manifest.json')
    if ((folder / 'pilot-assignment.json').exists() or manifest.get('event_origin') != 'simulated'
            or datetime.fromisoformat(manifest['started_utc']) <= datetime.fromisoformat(protocol['frozen_at_utc'])):
        raise ValueError('Pilot or pre-freeze recording cannot enter the final dataset')
    if (manifest['deployed_sha256'] != protocol['source_sha256']
            or manifest['schedule_sha256'] != assignment['schedule_sha256']
            or manifest['defense_mode'] != assignment['mode']
            or sha(folder / 'events_private/schedule.json') != assignment['schedule_sha256']):
        raise ValueError('Run differs from frozen source/schedule/mode assignment')
    if assignment['mode'] in ('B0', 'D1'):
        pilots.audit_run(folder, assignment['mode'], protocol['settings']['padding_target_bytes'])
    else:
        checked = (pilots.check_m16.assess(folder) if assignment['mode'] == 'D2'
                   else pilots.check_m17.assess(folder))
        if not checked['ok']:
            raise ValueError('Defense contract failed: ' + '; '.join(checked['errors']))
    lifecycle = read(folder / 'pcaps/capture-lifecycle.json')
    if lifecycle['started_epoch_s'] <= datetime.fromisoformat(protocol['frozen_at_utc']).timestamp():
        raise ValueError('Capture predates frozen reservations')
    quality = extract(folder / 'pcaps/traffic.pcapng', output,
                      CaptureConfig(**lifecycle['config']), lifecycle)
    old = read(folder / 'pcaps/quality-report.json')
    if not quality['ok'] or any(quality[key] != old[key] for key in ('capture_sha256', 'metadata_sha256')):
        raise ValueError('Fresh capture extraction failed or differs from saved evidence')
    windows, start = make_windows(read_metadata(output / 'metadata_only/packets.csv'), protocol['window_rules'])
    aligned = load_aligned_events(folder, quality, start, protocol['window_rules'])
    labels = label_windows(aligned['aligned_events'], aligned['session_id'],
                          quality['capture_epoch_origin_s'], start, protocol['window_rules'])
    lines = (folder / 'device.log').read_text(encoding='utf-8').splitlines()
    attempts = pilots.check_m16.fields(lines, 'M07 publish_attempt ')
    expected = protocol['publication_contract']
    if {(r['topic'], int(r['qos'])) for r in attempts} != {(expected['topic'], expected['qos'])}:
        raise ValueError('Topic/QoS differs from frozen controls')
    target = protocol['settings']['padding_target_bytes'] if assignment['mode'] in ('D1', 'D3') else None
    if (manifest.get('padding_target_bytes') != target
            or manifest['on_c'] != protocol['settings']['on_c'] or manifest['off_c'] != protocol['settings']['off_c']
            or 'M09 restored_config=true led_commanded=off' not in lines):
        raise ValueError('Padding, thresholds or restoration differs from frozen controls')
    diagnostics = pilots.check_m16.fields(lines, 'M08 diag ')
    if (not diagnostics or any(int(r['reconnect_count']) or r['connected'] != '1' for r in diagnostics)
            or any('event=dropped' in line for line in lines)):
        raise ValueError('Primary run contains a reconnect, disconnection or overflow')
    return dict(session_id=aligned['session_id'], windows=windows, labels=labels,
        prevalence=prevalence(labels), capture=quality,
        min_sampled_heap_bytes=min(int(r['free_heap_bytes']) for r in
            diagnostics + pilots.check_m16.fields(lines, 'elapsed_s=')),
        clock_uncertainty_s=aligned['clock_mapping']['uncertainty_s'])


def network_check(before, after, capture, started, finished):
    for snapshot, boundary, preceding in ((before, started, True), (after, finished, False)):
        at = datetime.fromisoformat(snapshot['observed_utc']).timestamp()
        age = boundary - at if preceding else at - boundary
        if (snapshot['smps'] != 'No SMPS' or not 0 <= age <= 120
                or snapshot['capture_interface'].lower() != capture['interface'].lower()
                or any(not str(snapshot.get(key, '')).strip() for key in ('ap', 'channel', 'location'))):
            raise ValueError('Missing, stale, wrong-interface or non-No-SMPS network observation')
    if any(before[key] != after[key] for key in ('smps', 'ap', 'channel', 'location', 'capture_interface')):
        raise ValueError('Network context changed during recording')


def config_hashes(settings):
    client = read(settings.client_config)
    mqtt = client['mqtt']
    protocol = read(PROTOCOL)
    if (mqtt['topic'] != protocol['publication_contract']['topic']
            or mqtt['qos'] != protocol['publication_contract']['qos']
            or mqtt['verify_server_identity'] is not True):
        raise ValueError('PC client topic/QoS/TLS controls differ from frozen protocol')
    return dict(client=sha(settings.client_config), broker=sha(settings.broker_config),
                ca=sha(ROOT / mqtt['ca_file']))


def manifest_for(protocol, row, folder, state, before_path, after_path, reviewed):
    folder = Path(folder)
    life = read(folder / 'pcaps/capture-lifecycle.json')
    before, after = read(before_path), read(after_path)
    if (life['config'] != state['capture_config']
            or any(str(before[key]) != str(state['network_context'][key]) for key in ('ap', 'channel', 'location'))):
        raise ValueError('Capture or operator-reported network context changed from initialization')
    network_check(before, after, state['capture_config'], life['started_epoch_s'], life['finished_epoch_s'])
    environment = (folder / 'device-environment.txt').read_text(encoding='utf-8')
    if 'TLS_VERIFY_REQUIRED=true hostname_matches=true qos=0' not in environment:
        raise ValueError('Missing device TLS/configuration attestation')
    result = read(TEMPLATE)
    result.update(template_not_record=False, assignment_id=row['assignment_id'], block_id=row['block_id'],
        split=row['split'], mode=row['mode'], session_id=reviewed['session_id'], run_directory=str(folder),
        protocol_sha256=state['protocol_sha256'], reservations_sha256=state['reservations_sha256'],
        schedule_sha256=row['schedule_sha256'], source_sha256=protocol['source_sha256'],
        padding_target_bytes=320 if row['mode'] in ('D1', 'D3') else None,
        tls_peer_verified=True, network=dict(before=before, after=after),
        configuration_checksums=state['configuration_checksums'], accepted=True, faults=[], exclusion_reason=None,
        versions=read(before_path.parent / 'versions.json'))
    result['audit'] = dict(min_sampled_heap_bytes=reviewed['min_sampled_heap_bytes'],
        clock_uncertainty_s=reviewed['clock_uncertainty_s'], prevalence=reviewed['prevalence'])
    result['versions']['tshark'] = reviewed['capture']['tshark_version']
    paths = dict(pcap=folder / 'pcaps/traffic.pcapng', metadata=folder / 'metadata_only/packets.csv',
        private_events=folder / 'events_private/device-private.jsonl', clock=folder / 'events_private/sync.jsonl',
        subscriber=folder / 'subscriber.log', device_log=folder / 'device.log', run_manifest=folder / 'manifest.json',
        host_clock=folder / 'events_private/host-clock.json', schedule=folder / 'events_private/schedule.json',
        quality=folder / 'pcaps/quality-report.json', lifecycle=folder / 'pcaps/capture-lifecycle.json',
        device_environment=folder / 'device-environment.txt', before_network=before_path, after_network=after_path,
        version_record=before_path.parent / 'versions.json', session=folder / 'session.json')
    result['artifacts'] = {name:dict(path=str(path.resolve()), sha256=sha(path)) for name, path in paths.items()}
    return result

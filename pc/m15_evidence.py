"""Audit recorded D1 delivery, sampled heap and observed IPv4 lengths.

Only aggregate measurements are returned; raw run evidence stays under data/.
Packet histograms cover outbound TCP data for the whole capture, including
handshakes and retransmissions. They are not per-publication TLS record sizes.
"""
from collections import Counter
import hashlib
import json
from pathlib import Path

from extract_metadata import read_metadata
from reconcile_m08 import PAIR

REQUIRED_SOURCES = ('main.py', 'sensor_loop.py', 'telemetry.py', 'defense.py', 'mqtt_tls.py')


def histogram(values):
    """Return a JSON histogram with explicit numeric ordering."""
    return {str(value): count for value, count in sorted(Counter(values).items())}


def audit_run(directory, mode, target):
    """Require matching publications/receipts, sampled heap and M11 metadata."""
    directory = Path(directory)
    manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
    text = (directory / 'device.log').read_text(encoding='utf-8')
    if (not isinstance(manifest, dict) or manifest.get('defense_mode') != mode
            or manifest.get('padding_target_bytes') != (target if mode == 'D1' else None)):
        raise ValueError('Run manifest does not match the requested mode/target')
    if ('M09 capture_complete=true' not in text
            or any(marker in text for marker in ('publish_result=failed',
                       'publish_callback=failed', 'Traceback'))):
        raise ValueError('Run is incomplete or contains a publication/runtime failure')
    attempts, heap = {}, []
    contract = set()
    for line in text.splitlines():
        fields = dict(PAIR.findall(line))
        if line.startswith(('elapsed_s=', 'M08 diag ')) and 'free_heap_bytes' in fields:
            heap.append(int(fields['free_heap_bytes']))
        if not line.startswith('M07 publish_attempt '):
            continue
        key = fields['session_id'], int(fields['seq'])
        if key in attempts or fields.get('defense_mode') != mode:
            raise ValueError('Duplicate publication ID or wrong publication mode')
        attempts[key] = fields
        contract.add((fields['topic'], int(fields['qos'])))
    if not heap or min(heap) <= 0:
        raise ValueError('Missing or nonpositive sampled free_heap_bytes')
    if not attempts or len(contract) != 1:
        raise ValueError('Missing publications or inconsistent topic/QoS')
    receipts = [json.loads(line) for line in (directory / 'receipts.jsonl').read_text(
        encoding='utf-8').splitlines() if line.strip()]
    seen, sizes = set(), {'telemetry': [], 'alarm': []}
    for row in receipts:
        if not isinstance(row, dict):
            raise ValueError('Receipt must be a JSON object')
        if 'event' in row:
            continue
        key = row.get('session_id'), row.get('seq')
        if (row.get('valid') is not True or row.get('retained') is not False
                or key not in attempts or key in seen):
            raise ValueError('Invalid, retained, unexpected or duplicate receipt')
        attempt = attempts[key]
        kind, length = row.get('kind'), row.get('payload_bytes')
        if (kind not in sizes or kind != attempt['kind']
                or row.get('topic') != attempt['topic']
                or length != int(attempt['payload_bytes'])
                or (mode == 'D1' and length != target)
                or (kind == 'alarm' and row.get('event_id') != attempt['event_id'])):
            raise ValueError('Receipt does not match publication schema/size/target')
        seen.add(key)
        sizes[kind].append(length)
    if seen != set(attempts) or not all(sizes.values()):
        raise ValueError('Missing receipts or missing telemetry/alarm coverage')
    if not all('alarm_transition=' + state in text for state in ('activated', 'cleared')):
        raise ValueError('Missing recorded alarm activation/clearing cycle')
    metadata = directory / 'metadata_only/packets.csv'
    quality = json.loads((directory / 'pcaps/quality-report.json').read_text(encoding='utf-8'))
    if (not isinstance(quality, dict) or quality.get('ok') is not True
            or not isinstance(quality.get('tls'), dict) or quality['tls'].get('ok') is not True
            or quality.get('metadata_sha256') != hashlib.sha256(metadata.read_bytes()).hexdigest()):
        raise ValueError('M11 capture quality or metadata hash check failed')
    packets = [row for row in read_metadata(metadata)
               if row['direction'] == 'pico_to_broker' and int(row['tcp_payload_bytes']) > 0]
    if not packets:
        raise ValueError('No outbound TCP data packets in the capture')
    topic, qos = next(iter(contract))
    return {
        'defense_mode': mode, 'received_count': len(seen),
        'application_payload_bytes': {kind: histogram(values) for kind, values in sizes.items()},
        'sampled_free_heap_bytes': {'minimum': min(heap), 'maximum': max(heap), 'samples': len(heap)},
        'outbound_data_ip_length_bytes': histogram(int(row['ip_length_bytes']) for row in packets),
        'outbound_retransmissions': sum(int(row['retransmission']) for row in packets),
        'wire_scope': 'Whole capture outbound TCP data, including handshake and retransmissions',
        'publication_contract': {'topic': topic, 'qos': qos},
        'deployed_sha256': manifest.get('deployed_sha256', {}),
        'metadata_sha256': quality['metadata_sha256'],
        'capture_sha256': quality.get('capture_sha256'),
        'capture_quality': {key: quality.get(key) for key in (
            'ok', 'selected_frames', 'packets_dropped', 'missing_segments',
            'unexplained_tcp_gaps', 'retransmitted_packets', 'tcp_gap_policy',
            'tcp_gap_review', 'analyzer_sha256')},
    }


def compare_runs(b0_directory, d1_directory, target):
    """Return aggregate evidence from a pair of separately recorded runs."""
    baseline = audit_run(b0_directory, 'B0', target)
    padded = audit_run(d1_directory, 'D1', target)
    if baseline['publication_contract'] != padded['publication_contract']:
        raise ValueError('B0/D1 topic and QoS must match')
    sources = baseline['deployed_sha256']
    if (not isinstance(sources, dict) or not set(REQUIRED_SOURCES) <= set(sources)
            or any(not isinstance(value, str) or len(value) != 64
                   or any(char not in '0123456789abcdef' for char in value)
                   for value in sources.values())
            or sources != padded['deployed_sha256']):
        raise ValueError('B0/D1 deployed application source hashes must match')
    return {'ok': True, 'b0': baseline, 'd1': padded,
            'heap_scope': 'Sampled free heap; transient allocation peaks are not measured',
            'interpretation': 'Measured IP packet histograms are distinct from MQTT payload sizes; '
                              'they do not establish equal TLS records or per-message wire sizes.'}

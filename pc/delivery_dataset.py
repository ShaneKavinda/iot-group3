"""Curate traffic windows with host alarm-delivery labels, separately from M12 onsets."""
import argparse
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path

from build_dataset import digest
from check_m09 import assess as assess_physical
from m10_evidence import assess as assess_scheduled
from extract_metadata import read_metadata, COLUMNS
from make_windows import ROOT, load_protocol, make_windows, write_features, feature_schema
from label_windows import prevalence

TARGET = 'host_alarm_delivery'


def verified_packets(session):
    quality = json.loads((session / 'pcaps/quality-report.json').read_text())
    lifecycle = quality['lifecycle']
    if (quality['ok'] is not True or quality['schema'] != list(COLUMNS)
            or quality['metadata_sha256'] != digest(session / 'metadata_only/packets.csv')
            or quality['capture_sha256'] != digest(session / 'pcaps/traffic.pcapng')
            or any(quality[key] != 0 for key in ('packets_dropped', 'excluded_frames',
                   'truncated_frames', 'missing_segments', 'fragmented_packets', 'reconnect_flows'))
            or quality['flow_count'] != 1 or quality['tls']['ok'] is not True
            or lifecycle['state'] != 'closed' or lifecycle['recording_complete'] is not True
            or lifecycle['ready_observed'] is not True or lifecycle['forced_stop'] is not False
            or lifecycle['returncode'] != 0 or lifecycle['stop_requested'] is not True):
        raise ValueError('M11 quality, lifecycle or artifact hash failed')
    packets = read_metadata(session / 'metadata_only/packets.csv')
    origin = Decimal(quality['capture_epoch_origin_s'])
    if (not packets or len(packets) != quality['selected_frames'] or not origin.is_finite()
            or Decimal(str(lifecycle['started_epoch_s'])) > origin
            or Decimal(str(lifecycle['finished_epoch_s'])) < origin + Decimal(packets[-1]['timestamp_s'])):
        raise ValueError('Capture count/timestamp coverage mismatch')
    return packets, quality


def delivery_labels(receipts, session_id, epoch_origin, protocol):
    width = Decimal(str(protocol['window_s']))
    start = Decimal(str(protocol['warmup_s']))
    end = start + protocol['analysis_s']
    labels = [dict(window_id=i, label=0, ambiguous=False)
              for i in range(protocol['analysis_s'] // protocol['window_s'])]
    seen, seen_ids, deliveries, outside = set(), set(), [], 0
    for row in receipts:
        if 'event' in row:
            continue
        if row.get('valid') is not True or row.get('session_id') != session_id or row.get('retained'):
            raise ValueError('Invalid, retained or mixed-session receipt')
        if row['seq'] in seen:
            raise ValueError('Duplicate receipt sequence')
        seen.add(row['seq'])
        if row.get('kind') != 'alarm':
            continue
        identifier = row.get('event_id')
        if not identifier or identifier in seen_ids:
            raise ValueError('Missing or duplicate alarm event ID')
        seen_ids.add(identifier)
        timestamp = datetime.fromisoformat(row['received_at_utc'])
        if timestamp.utcoffset() is None:
            raise ValueError('Receipt must contain a UTC offset')
        relative = Decimal(str(timestamp.timestamp())) - Decimal(str(epoch_origin))
        deliveries.append(dict(event_id=identifier, delivery_capture_s=str(relative)))
        if start <= relative < end:
            labels[int((relative - start) // width)]['label'] = 1
        else:
            outside += 1
    return labels, deliveries, outside


def curate(bindings, output):
    protocol = load_protocol(ROOT / 'experiments/phase2_protocol.json')
    output = Path(output).resolve()
    if not output.is_relative_to((ROOT / 'data').resolve()) or output.exists():
        raise ValueError('Choose a new private output under data/')
    prepared, sessions, paths = [], set(), set()
    for identifier, item in sorted(bindings.items()):
        if (not identifier.replace('_', '').isalnum() or set(item) != {'session', 'split'}
                or item['split'] not in ('train', 'validation', 'physical')):
            raise ValueError('Invalid assignment ID, binding or split')
        session = Path(item['session']).resolve()
        manifest = json.loads((session / 'manifest.json').read_text())
        origin = manifest.get('event_origin', 'real-demo')
        physical = item['split'] == 'physical'
        if origin != ('real-demo' if physical else 'simulated'):
            raise ValueError('Use physical alarms for physical split and scheduled train/validation')
        audit = (assess_physical if physical else assess_scheduled)(session)
        if not audit['ok']:
            raise ValueError('Application evidence failed: ' + '; '.join(audit['errors']))
        session_id = audit['session_id']
        if session_id in sessions or session in paths:
            raise ValueError('Session reused across assignments/splits')
        sessions.add(session_id)
        paths.add(session)
        packets, quality = verified_packets(session)
        windows, _ = make_windows(packets, protocol)
        receipts = [json.loads(line) for line in (session / 'receipts.jsonl').read_text().splitlines()]
        labels, deliveries, outside = delivery_labels(
            receipts, session_id, quality['capture_epoch_origin_s'], protocol)
        files = ['manifest.json', 'device.log', 'receipts.jsonl', 'subscriber.log',
                 'pcaps/quality-report.json', 'pcaps/traffic.pcapng', 'metadata_only/packets.csv']
        lineage = dict(assignment_id=identifier, split=item['split'], session_id=session_id,
                       event_origin=origin, session_directory=str(session),
                       prevalence=prevalence(labels), deliveries_outside_analysis=outside,
                       source_sha256={name: digest(session / name) for name in files})
        prepared.append((lineage, windows, labels, deliveries))
    if not prepared:
        raise ValueError('No source sessions')
    output.mkdir(parents=True, exist_ok=False)
    schema, lineage_rows = feature_schema(protocol), []
    for lineage, windows, labels, deliveries in prepared:
        destination = output / lineage['split'] / lineage['assignment_id']
        metadata, private = destination / 'metadata_only', destination / 'events_private'
        metadata.mkdir(parents=True)
        private.mkdir()
        write_features(metadata / 'windows.csv', windows)
        (metadata / 'feature-schema.json').write_text(json.dumps(schema, indent=2))
        (private / 'labels.json').write_text(json.dumps(labels, indent=2))
        (private / 'deliveries.json').write_text(json.dumps(deliveries, indent=2))
        lineage.update(features_sha256=digest(metadata / 'windows.csv'),
                       labels_sha256=digest(private / 'labels.json'))
        lineage_rows.append(lineage)
    result = dict(schema_version=1, label_target=TARGET, label_clock='host_received_at_utc',
                  window_s=protocol['window_s'], warmup_s=protocol['warmup_s'],
                  analysis_s=protocol['analysis_s'], feature_schema_sha256=schema['sha256'],
                  physical_status='exploratory_transfer_not_reserved_final_test',
                  sessions=lineage_rows)
    (output / 'events_private').mkdir()
    (output / 'events_private/dataset-manifest.json').write_text(json.dumps(result, indent=2))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bindings', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = curate(json.loads(args.bindings.read_text()), args.output)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, str(error) + '\n')
    print(json.dumps({row['assignment_id']: row['prevalence'] for row in result['sessions']}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

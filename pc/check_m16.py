"""Check one recorded M16 (D2) run: one message per slot and every alarm accounted for.

--run audits a scheduled (M10) run folder: device slot log, delivery, arrival times
and packets per slot. It fails without an accepted packet capture. --device-log
checks only the device's slot log, for burst or reconnect tests that the M10 audit
cannot accept.
"""
import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import statistics

from check_m09 import fields
from extract_metadata import read_metadata
import m10_evidence

SLOT_S = 5.0  # PUBLISH_MS=5000 is asserted on the board by run_m09.py.
TOLERANCE_S = 0.5  # Same bound as the accepted M10 clock uncertainty.


def log_report(lines, errors):
    """Explain every slot and alarm from the device log alone."""
    slots, missed, alarms, attempts = [], [], {}, 0
    outcomes, contents = Counter(), Counter()
    for line in lines:
        row = next(iter(fields([line], 'M')), {})
        if line.startswith('M07 publish_attempt '):
            attempts += 1
        elif line.startswith('M16 event=queued '):
            alarms[row['event_id']] = {'fate': 'queued', 'waited_slots': None, 'failed_attempts': 0}
        elif line.startswith('M16 event=dropped '):
            alarms[row['event_id']]['fate'] = 'dropped'
        elif line.startswith('M16 slots_missed '):
            first = int(row['first_slot'])
            missed += range(first, first + int(row['count']))
        elif line.startswith('M16 slot='):
            slots.append(int(row['slot']))
            outcomes[row['outcome']] += 1
            if row['outcome'] == 'sent':
                contents[row['content']] += 1
            if attempts != (row['outcome'] in ('sent', 'failed')):
                errors.append('Slot {} has {} publish attempts'.format(row['slot'], attempts))
            attempts = 0
            if row['content'] == 'alarm':
                alarm = alarms[row['event_id']]
                if row['outcome'] == 'sent':
                    alarm.update(fate='sent', waited_slots=int(row['waited_slots']))
                else:
                    alarm['failed_attempts'] += 1
    if attempts:
        errors.append('Publish attempts after the last slot')
    if not slots or sorted(slots + missed) != list(range(1, len(slots) + len(missed) + 1)):
        errors.append('Slot numbers are missing or repeated')
    fates = Counter(alarm['fate'] for alarm in alarms.values())
    return {'slots': len(slots), 'missed_slots': missed, 'outcomes': dict(outcomes),
            'sent_content': dict(contents), 'alarm_fates': dict(fates),
            'delayed_alarms': {event: alarm for event, alarm in alarms.items()
                               if alarm['fate'] != 'sent' or alarm['waited_slots'] > 1},
            'max_waited_slots': max((alarm['waited_slots'] for alarm in alarms.values()
                                     if alarm['fate'] == 'sent'), default=None)}


def device_time(folder, mapping):
    """Return a function converting PC epoch seconds to device elapsed seconds."""
    reference = json.loads((folder / 'events_private/host-clock.json').read_text(encoding='utf-8'))
    intercept = (reference['epoch_s'] - reference['monotonic_s'] + mapping['intercept_monotonic_s'])
    return lambda epoch_s: (epoch_s - intercept) / mapping['slope']


def slot_report(times, end_s, slot_s, tolerance_s, errors):
    """Require exactly one receipt per slot, on the device clock, in seconds."""
    if not times:
        raise ValueError('No received messages to check against the slot schedule')
    indexes = [round((value - times[0]) / slot_s) for value in times]
    # The median start time is not moved by a single late message.
    phase = statistics.median(value - index * slot_s for value, index in zip(times, indexes))
    indexes = [round((value - phase) / slot_s) for value in times]
    offsets = [value - phase - index * slot_s for value, index in zip(times, indexes)]
    counts = Counter(indexes)
    extra = sorted(index for index, count in counts.items() if count > 1)
    empty = [index for index in range(min(indexes), max(indexes) + 1) if index not in counts]
    late = [position for position, value in enumerate(offsets) if abs(value) > tolerance_s]
    if extra:
        errors.append('More than one message in slots {}'.format(extra))
    if empty:
        errors.append('No message in slots {}'.format(empty))
    if late:
        errors.append('Messages {} arrived over {} s from their slot'.format(late, tolerance_s))
    first, last = (phase + index * slot_s for index in (min(indexes), max(indexes)))
    if first > slot_s + tolerance_s or end_s - last > slot_s + tolerance_s:
        errors.append('Slots do not cover the whole run')
    return {'slot_s': slot_s, 'tolerance_s': tolerance_s, 'phase_s': phase,
            'messages': len(times), 'slots_with_extra_messages': extra, 'empty_slots': empty,
            'max_offset_s': max(map(abs, offsets)), 'indexes': indexes}


def delivery_report(events, receipts, slot_s, tolerance_s, errors):
    """Measure alarm onset to PC receipt, in seconds; the next slot must carry it."""
    received = {row['event_id']: row['epoch_s'] for row in receipts if row['kind'] == 'alarm'}
    missing = [row['event_id'] for row in events if row['event_id'] not in received]
    delays = [received[row['event_id']] - row['onset_epoch_s'] for row in events
              if row['event_id'] in received]
    if not events:
        errors.append('No alarm transitions to check')
    if missing:
        errors.append('Alarms never received: {}'.format(missing))
    if any(delay < -tolerance_s for delay in delays):
        errors.append('An alarm was received before its onset')
    # M10 transitions are at least 6 s apart, so a 5 s slot never holds a queue.
    if any(delay > slot_s + tolerance_s for delay in delays):
        errors.append('An alarm missed the next slot')
    return {'alarms': len(events), 'received': len(delays), 'missing': missing,
            'median_delay_s': statistics.median(delays) if delays else None,
            'max_delay_s': max(delays, default=None)}


def wire_report(folder, receipts, to_device, slots, slot_s, tolerance_s):
    """Describe Pico packets per slot from the M11 table, or None without an accepted capture."""
    table, quality = folder / 'metadata_only/packets.csv', folder / 'pcaps/quality-report.json'
    if not table.is_file() or not quality.is_file():
        return None
    quality = json.loads(quality.read_text(encoding='utf-8'))
    if quality.get('ok') is not True:
        return None
    origin = float(quality['capture_epoch_origin_s'])
    kinds = {index: row['kind'] for index, row in zip(slots['indexes'], receipts)}
    totals, off_slot = {}, 0
    for row in read_metadata(table):
        size = int(row['tcp_payload_bytes'])
        if row['direction'] != 'pico_to_broker' or not size:
            continue
        position = (to_device(origin + float(row['timestamp_s'])) - slots['phase_s']) / slot_s
        index = round(position)
        if index not in kinds or (position - max(kinds)) * slot_s > tolerance_s:
            continue  # Connection setup before the first slot, or closure after the last.
        if abs(position - index) * slot_s > tolerance_s:
            off_slot += 1
            continue
        packets, total = totals.get(index, (0, 0))
        totals[index] = packets + 1, total + size
    by_kind = {}
    for index, (packets, total) in totals.items():
        by_kind.setdefault(kinds[index], Counter())['{} bytes in {} packets'.format(total, packets)] += 1
    return {'byte_layer': 'TCP payload', 'off_slot_data_packets': off_slot,
            'slots_without_packets': sorted(set(kinds) - set(totals)),
            'slot_traffic': {kind: dict(sorted(count.items())) for kind, count in by_kind.items()}}


def assess(folder, slot_s=SLOT_S, tolerance_s=TOLERANCE_S, expected_mode='D2'):
    """Audit a scheduled fixed-rate run; preserve D2 as the default contract."""
    folder = Path(folder)
    manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
    if expected_mode not in ('D2', 'D3'):
        raise ValueError('Expected mode must use fixed-rate slots')
    if manifest.get('defense_mode') != expected_mode:
        raise ValueError('This run was not recorded in {} fixed-rate mode'.format(expected_mode))
    audit = m10_evidence.assess(folder)
    errors = ['M10 audit: ' + message for message in audit['errors']]
    lines = (folder / 'device.log').read_text(encoding='utf-8', errors='replace').splitlines()
    device = log_report(lines, errors)
    if (device['missed_slots'] or set(device['outcomes']) != {'sent'} or device['delayed_alarms']
            or 'last_valid_telemetry' in device['sent_content']):
        errors.append('The device missed a slot, resent an old reading, or delayed an alarm')
    receipts = [dict(row, epoch_s=datetime.fromisoformat(row['received_at_utc']).timestamp())
                for row in m10_evidence.rows(folder / 'receipts.jsonl') if row.get('valid')]
    to_device = device_time(folder, audit['clock_mapping'])
    samples = [row for row in m10_evidence.rows(folder / 'events_private/device-private.jsonl')
               if row['record_type'] == 'M10_SAMPLE']
    slots = slot_report([to_device(row['epoch_s']) for row in receipts],
                        samples[-1]['elapsed_ms'] / 1000, slot_s, tolerance_s, errors)
    delivery = delivery_report(audit['aligned_events'], receipts, slot_s, tolerance_s, errors)
    heap = [int(row['free_heap_bytes']) for row in fields(lines, 'elapsed_s=') + fields(lines, 'M08 diag ')]
    if not heap or min(heap) <= 0:
        errors.append('Missing or exhausted free heap')
    wire = wire_report(folder, receipts, to_device, slots, slot_s, tolerance_s)
    if wire is None:
        errors.append('Packet capture missing or not accepted; see pcaps/quality-report.json')
    elif wire['off_slot_data_packets'] or wire['slots_without_packets']:
        errors.append('Captured Pico data packets do not follow the slots')
    del slots['indexes']
    return {'milestone': 'M16', 'defense_mode': expected_mode, 'ok': not errors, 'errors': errors,
            'session_id': audit['session_id'],
            'clock_uncertainty_s': audit['clock_mapping']['uncertainty_s'],
            'device': device, 'slots': slots, 'delivery': delivery, 'wire': wire,
            'min_sampled_free_heap_bytes': min(heap, default=0)}


def main(argv=None):
    """Print the report; for --run also save m16-summary.json. Return 0 only if ok."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--run', type=Path, help='Scheduled D2 run folder under data/experiments/')
    source.add_argument('--device-log', type=Path, help='device.log of a burst or reconnect test')
    args = parser.parse_args(argv)
    if args.run is not None and not args.run.is_dir():
        parser.error('Choose an existing run folder')
    try:
        if args.run is not None:
            report = assess(args.run)
        else:
            errors = []
            text = args.device_log.read_text(encoding='utf-8', errors='replace')
            device = log_report(text.splitlines(), errors)
            report = {'milestone': 'M16', 'scope': 'device log only', 'ok': not errors,
                      'errors': errors, 'device': device}
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        report = {'milestone': 'M16', 'ok': False, 'errors': [str(error) or repr(error)]}
    text = json.dumps(report, indent=2, allow_nan=False)
    if args.run is not None:
        (args.run / 'm16-summary.json').write_text(text, encoding='utf-8')
    print(text)
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())

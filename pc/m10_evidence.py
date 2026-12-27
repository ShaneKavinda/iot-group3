"""Private M10 clock mapping and actual-event reconciliation, not features."""
import json
import math
import argparse
from pathlib import Path
from datetime import datetime, timezone

from generate_schedule import load, ROOT
from reconcile_m08 import parse_device_log, parse_receipts, reconcile


def rows(path):
    return [json.loads(line) for line in Path(path).read_text(encoding='utf-8').splitlines() if line.strip()]


def clock_mapping(markers):
    if len(markers) < 3:
        raise ValueError('At least three paired synchronization markers are required')
    points = []
    for row in markers:
        device = row['device_elapsed_s']
        sent, received = row['sent_monotonic_s'], row['received_monotonic_s']
        if not all(type(v) in (float, int) and math.isfinite(v) for v in (device, sent, received)):
            raise ValueError('Nonfinite synchronization timestamp')
        if received < sent:
            raise ValueError('Negative USB round-trip time')
        points.append((device, (sent + received) / 2, (received - sent) / 2))
    if any(b[0] <= a[0] or b[1] <= a[1] for a, b in zip(points, points[1:])):
        raise ValueError('Nonmonotonic synchronization markers')
    slope = (points[-1][1] - points[0][1]) / (points[-1][0] - points[0][0])
    if abs(slope - 1) > 0.005:
        raise ValueError('Clock drift exceeds the 5000 ppm plausibility bound')
    intercept = points[0][1] - slope * points[0][0]
    residual = max(abs(host - (intercept + slope * device)) for device, host, _ in points)
    return {'slope': slope, 'intercept_monotonic_s': intercept,
            'drift_ppm': (slope - 1) * 1000000, 'max_residual_s': residual,
            'max_round_trip_s': 2 * max(p[2] for p in points),
            'uncertainty_s': residual + max(p[2] for p in points),
            'first_device_s': points[0][0], 'last_device_s': points[-1][0],
            'marker_count': len(points)}


def verify_ticks(records, period):
    if type(period) is not int or period <= 0 or period & (period - 1):
        raise ValueError('Invalid device tick period')
    timed = [row for row in records if 'ticks_ms' in row and 'elapsed_ms' in row]
    if not timed:
        raise ValueError('No device tick evidence')
    first = timed[0]
    previous, unwrapped, wraps = first['ticks_ms'], 0, 0
    for row in timed:
        tick = row['ticks_ms']
        if type(tick) is not int or not 0 <= tick < period:
            raise ValueError('Device tick outside its wrap period')
        delta = (tick - previous + period // 2) % period - period // 2
        if delta < -10:
            raise ValueError('Device ticks restarted or an interval is ambiguous')
        if tick < previous and delta > 0:
            wraps += 1
        unwrapped += delta
        if abs(unwrapped - (row['elapsed_ms'] - first['elapsed_ms'])) > 10:
            raise ValueError('Unwrapped ticks disagree with recorded elapsed time')
        previous = tick
    return wraps


def assess(output):
    output = Path(output)
    private = output / 'events_private'
    schedule = load(private / 'schedule.json')
    if schedule.get('profile') in ('m16-stress-v1', 'm16-stress-v2'):
        raise ValueError('M16 stress recordings require pc/check_m16_stress.py, not the M10 audit')
    records = rows(private / 'device-private.jsonl')
    markers = rows(private / 'sync.jsonl')
    reference = json.loads((private / 'host-clock.json').read_text())
    ready = [row for row in records if row['record_type'] == 'M10_READY']
    if len(ready) != 1:
        raise ValueError('Require exactly one device workload startup')
    session = ready[0]['session_id']
    if any(row.get('session_id') != session or row.get('origin') != 'simulated' for row in records):
        raise ValueError('Mixed private sessions or event origins')
    if any(row.get('session_id') != session for row in markers):
        raise ValueError('Clock markers belong to a different device session')
    import hashlib
    digest = hashlib.sha256((private / 'schedule.json').read_bytes()).hexdigest()
    if ready[0]['schedule_sha256'] != digest or reference['schedule_sha256'] != digest:
        raise ValueError('Recorded schedule hash differs from replayed schedule')
    mapping = clock_mapping(markers)
    mapping['uncertainty_s'] += (reference['anchor_uncertainty_s']
                                 + abs(reference['wall_clock_step_s']))
    wraps = verify_ticks(records, ready[0]['tick_period_ms'])
    errors = []
    if mapping['uncertainty_s'] > 0.5:
        errors.append('Clock uncertainty exceeds 0.5 s; labels must not be generated')
    if (mapping['first_device_s'] * 1000 > schedule['warmup_ms']
            or mapping['last_device_s'] * 1000 < schedule['warmup_ms'] + schedule['analysis_ms']):
        errors.append('Clock markers do not bracket the analysis interval')
    samples = [row for row in records if row['record_type'] == 'M10_SAMPLE']
    if (not samples or samples[0]['elapsed_ms'] > 1000
            or samples[-1]['elapsed_ms'] < schedule['total_ms']
            or any(not row['valid'] or row['real_temp_c'] is None
                   or row['real_pressure_pa'] is None for row in samples)
            or any(not 0 < b['elapsed_ms'] - a['elapsed_ms'] <= 2500
                   for a, b in zip(samples, samples[1:]))):
        errors.append('Incomplete real-sensor sample stream or invalid readings')
    events = [row for row in records if row['record_type'] == 'M10_EVENT']
    expected = schedule['steps'][1:]
    if (len(events) != len(expected) or any(
            row['step_id'] != step['step_id'] or row['transition'] != step['transition']
            or row['planned_elapsed_ms'] != step['at_ms'] or row['elapsed_ms'] < step['at_ms']
            or row['schedule_sha256'] != digest or row['seed'] != schedule['seed']
            for row, step in zip(events, expected))):
        errors.append('Planned and actual threshold transitions do not reconcile')
    if any(not schedule['warmup_ms'] <= row['elapsed_ms'] < (
            schedule['warmup_ms'] + schedule['analysis_ms']) for row in events):
        errors.append('Actual transition outside the analysis interval')
    device = (output / 'device.log').read_text(encoding='utf-8', errors='replace')
    sessions, _ = parse_device_log(device.splitlines())
    received, invalid, _ = parse_receipts((output / 'receipts.jsonl').read_text().splitlines())
    reconciliation = reconcile(sessions, received)
    if (set(sessions) != {session} or invalid or not reconciliation or any(
            row[key] for row in reconciliation.values() for key in (
                'failed_on_device', 'lost_after_send', 'unexpected', 'duplicates'))):
        errors.append('Message reconciliation failed')
    alarm_receipts = [row for row in rows(output / 'receipts.jsonl')
                      if row.get('valid') and row.get('kind') == 'alarm']
    if ([row['event_id'] for row in events] != [row['event_id'] for row in alarm_receipts]
            or len({row['event_id'] for row in events}) != len(events)):
        errors.append('Actual event IDs do not match delivered alarms')
    if not all(marker in device for marker in ('Sensor: BMP280 chip_id=0x58',
            'M09 capture_complete=true', 'M09 restored_config=true')):
        errors.append('Real sensor initialization, completion or restoration missing')
    if 'M07 subscriber_tls=verified' not in (output / 'subscriber.log').read_text():
        errors.append('Verified TLS subscriber evidence missing')
    epoch_intercept = (reference['epoch_s'] - reference['monotonic_s']
                       + mapping['intercept_monotonic_s'])
    aligned = [dict(row, onset_epoch_s=epoch_intercept + mapping['slope'] * row['elapsed_ms'] / 1000,
                    uncertainty_s=mapping['uncertainty_s']) for row in events]
    for row in aligned:
        row['onset_utc'] = datetime.fromtimestamp(row['onset_epoch_s'], timezone.utc).isoformat()
    return {'ok': not errors, 'errors': errors, 'session_id': session, 'origin': 'simulated',
            'schedule_sha256': digest, 'sample_count': len(samples), 'event_count': len(events),
            'clock_mapping': mapping, 'tick_wraps_observed': wraps,
            'aligned_events': aligned, 'reconciliation': reconciliation}


def write_report(output):
    output = Path(output)
    try:
        report = assess(output)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        report = {'ok': False, 'errors': [str(error)]}
    private = output / 'events_private'
    private.mkdir(exist_ok=True)
    (private / 'm10-summary.json').write_text(json.dumps(report, indent=2, allow_nan=False), encoding='utf-8')
    # Never leave usable-looking labels from a failed audit or previous analysis.
    events = report.get('aligned_events', []) if report['ok'] else []
    (private / 'events.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in events), encoding='utf-8')
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    output = args.output.resolve()
    if not output.is_relative_to((ROOT / 'data').resolve()) or not output.is_dir():
        parser.error('Choose an existing session directory under data/')
    report = write_report(output)
    print(json.dumps({key: value for key, value in report.items() if key != 'aligned_events'}, indent=2))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())

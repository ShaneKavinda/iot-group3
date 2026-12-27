"""Audit a physical M09 run; raw evidence stays private under data/.

This checks recorded evidence, not physical LED visibility. An independent
observer must supply led-observation.json for the same device session.
"""
import argparse
from datetime import datetime
import json
from pathlib import Path

from reconcile_m08 import PAIR, parse_device_log, parse_receipts, reconcile


def fields(lines, prefix):
    return [dict(PAIR.findall(line)) for line in lines if line.startswith(prefix)]


def assess(output):
    """Require ten minutes of continuous delivery and a real alarm cycle."""
    lines = (output / 'device.log').read_text(encoding='utf-8', errors='replace').splitlines()
    text = '\n'.join(lines)
    receipts = [json.loads(line) for line in (output / 'receipts.jsonl').read_text().splitlines()
                if line.strip()]
    sessions, events = parse_device_log(lines)
    received, invalid, _ = parse_receipts(json.dumps(row) for row in receipts)
    report = reconcile(sessions, received)
    samples = fields(lines, 'elapsed_s=')
    diagnostics = fields(lines, 'M08 diag ')
    errors = []
    if any(line.startswith('M10_READY ') for line in lines):
        errors.append('Scheduled simulated input is not a real-demo M09 run')
    session = next(iter(sessions), None)
    if len(sessions) != 1 or set(received) != set(sessions):
        errors.append('Require exactly one device and receiver session')
    if not report or any(row[key] for row in report.values() for key in (
            'failed_on_device', 'lost_after_send', 'unexpected', 'duplicates')):
        errors.append('Publication failure, loss, unexpected receipt, or duplicate')
    for data in sessions.values():
        if data['failed']:
            errors.append('Device reported a failed publication')
        if sorted(data['attempted']) != list(range(len(data['attempted']))):
            errors.append('Device publication sequence is incomplete')
    if invalid:
        errors.append('Malformed subscriber receipt')
    elapsed = [float(row['elapsed_s']) for row in samples]
    duration = elapsed[-1] - elapsed[0] if elapsed else 0
    if duration < 600 or len(samples) < 601:
        errors.append('Less than 600 seconds of real sensor samples')
    sample_gaps = [b - a for a, b in zip(elapsed, elapsed[1:])]
    if any(gap <= 0 or gap > 2.5 for gap in sample_gaps):
        errors.append('Nonmonotonic samples or unexplained sampling gap over 2.5 s')
    if any(row.get('valid') != 'true' or row.get('invalid_count') != '0'
           or row.get('sensor_errors') != '0' or row.get('error') != 'none'
           or row.get('led_state') != str(int(row.get('alarm') == 'true')) for row in samples):
        errors.append('Sensor error, invalid reading, or inconsistent LED state')
    telemetry = [row for row in receipts if row.get('valid') and row.get('kind') == 'telemetry']
    timestamps = [datetime.fromisoformat(row['received_at_utc']) for row in telemetry]
    receive_span = (timestamps[-1] - timestamps[0]).total_seconds() if timestamps else 0
    receive_gaps = [(b - a).total_seconds() for a, b in zip(timestamps, timestamps[1:])]
    # A 600 s run publishes at t=5,...,600: 120 messages spanning 595 s.
    # Duration is established by the continuous sensor clock above, rather
    # than requiring an extra publication interval. Allow 2.5 s of endpoint
    # scheduling/receipt variation; retain independent gap and ID checks.
    if len(telemetry) < 120 or receive_span < 592.5:
        errors.append('Insufficient periodic telemetry for a 600-second run')
    if any(gap <= 0 or gap > 7.5 for gap in receive_gaps):
        errors.append('Nonmonotonic receipts or telemetry gap over 7.5 s')
    subscriber_events = [row for row in receipts if 'event' in row]
    if ([row['event'] for row in subscriber_events] != ['subscriber_connect']
            or subscriber_events[0].get('result') != 'Success'):
        errors.append('Subscriber disconnect/reconnect or unsuccessful connection')
    # USB can re-enumerate after the controlled hardware reset before its first
    # boot line is read. A single publisher startup, session, and monotonic sample
    # stream must still span the whole run; a second startup is never accepted.
    if (len(fields(lines, 'M08 boot ')) > 1
            or len(fields(lines, 'M08 publisher=ready ')) != 1 or any(
            marker in text for marker in ('Traceback', 'MemoryError',
                                         'publish_callback=failed', 'publisher=unavailable'))):
        errors.append('Device reset or runtime failure')
    if any('connection=lost' in event or 'reconnect=' in event for event in events
           if not event.startswith('M08 publisher=')):
        errors.append('Connection interruption or reconnect during stability run')
    if len(diagnostics) < 120 or len(diagnostics) != len(telemetry) or any(row.get('connected') != '1'
            or row.get('queued_events') != '0' or row.get('reconnect_count') != '0'
            or row.get('session_id') != session for row in diagnostics):
        errors.append('Missing or unhealthy device diagnostics')
    demo_finished = 'ALARM_DEMO restored=true' in text and 'ALARM_DEMO defaults_reloaded=true' in text
    boot_finished = 'M09 capture_complete=true' in text and 'M09 restored_config=true' in text
    if not (demo_finished or boot_finished):
        errors.append('Bounded run did not finish and restore saved settings')
    subscriber = (output / 'subscriber.log').read_text(encoding='utf-8')
    if 'M07 subscriber_tls=verified' not in subscriber or 'M07 subscriber_ready' not in subscriber:
        errors.append('Verified TLS subscriber readiness not recorded')
    alarm = check_alarm(lines, receipts, output, session, errors)
    heap = [int(row['free_heap_bytes']) for row in samples + diagnostics]
    if not heap or min(heap) <= 0:
        errors.append('Missing or exhausted free heap')
    return {'ok': not errors, 'errors': errors, 'session_id': session,
            'sample_count': len(samples), 'sample_span_s': duration,
            'telemetry_received': len(telemetry), 'telemetry_receive_span_s': receive_span,
            'max_sample_gap_s': max(sample_gaps, default=0),
            'max_telemetry_receive_gap_s': max(receive_gaps, default=0),
            'min_sampled_free_heap_bytes': min(heap, default=0),
            'max_sampled_free_heap_bytes': max(heap, default=0),
            'diagnostic_count': len(diagnostics), 'reconciliation': report, 'alarm': alarm}


def check_alarm(lines, receipts, output, session, errors):
    """Match threshold transitions, LED state, event IDs, and observer report."""
    transitions = fields(lines, 'alarm_transition=')
    states = [row['alarm_transition'] for row in transitions]
    if 'activated' not in states or 'cleared' not in states[states.index('activated') + 1:]:
        errors.append('No real activation followed by clearing')
    if any(row.get('led_state') != ('1' if row['alarm_transition'] == 'activated' else '0')
           for row in transitions):
        errors.append('Alarm transition and LED output disagree')
    attempts = fields(lines, 'M07 publish_attempt ')
    alarms = [row for row in attempts if row.get('kind') == 'alarm']
    got = [row for row in receipts if row.get('valid') and row.get('kind') == 'alarm']
    sent_ids = [(row.get('session_id'), int(row['seq']), row.get('event_id')) for row in alarms]
    got_ids = [(row.get('session_id'), row['seq'], row.get('event_id')) for row in got]
    if (len(alarms) != len(transitions) or not alarms or sent_ids != got_ids
            or len({row.get('event_id') for row in alarms}) != len(alarms)
            or any(row.get('event_id') in (None, '', 'none') for row in alarms)):
        errors.append('Alarm transitions and subscriber event IDs do not match')
    decoded = fields((output / 'subscriber.log').read_text(encoding='utf-8').splitlines(),
                     'M07 received_at_utc=')
    decoded_alarms = [row for row in decoded if row.get('kind') == 'alarm']
    expected_states = ['True' if row['alarm_transition'] == 'activated' else 'False'
                       for row in transitions]
    if ([row.get('alarm') for row in decoded_alarms] != expected_states
            or [row.get('event_id') for row in decoded_alarms] != [row.get('event_id') for row in alarms]):
        errors.append('Decoded subscriber alarm states do not match physical transitions')
    if not any('Sensor: BMP280 chip_id=0x58' in line for line in lines):
        errors.append('Real BMP280 initialization not recorded')
    if not any('local_only=0' in line for line in lines
               if line.startswith(('ALARM_DEMO temporary=', 'M09 temporary='))):
        errors.append('Networked physical demo not recorded')
    if not any(line.startswith('M04 time_source=') for line in lines):
        errors.append('Trusted device clock setup not recorded')
    observation_path = output / 'led-observation.json'
    observation = json.loads(observation_path.read_text()) if observation_path.exists() else {}
    if (observation.get('session_id') != session or observation.get('led_on') is not True
            or observation.get('led_off_after_on') is not True
            or not observation.get('observer') or not observation.get('statement')):
        errors.append('Independent LED ON then OFF observation missing for this session')
    return {'transitions': transitions, 'sent_event_ids': [row.get('event_id') for row in alarms],
            'received_event_ids': [row.get('event_id') for row in got],
            'independent_led_observation': observation}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        summary = assess(args.output)
    except (OSError, ValueError, KeyError, TypeError) as error:
        summary = {'ok': False, 'errors': [str(error)]}
    (args.output / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    print(json.dumps(summary, indent=2))
    return 0 if summary['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())

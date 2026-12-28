"""Audit one physical all-mode integration recording; keep labels private."""
import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path

from check_m09 import fields
from check_m16 import device_time
import check_m16_stress
import m10_evidence
import m16_capture
import m18_integration


def led_report(lines, workload):
    """Match every valid sample's alarm state to its logged LED command."""
    # Ticks can wrap over the run. Pair samples in sequence rather than by a
    # global tick dictionary, which could alias after repeated wraps.
    diagnostics = iter(fields(lines, 'elapsed_s='))
    count, last = 0, None
    for row in workload['records']:
        if row['record_type'] != 'M10_SAMPLE':
            continue
        sample = next(diagnostics, None)
        if (sample is None or int(sample['pico_ticks_ms']) != row['sample_ticks_ms']
                or int(sample['led_state']) != int(row['alarm'])
                or sample['valid'] != 'true' or int(sample['sensor_errors']) != 0):
            raise ValueError('LED/sample state mismatch, invalid sample or sensor error')
        count += 1
        last = row
    trailing = list(diagnostics)
    # capture() stops at the human-readable duration marker. Its next JSON
    # sample may remain unread, after the complete scheduled interval.
    if trailing:
        tail = trailing[0]
        delta = (int(tail['pico_ticks_ms']) - last['sample_ticks_ms'] + workload['period'] // 2) % workload['period'] - workload['period'] // 2
        if (len(trailing) != 1 or float(tail['elapsed_s']) < workload['end_s'] + 5
                or not 0 < delta <= 2500 or tail['valid'] != 'true'
                or int(tail['sensor_errors']) != 0 or int(tail['led_state']) != int(last['alarm'])):
            raise ValueError('Extra or incomplete LED diagnostic is not a healthy closing boundary')
    if not count:
        raise ValueError('Missing sensor/LED diagnostics')
    if any(int(row['queued_events']) for row in fields(lines, 'M08 diag ')
           if workload['manifest']['defense_mode'] in ('B0', 'D1')):
        raise ValueError('Immediate modes must not queue alarms')
    return dict(samples_checked=count, closing_boundary_diagnostics=len(trailing),
                observation='Logged LED commands, not independent visual observation')


def reconnect_windows(folder, lines, workload):
    """Align measured reconnect intervals, including bounded timeouts, to epoch seconds."""
    reference = json.loads((folder / 'events_private/host-clock.json').read_text())
    mapping = workload['mapping']
    intercept = reference['epoch_s'] - reference['monotonic_s'] + mapping['intercept_monotonic_s']
    tick_reference, pending, windows, outcomes = None, None, [], []
    period = workload['period']
    for line in lines:
        if line.startswith('M10_'):
            row = json.loads(line.split(' ', 1)[1])
            if 'ticks_ms' in row and 'elapsed_ms' in row:
                tick_reference = row['ticks_ms'], row['elapsed_ms']
        if not line.startswith(('M18 reconnect_start ', 'M18 reconnect_finish ')):
            continue
        row = fields([line], 'M18 ')[0]
        if tick_reference is None or row['session_id'] != workload['session_id']:
            raise ValueError('Reconnect probe has no matching session/clock')
        delta = (int(row['pico_ticks_ms']) - tick_reference[0] + period // 2) % period - period // 2
        elapsed = (tick_reference[1] + delta) / 1000
        if line.startswith('M18 reconnect_start '):
            if pending is not None:
                raise ValueError('Overlapping reconnect probes')
            pending = elapsed
        else:
            if pending is None or elapsed < pending:
                raise ValueError('Reconnect finish without an ordered start')
            outcomes.append(row['outcome'])
            if row['timeout'] == '1':
                if row['outcome'] != 'failed' or not 4.5 <= elapsed - pending <= 6:
                    raise ValueError('Reconnect timeout is not a measured 5 s attempt')
                windows.append(dict(slot='reconnect-{}'.format(len(outcomes)),
                    start_epoch_s=intercept + mapping['slope'] * pending - 0.5,
                    end_epoch_s=intercept + mapping['slope'] * elapsed + 0.5))
            pending = None
    expected = [row['reconnect'] for row in fields(lines, 'M08 reconnect=')]
    if pending is not None or outcomes != expected or 'ok' not in outcomes or 'failed' not in outcomes:
        raise ValueError('Missing reconnect probes, failed retry or successful recovery')
    return windows


def subscriber_states(folder, workload):
    """Verify historical alarm states by event ID, including queued old states."""
    logs = fields((folder / 'subscriber.log').read_text().splitlines(), 'M07 received_at_utc=')
    by_seq = {int(row['seq']): row for row in logs}
    receipts = [row for row in m10_evidence.rows(folder / 'receipts.jsonl') if 'event' not in row]
    if len(logs) != len(by_seq) or set(by_seq) != {row['seq'] for row in receipts}:
        raise ValueError('Subscriber state log is missing or duplicates received message IDs')
    events = {row['event_id']: row for row in workload['events']}
    count = 0
    for receipt in receipts:
        row = by_seq[receipt['seq']]
        if row['session_id'] != workload['session_id'] or row['kind'] != receipt['kind']:
            raise ValueError('Subscriber state log disagrees with receipt session/kind')
        if row['kind'] != 'alarm':
            continue
        event = events.get(receipt['event_id'])
        if (event is None or row['event_id'] != receipt['event_id']
                or row['alarm'] != str(event['transition'] == 'activated')):
            raise ValueError('Delivered alarm state does not match its logged transition/event ID')
        count += 1
    return dict(alarm_states_checked=count)


def immediate_report(folder, lines, workload):
    """Reconcile immediate alarms, failed attempts and bounded outage losses."""
    attempts, pending, elapsed = {}, None, None
    for line in lines:
        if line.startswith('M10_SAMPLE '):
            elapsed = json.loads(line.split(' ', 1)[1])['elapsed_ms'] / 1000
        row = next(iter(fields([line], 'M')), {})
        if line.startswith('M07 publish_attempt '):
            seq = int(row['seq'])
            if pending is not None or seq != len(attempts) or elapsed is None:
                raise ValueError('Duplicated, missing or overlapping immediate publication')
            attempts[seq] = dict(row, elapsed_s=elapsed)
            pending = attempts[seq]
        elif line.startswith(('M07 publish_result=failed ', 'M07 publish_result=call_returned ')):
            if pending is None or int(row['seq']) != int(pending['seq']):
                raise ValueError('Publication result has no matching attempt (including encoding overflow)')
            pending['result'] = row['publish_result']
            pending = None
    if pending is not None or not attempts:
        raise ValueError('Incomplete publication ledger')
    events = {row['event_id']: row for row in workload['events']}
    alarm_ids = [row['event_id'] for row in attempts.values() if row['kind'] == 'alarm']
    if alarm_ids != list(events) or any(row['session_id'] != workload['session_id'] for row in attempts.values()):
        raise ValueError('Each actual LED transition must have exactly one immediate alarm attempt')
    rows = m10_evidence.rows(folder / 'receipts.jsonl')
    received = [row for row in rows if 'event' not in row]
    seqs = [row['seq'] for row in received]
    if not received or seqs != sorted(set(seqs)):
        raise ValueError('Missing, duplicate or reordered receipts')
    to_device = device_time(folder, workload['mapping'])
    down, up = workload['down_s'], workload['up_s']
    failures = [seq for seq, row in attempts.items() if row['result'] == 'failed']
    if not failures or any(not down - 0.5 <= attempts[seq]['elapsed_s'] <= up + 10 for seq in failures):
        raise ValueError('No outage publication failure, or failure outside the controlled outage')
    healthy_alarm_delays = []
    for row in received:
        seq = row['seq']
        if seq not in attempts or row.get('valid') is not True or row.get('retained') is not False:
            raise ValueError('Unexpected, invalid or retained receipt')
        sent = attempts[seq]
        if (sent['result'] != 'call_returned' or row['session_id'] != sent['session_id']
                or row['kind'] != sent['kind'] or row['topic'] != sent['topic']
                or row['payload_bytes'] != int(sent['payload_bytes'])
                or (row['kind'] == 'alarm' and row['event_id'] != sent['event_id'])):
            raise ValueError('Receipt does not match the successful application publication')
        if row['kind'] == 'alarm':
            onset = events[row['event_id']]['elapsed_ms'] / 1000
            delay = to_device(datetime.fromisoformat(row['received_at_utc']).timestamp()) - onset
            if not down - 0.5 <= onset <= up + 10:
                if not 0 <= sent['elapsed_s'] - onset <= 0.5 or delay < -0.5:
                    raise ValueError('Alarm was not attempted immediately, or receipt precedes its transition')
                healthy_alarm_delays.append(delay)
    lost = [seq for seq, row in attempts.items() if row['result'] == 'call_returned' and seq not in seqs]
    if any(not down - 0.5 <= attempts[seq]['elapsed_s'] <= down + 10 for seq in lost):
        raise ValueError('Unexplained loss outside broker-stop detection window')
    telemetry = [row['elapsed_s'] for row in attempts.values() if row['kind'] == 'telemetry']
    if not telemetry:
        raise ValueError('No periodic telemetry attempts')
    phase = telemetry[0] - 5
    healthy = lambda at: not (90 <= at <= 100 or down - 5 <= at <= up + 20)
    counts = Counter(round((at - phase) / 5) for at in telemetry if healthy(at))
    expected = [slot for slot in range(1, int(workload['end_s'] // 5) + 1)
                if healthy(phase + slot * 5)]
    if (any(counts[slot] != 1 for slot in expected) or any(count > 1 for count in counts.values())
            or any(abs(at - phase - round((at - phase) / 5) * 5) > 0.5
                   for at in telemetry if healthy(at))):
        raise ValueError('Healthy periodic telemetry has a missing, extra or off-grid publication')
    if (to_device(datetime.fromisoformat(received[-1]['received_at_utc']).timestamp()) < workload['end_s'] - 5.5
            or sum(row['kind'] == 'alarm' for row in received) < 10
            or not any(row['kind'] == 'telemetry' for row in received)):
        raise ValueError('Missing healthy alarms, telemetry or recovered publication tail')
    return dict(attempted=len(attempts), received=len(received), failed_on_device=failures,
                lost_at_broker_stop=lost, healthy_periodic_slots_checked=len(expected),
                max_healthy_alarm_receipt_delay_s=max(healthy_alarm_delays, default=None), alarm_fates={
                    'received': [row['event_id'] for row in received if row['kind'] == 'alarm'],
                    'failed_during_outage': [attempts[seq]['event_id'] for seq in failures
                                             if attempts[seq]['kind'] == 'alarm'],
                    'lost_at_broker_stop': [attempts[seq]['event_id'] for seq in lost
                                             if attempts[seq]['kind'] == 'alarm']})


def assess(folder):
    """Require mode-specific delivery, LED, padding, capture and recovery contracts."""
    folder = Path(folder)
    report = dict(milestone='M18', ok=False, errors=[], scope='Recorded physical integration run')
    try:
        manifest = json.loads((folder / 'manifest.json').read_text())
        mode = manifest['defense_mode']
        report['defense_mode'] = mode
        if mode not in m18_integration.MODES:
            raise ValueError('Unknown defense mode')
        workload = check_m16_stress.workload_evidence(folder, mode, m18_integration.schedule)
        lines = (folder / 'device.log').read_text().splitlines()
        text = '\n'.join(lines)
        if (not all(marker in text for marker in ('Sensor: BMP280 chip_id=0x58',
                'M09 capture_complete=true', 'M09 restored_config=true led_commanded=off'))
                or any(marker in text for marker in ('Traceback', 'publish_callback=failed'))):
            raise ValueError('Missing physical initialization, complete recording, restoration or runtime failure')
        report['led'] = led_report(lines, workload)
        report['subscriber_states'] = subscriber_states(folder, workload)
        windows = reconnect_windows(folder, lines, workload)
        attempts = fields(lines, 'M07 publish_attempt ')
        contracts = {(row['topic'], int(row['qos'])) for row in attempts}
        if len(contracts) != 1 or next(iter(contracts))[1] != 0:
            raise ValueError('Integration requires one shared topic and QoS 0')
        if any(row['defense_mode'] != mode or row['session_id'] != workload['session_id']
               or row['kind'] not in ('telemetry', 'alarm') for row in attempts):
            raise ValueError('Mixed publication mode or session')
        target = manifest.get('padding_target_bytes')
        if mode in ('D1', 'D3'):
            if type(target) is not int or target <= 0 or any(int(row['payload_bytes']) != target for row in attempts):
                raise ValueError('Padded mode has missing, invalid or inconsistent target sizes')
        elif target is not None:
            raise ValueError('Unpadded mode must record a null padding target')
        receipt_rows = m10_evidence.rows(folder / 'receipts.jsonl')
        if ([row.get('event') for row in receipt_rows].count('subscriber_connect') < 2
                or not any(row.get('event') == 'subscriber_disconnect' for row in receipt_rows)
                or 'M07 subscriber_tls=verified' not in (folder / 'subscriber.log').read_text()):
            raise ValueError('Missing subscriber TLS/disconnect/reconnect evidence')
        heap = fields(lines, 'elapsed_s=') + fields(lines, 'M08 diag ')
        if not heap or min(int(row['free_heap_bytes']) for row in heap) <= 0:
            raise ValueError('Missing or exhausted sampled free heap')
        if mode in ('D2', 'D3'):
            fixed = check_m16_stress.assess(folder, mode, m18_integration.schedule)
            if not fixed['ok']:
                raise ValueError('Fixed-rate contract: ' + '; '.join(fixed['errors']))
            report['delivery'] = fixed['delivery']
            report['queue'] = fixed['device']
            report['wire'] = fixed['wire']
            capture = fixed['capture']
        else:
            if any(line.startswith('M16 ') for line in lines):
                raise ValueError('Immediate modes must not use a fixed-rate slot queue')
            report['delivery'] = immediate_report(folder, lines, workload)
            report['queue'] = dict(max_queue=0, policy='Immediate attempt, no replay after failure')
            capture = m16_capture.assess(folder, timeout_windows=windows)
            if not capture['ok']:
                raise ValueError('Integration capture: ' + '; '.join(capture['errors']))
        report.update(ok=True, session_id=workload['session_id'], profile=workload['profile'],
            publication_contract=dict(topic=next(iter(contracts))[0], qos=0),
            padding_target_bytes=target, min_sampled_free_heap_bytes=min(int(row['free_heap_bytes']) for row in heap),
            capture=capture, clock_uncertainty_s=workload['mapping']['uncertainty_s'],
            configuration_restored=True, timeout_attempts=len(windows))
    except (OSError, ValueError, KeyError, TypeError, IndexError, StopIteration) as error:
        report['errors'].append(str(error) or repr(error))
    return report


def main(argv=None):
    """Write m18-summary.json beside the private recording."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.run.is_dir():
        parser.error('Choose an existing integration run folder')
    report = assess(args.run)
    text = json.dumps(report, indent=2, allow_nan=False)
    (args.run / 'm18-summary.json').write_text(text, encoding='utf-8')
    print(text)
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())

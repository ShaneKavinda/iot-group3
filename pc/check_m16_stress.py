"""Audit the opt-in M16 physical stress run without weakening M10/M11 rules."""
import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path

from check_m09 import fields
from check_m16 import device_time
import m10_evidence
import m16_capture
import m16_stress


def ledger(lines, period, expected_mode='D2'):
    """Replay the bounded FIFO and verify every slot, attempt, drop and alarm fate."""
    queue, alarms, attempts, slots, missed = [], {}, {}, [], []
    pending, next_slot, max_queue, burst_queue = None, 1, 0, 0
    tick_reference = None
    dropped, sent = [], []
    reconnect_results = []
    reconnect_error = None
    for line in lines:
        if line.startswith('M10_'):
            record = json.loads(line.split(' ', 1)[1])
            if line.startswith('M10_SAMPLE ') and slots and 'reconnect_finished_s' not in slots[-1]:
                slots[-1]['reconnect_finished_s'] = record['elapsed_ms'] / 1000
            if 'ticks_ms' in record and 'elapsed_ms' in record:
                tick_reference = record['ticks_ms'], record['elapsed_ms']
        row = next(iter(fields([line], 'M')), {})
        if line.startswith('M16 event=dropped '):
            if len(queue) != 8 or row.get('event_id') != queue[0] or row.get('reason') != 'queue_full':
                raise ValueError('Overflow did not drop exactly the oldest of eight alarms')
            dropped.append(queue.pop(0))
        elif line.startswith('M16 event=queued '):
            event = row['event_id']
            if event in alarms or int(row['after_slot']) != next_slot - 1:
                raise ValueError('Duplicate event ID or inconsistent queue slot')
            queue.append(event)
            alarms[event] = dict(after_slot=next_slot - 1)
            max_queue = max(max_queue, len(queue))
            if next_slot * 5 < 90:
                burst_queue = max(burst_queue, len(queue))
            if len(queue) > 8 or int(row['queued_events']) != len(queue):
                raise ValueError('Queue bound or queued-event count is wrong')
        elif line.startswith('M07 publish_attempt '):
            seq = int(row['seq'])
            if pending is not None or seq in attempts or row.get('defense_mode') != expected_mode:
                raise ValueError('Extra/duplicate publication or wrong defense mode')
            attempts[seq] = dict(row)
            pending = attempts[seq]
        elif line.startswith(('M07 publish_result=failed ', 'M07 publish_result=call_returned ')):
            if pending is None or int(row['seq']) != int(pending['seq']):
                raise ValueError('Publication result has no matching attempt')
            pending['result'] = row['publish_result']
        elif line.startswith(('M08 reconnect=ok ', 'M08 reconnect=failed ')):
            reconnect_results.append(row['reconnect'])
            reconnect_error = ('timeout' if 'ETIMEDOUT' in line else 'memory' if 'ENOMEM' in line
                               else 'other') if row['reconnect'] == 'failed' else None
        elif line.startswith('M16 slots_missed '):
            count = int(row['count'])
            if int(row['first_slot']) != next_slot or count <= 0 or pending is not None:
                raise ValueError('Missed slots are missing, repeated or contain a publish')
            missed.extend(range(next_slot, next_slot + count))
            next_slot += count
        elif line.startswith('M16 slot='):
            slot, outcome = int(row['slot']), row['outcome']
            if slot != next_slot or outcome not in ('sent', 'failed', 'disconnected', 'reconnected'):
                raise ValueError('Wrong slot order or unexpected slot outcome')
            requires_attempt = outcome in ('sent', 'failed')
            expected_reconnect = ['ok'] if outcome == 'reconnected' else ['failed'] if outcome == 'disconnected' else []
            if reconnect_results != expected_reconnect:
                raise ValueError('Reconnect attempts do not match one attempt per disconnected slot')
            reconnect_results = []
            if requires_attempt != (pending is not None):
                raise ValueError('A slot has the wrong number of publish attempts')
            if not requires_attempt and (row['content'] != 'none' or row['event_id'] != 'none'):
                raise ValueError('Reconnect/disconnected slot must not claim application content')
            if pending is not None:
                if pending.get('result') != ('call_returned' if outcome == 'sent' else 'failed'):
                    raise ValueError('Slot outcome disagrees with publication result')
                if pending['kind'] != row['content'] or pending['event_id'] != row['event_id']:
                    raise ValueError('Slot and publication content disagree')
                if row['content'] == 'alarm':
                    if not queue or queue[0] != row['event_id']:
                        raise ValueError('Alarm delivery is not FIFO or changed ID on retry')
                    event = queue[0]
                    if int(row['waited_slots']) != slot - alarms[event]['after_slot']:
                        raise ValueError('Alarm waiting time is inconsistent')
                    if outcome == 'sent':
                        sent.append(queue.pop(0))
                elif row['content'] != 'telemetry' or queue:
                    raise ValueError('Queued alarm was bypassed, or old/invalid telemetry was sent')
                pending['slot'] = slot
            if int(row['queued_events']) != len(queue) or tick_reference is None:
                raise ValueError('Slot queue count or workload clock reference is missing')
            tick, elapsed_ms = tick_reference
            delta = (int(row['pico_ticks_ms']) - tick + period // 2) % period - period // 2
            slots.append(dict(row, elapsed_s=(elapsed_ms + delta) / 1000,
                              reconnect_error=reconnect_error,
                              seq=None if pending is None else int(pending['seq'])))
            reconnect_error = None
            pending = None
            next_slot += 1
    if not slots or pending is not None or reconnect_results or queue:
        raise ValueError('Incomplete slot log or alarms still queued at the end')
    phase = slots[0]['elapsed_s'] - int(slots[0]['slot']) * 5
    max_offset = max(abs(row['elapsed_s'] - phase - int(row['slot']) * 5) for row in slots)
    if max_offset > 0.5:
        raise ValueError('Device publication slot drift exceeds 0.5 s')
    if set(sent) | set(dropped) != set(alarms) or set(sent) & set(dropped):
        raise ValueError('An alarm was lost, merged or delivered after being dropped')
    return dict(slots=slots, missed=missed, alarms=alarms, sent=sent, dropped=dropped,
                attempts=attempts, max_queue=max_queue, burst_queue=burst_queue,
                phase_s=phase, max_device_slot_offset_s=max_offset)


def timeout_windows(folder, device, mapping):
    """Return bounded, clock-aligned windows for explicitly logged connect timeouts."""
    reference = json.loads((folder / 'events_private/host-clock.json').read_text())
    intercept = reference['epoch_s'] - reference['monotonic_s'] + mapping['intercept_monotonic_s']
    windows = []
    for row in device['slots']:
        if row['reconnect_error'] != 'timeout':
            continue
        duration = row.get('reconnect_finished_s', row['elapsed_s']) - row['elapsed_s']
        if row['outcome'] != 'disconnected' or not 4.5 <= duration <= 6:
            raise ValueError('Connect timeout has no matching bounded 5 s attempt/sample evidence')
        windows.append(dict(slot=int(row['slot']),
            start_epoch_s=intercept + mapping['slope'] * row['elapsed_s'] - 0.5,
            end_epoch_s=intercept + mapping['slope'] * row['reconnect_finished_s'] + 0.5,
            observed_duration_s=duration))
    return windows


def workload_evidence(folder, expected_mode='D2', expected_schedule=None):
    """Validate the frozen profile, observed transitions, clocks, fault and real samples."""
    private = folder / 'events_private'
    manifest = json.loads((folder / 'manifest.json').read_text())
    schedule = json.loads((private / 'schedule.json').read_text())
    expected = (expected_schedule(manifest['on_c'], manifest['off_c']) if expected_schedule is not None
                else m16_stress.schedule(manifest['on_c'], manifest['off_c'], profile=schedule.get('profile')))
    if manifest.get('defense_mode') != expected_mode or schedule != expected:
        raise ValueError('Run is not the fixed D2 M16 stress profile')
    legacy = schedule['profile'] == m16_stress.LEGACY_PROFILE
    immediate = expected_mode in ('B0', 'D1') and expected_schedule is not None
    planned_up_s = 225 if legacy else m16_stress.BROKER_UP_MS / 1000
    digest = hashlib.sha256((private / 'schedule.json').read_bytes()).hexdigest()
    records = m10_evidence.rows(private / 'device-private.jsonl')
    reference = json.loads((private / 'host-clock.json').read_text())
    ready = [row for row in records if row['record_type'] == 'M10_READY']
    if len(ready) != 1 or any(row.get('schedule_sha256') != digest for row in (
            ready[0], reference, manifest)):
        raise ValueError('Missing workload startup or mismatched schedule hashes')
    session = ready[0]['session_id']
    if any(row.get('session_id') != session or row.get('origin') != 'simulated' for row in records):
        raise ValueError('Mixed/restarted workload sessions')
    wraps = m10_evidence.verify_ticks(records, ready[0]['tick_period_ms'])
    events = [row for row in records if row['record_type'] == 'M10_EVENT']
    if len(events) != len(schedule['steps']) - 1 or len({row['event_id'] for row in events}) != len(events):
        missing = [step['step_id'] for step in schedule['steps'][1:]
                   if step['step_id'] not in {row['step_id'] for row in events}]
        raise ValueError('Missing or duplicated scheduled alarm transitions: expected {}, observed {}; '
                         'missing step IDs {}'.format(len(schedule['steps']) - 1, len(events), missing))
    for event, step in zip(events, schedule['steps'][1:]):
        # Five seconds of blocking connect + two filtered samples + 0.5 s margin.
        fault_step = 115000 <= step['at_ms'] < (planned_up_s + (20 if immediate else 0)) * 1000
        max_delay_ms = (12500 if immediate else 7500) if not legacy and fault_step else 2500
        if (event['step_id'] != step['step_id'] or event['transition'] != step['transition']
                or event['planned_elapsed_ms'] != step['at_ms'] or event['schedule_sha256'] != digest
                or not 0 <= event['elapsed_ms'] - step['at_ms'] <= max_delay_ms):
            raise ValueError('Actual filter/LED transition does not match the stress schedule')
    samples = [row for row in records if row['record_type'] == 'M10_SAMPLE']
    if (not samples or samples[0]['elapsed_ms'] > 1000 or samples[-1]['elapsed_ms'] < schedule['total_ms']
            or any(not row['valid'] or row['real_temp_c'] is None or row['real_pressure_pa'] is None
                   for row in samples)):
        raise ValueError('Missing, invalid or incomplete physical sensor samples')
    for first, last in zip(samples, samples[1:]):
        fault_window = (90000 <= first['elapsed_ms'] <= 100000
                        or 110000 <= first['elapsed_ms'] <= (planned_up_s + 20) * 1000)
        if not 0 < last['elapsed_ms'] - first['elapsed_ms'] <= ((13000 if immediate else 8000) if fault_window else 2500):
            raise ValueError('Unexplained sensor sample gap')
    faults = [row for row in records if row['record_type'] == 'M10_FAULT']
    if ([row['action'] for row in faults] != ['loop_stall_begin', 'loop_stall_end']
            or not 94000 <= faults[0]['elapsed_ms'] <= 96000
            or not 2000 <= faults[1]['elapsed_ms'] - faults[0]['elapsed_ms'] <= 2500):
        raise ValueError('The deliberate 2 s physical loop stall was not observed')
    markers = m10_evidence.rows(private / 'sync.jsonl')
    if any(row['session_id'] != session for row in markers):
        raise ValueError('Clock markers belong to a different session')
    # Fixed profile windows, chosen before measurement: use healthy markers only.
    healthy_after_s = planned_up_s + 55
    healthy = [row for row in markers if row['device_elapsed_s'] < 90 or row['device_elapsed_s'] > healthy_after_s]
    mapping = m10_evidence.clock_mapping(healthy)
    mapping['uncertainty_s'] += reference['anchor_uncertainty_s'] + abs(reference['wall_clock_step_s'])
    mapping['excluded_fault_window_s'] = [90, healthy_after_s]
    mapping['excluded_markers'] = len(markers) - len(healthy)
    if (mapping['uncertainty_s'] > 0.5 or mapping['first_device_s'] > 15
            or mapping['last_device_s'] < (schedule['warmup_ms'] + schedule['analysis_ms']) / 1000):
        raise ValueError('Healthy clock markers do not bracket the run within 0.5 s uncertainty')
    actions = m10_evidence.rows(private / 'm16-host-actions.jsonl')
    if ([row['action'] for row in actions] != ['broker_down', 'broker_up']
            or not 115000 <= actions[0]['device_elapsed_ms'] <= 123000
            or not planned_up_s * 1000 <= actions[1]['device_elapsed_ms'] <= (planned_up_s + (13 if immediate else 8)) * 1000):
        raise ValueError('Missing or mistimed broker stop/restart')
    down_s, up_s = [row['device_elapsed_ms'] / 1000 for row in actions]
    return dict(manifest=manifest, mapping=mapping, records=records, events=events,
                profile=schedule['profile'], end_s=(schedule['warmup_ms'] + schedule['analysis_ms']) / 1000,
                period=ready[0]['tick_period_ms'], session_id=session, tick_wraps_observed=wraps,
                samples=len(samples), down_s=down_s, up_s=up_s)


def delivery_evidence(folder, device, mapping, down_s, up_s, errors=None, measurements=None):
    """Match every received ID and account for outage-only QoS 0 telemetry loss."""
    rows = m10_evidence.rows(folder / 'receipts.jsonl')
    received = [row for row in rows if 'event' not in row]
    if not received or any(row.get('valid') is not True or row.get('retained') is not False for row in received):
        raise ValueError('Missing, invalid or retained receipts')
    by_seq = {row['seq']: row for row in received}
    if len(by_seq) != len(received) or [row['seq'] for row in received] != sorted(by_seq):
        raise ValueError('Duplicated or reordered received sequence IDs')
    success = {row['seq']: row for row in device['slots'] if row['outcome'] == 'sent'}
    to_device = device_time(folder, mapping)
    offsets, late = [], []
    for seq, row in by_seq.items():
        if seq not in success:
            raise ValueError('Receipt does not match a successful publication')
        attempt = device['attempts'][seq]
        if (row['session_id'] != attempt['session_id'] or row['kind'] != attempt['kind']
                or row['topic'] != attempt['topic'] or row['payload_bytes'] != int(attempt['payload_bytes'])
                or (row['kind'] == 'alarm' and row['event_id'] != attempt['event_id'])):
            raise ValueError('Receipt session, schema, size or event ID differs from publication')
        elapsed = to_device(datetime.fromisoformat(row['received_at_utc']).timestamp())
        measured = dict(seq=seq, slot=int(success[seq]['slot']), kind=row['kind'],
                        slot_elapsed_s=success[seq]['elapsed_s'], received_elapsed_s=elapsed,
                        offset_s=elapsed - success[seq]['elapsed_s'])
        offsets.append(measured)
        if abs(measured['offset_s']) > 0.5:
            late.append(measured)
    lost = sorted(set(success) - set(by_seq))
    if any(device['attempts'][seq]['kind'] != 'telemetry'
           or not down_s - 0.5 <= success[seq]['elapsed_s'] <= down_s + 10 for seq in lost):
        raise ValueError('Unexplained message loss outside the broker-stop detection window')
    received_events = [row['event_id'] for row in received if row['kind'] == 'alarm']
    if received_events != device['sent']:
        raise ValueError('A surviving queued alarm is missing, duplicated or out of FIFO order')
    if [row.get('event') for row in rows if row.get('event') in ('subscriber_disconnect', 'subscriber_connect')].count(
            'subscriber_connect') < 2:
        raise ValueError('No subscriber reconnect evidence')
    subscriber = (folder / 'subscriber.log').read_text()
    if 'M07 subscriber_tls=verified' not in subscriber:
        raise ValueError('Missing verified TLS subscriber evidence')
    if late:
        worst = max(late, key=lambda row: abs(row['offset_s']))
        message = ('A successful receipt is outside its publication slot: seq={} slot={} '
                   'offset={:.6f} s, limit=0.500000 s ({} late receipt(s))').format(
                       worst['seq'], worst['slot'], worst['offset_s'], len(late))
        if errors is None:
            raise ValueError(message)
        errors.append(message)
    if measurements is not None:
        measurements.extend(offsets)
    return dict(received=len(received), surviving_alarms_received=len(received_events),
                late_receipts=late, tolerance_s=0.5,
                max_absolute_receipt_offset_s=max(abs(row['offset_s']) for row in offsets),
                outage_lost_telemetry_sequences=lost,
                interpretation='QoS 0 telemetry loss allowed only within 10 s of broker stop; no alarm loss allowed')


def wire_evidence(folder, capture, device, mapping, lost=(), errors=None, measurements=None):
    """Check receipt-matched publication traffic on each complete TLS connection."""
    from extract_metadata import read_metadata
    packets = list(read_metadata(folder / 'events_private/m16-packets.csv'))
    to_device = device_time(folder, mapping)
    origin = float(capture['capture_epoch_origin_s'])
    sent = [row for row in device['slots'] if row['outcome'] == 'sent']
    counts = {row['seq']: 0 for row in sent}
    by_flow, excluded, offsets, late = {}, 0, [], []
    for packet in packets:
        if packet['direction'] != 'pico_to_broker' or not int(packet['tcp_payload_bytes']):
            continue
        time_s = to_device(origin + float(packet['timestamp_s']))
        by_flow.setdefault(packet['flow_id'], []).append(time_s)
    for flow in capture['complete_tls_flows']:
        times = by_flow.get(flow, [])
        matched = [(time_s, min(sent, key=lambda row: abs(time_s - row['elapsed_s']))) for time_s in times]
        in_slot = [(time_s, row) for time_s, row in matched if abs(time_s - row['elapsed_s']) <= 0.5]
        if not in_slot:
            raise ValueError('A complete TLS flow has no matched application traffic')
        first, last = min(time for time, _ in in_slot), max(time for time, _ in in_slot)
        for time_s, row in matched:
            measured = dict(flow_id=flow, elapsed_s=time_s, seq=row['seq'], slot=int(row['slot']),
                            slot_elapsed_s=row['elapsed_s'], offset_s=time_s - row['elapsed_s'])
            if abs(time_s - row['elapsed_s']) <= 0.5:
                counts[row['seq']] += 1
                offsets.append(measured)
            elif first <= time_s <= last:
                late.append(measured)
                offsets.append(measured)
            else:
                excluded += 1  # TLS setup before first publication, closure after last.
    missing = [seq for seq, count in counts.items() if not count and seq not in lost]
    failures = []
    if late:
        worst = max(late, key=lambda row: abs(row['offset_s']))
        failures.append(('Captured data between publications is outside the 5 s grid: '
                         '{} packet(s), worst seq={} slot={} offset={:.6f} s, limit=0.500000 s').format(
                             len(late), worst['seq'], worst['slot'], worst['offset_s']))
    if missing:
        failures.append('Successful publication slots have no captured data within 0.5 s: ' + str(missing))
    if failures:
        if errors is None:
            raise ValueError('; '.join(failures))
        errors.extend(failures)
    if measurements is not None:
        measurements.extend(offsets)
    return dict(matched_publications=sum(bool(count) for count in counts.values()),
                off_slot_data_packets=len(late), slots_without_packets=missing,
                late_packets=late, tolerance_s=0.5,
                connection_setup_or_closure_packets=excluded,
                packets_per_matched_slot=dict(Counter(count for count in counts.values() if count)))


def runtime_diagnostics(lines, device, delivery):
    """Summarize optional sender/heap probes without changing acceptance limits."""
    timings = fields(lines, 'M16 timing ')
    preparation = fields(lines, 'M16 gc_prepare ')
    if not timings:
        return dict(available=False, interpretation='This recording predates per-slot sender timing probes')
    by_slot = {int(row['slot']): row for row in timings}
    if len(by_slot) != len(timings) or set(by_slot) != {int(row['slot']) for row in device['slots']}:
        raise ValueError('Sender timing probes do not match the recorded slot log')
    successful = [by_slot[int(row['slot'])] for row in device['slots'] if row['outcome'] == 'sent']
    late = []
    for row in delivery['late_receipts']:
        trace = by_slot[row['slot']]
        late.append(dict(seq=row['seq'], slot=row['slot'], receipt_offset_s=row['offset_s'],
                         call_duration_ms=int(trace['call_duration_ms']),
                         heap_before_bytes=int(trace['heap_before_bytes']),
                         heap_after_bytes=int(trace['heap_after_bytes'])))
    return dict(available=True, slot_calls=len(timings), heap_preparations=len(preparation),
        max_successful_publish_call_ms=max(int(row['call_duration_ms']) for row in successful),
        min_heap_before_successful_publish_bytes=min(int(row['heap_before_bytes']) for row in successful),
        max_gc_duration_ms=max((int(row['duration_ms']) for row in preparation), default=None),
        min_remaining_gc_headroom_ms=min((int(row['headroom_ms']) for row in preparation), default=None),
        late_receipt_sender_traces=late,
        interpretation='Slot call timing includes encode, log and publish/reconnect work. '
                       'Successful socket writes do not establish radio transmission time.')


def transport_diagnostics(receipts, packets):
    """Split observed slot latency at the first and last captured data packet.

    Packet groups come from the audit's nearest-slot matching, not decrypted
    MQTT records. This locates an observed delay boundary, not a radio fault.
    """
    grouped = {}
    for row in packets:
        grouped.setdefault(row['seq'], []).append(row['offset_s'])
    rows = []
    for receipt in receipts:
        offsets = grouped.get(receipt['seq'])
        if not offsets:
            continue
        first, last = min(offsets), max(offsets)
        rows.append(dict(seq=receipt['seq'], slot=receipt['slot'],
                         first_packet_offset_s=first, last_packet_offset_s=last,
                         packet_group_span_s=last - first,
                         receipt_after_last_packet_s=receipt['offset_s'] - last,
                         receipt_offset_s=receipt['offset_s']))
    return dict(matched_receipts=len(rows),
                late_receipts=[row for row in rows if abs(row['receipt_offset_s']) > 0.5],
                interpretation='Slot-to-first-packet includes sender buffering, Wi-Fi/AP/network '
                               'and PC capture arrival. Packet groups are nearest-slot metadata '
                               'matches, not decrypted MQTT boundaries. No component is isolated; '
                               'a wired-PC or independent network observation is required.')


def assess(folder, expected_mode='D2', expected_schedule=None):
    """Require every physical stress criterion; return a fail-closed report."""
    folder = Path(folder)
    report = dict(milestone='M16', profile=None, ok=False, errors=[],
                  scope='Physical board/network recording with simulated alarm inputs and a deliberate loop stall')
    try:
        report['profile'] = json.loads((folder / 'events_private/schedule.json').read_text()).get('profile')
        if expected_mode not in ('D2', 'D3'):
            raise ValueError('Fixed-rate stress audit requires D2 or D3')
        workload = workload_evidence(folder, expected_mode, expected_schedule)
        report['profile'] = workload['profile']
        lines = (folder / 'device.log').read_text(encoding='utf-8').splitlines()
        text = '\n'.join(lines)
        if (not all(marker in text for marker in ('Sensor: BMP280 chip_id=0x58',
                'M09 capture_complete=true', 'M09 restored_config=true led_commanded=off'))
                or any(marker in text for marker in ('Traceback', 'publish_callback=failed'))):
            raise ValueError('Missing physical initialization, complete recording, restoration or runtime failure')
        device = ledger(lines, workload['period'], expected_mode)
        if any(row['session_id'] != workload['session_id'] for row in device['attempts'].values()):
            raise ValueError('Publication session differs from workload session')
        if any(row.get('session_id') != workload['session_id'] for row in fields(lines, 'M16 ')):
            raise ValueError('M16 slot/event logs contain a different session')
        if set(device['alarms']) != {row['event_id'] for row in workload['events']}:
            raise ValueError('Queued alarm IDs do not match actual filter/LED transitions')
        if device['max_queue'] != 8 or device['burst_queue'] < 2 or not device['dropped']:
            raise ValueError('Healthy burst, eight-event queue bound and overflow were not exercised')
        onset = {row['event_id']: row['elapsed_ms'] / 1000 for row in workload['events']}
        if any(not workload['down_s'] <= onset[event] <= workload['up_s'] for event in device['dropped']):
            raise ValueError('An overflow drop occurred outside the planned outage')
        outcomes = Counter(row['outcome'] for row in device['slots'])
        if any(not outcomes[key] for key in ('failed', 'disconnected', 'reconnected')):
            raise ValueError('No confirmed publication failure, disconnected slot or successful reconnect')
        if any(row['outcome'] == 'reconnected' and not workload['up_s'] <= row['elapsed_s'] <=
               workload['up_s'] + 15 for row in device['slots']):
            raise ValueError('Reconnect occurred outside the broker-restart window')
        if any(row['outcome'] == 'failed' and not workload['down_s'] - 0.5 <= row['elapsed_s'] <=
               workload['up_s'] + 10 for row in device['slots']):
            raise ValueError('A publication failed outside the controlled outage')
        if (device['slots'][0]['elapsed_s'] > 5.5 or device['slots'][-1]['elapsed_s'] < workload['end_s']
                or any(row['outcome'] != 'sent' or int(row['queued_events']) for row in device['slots'][-10:])):
            raise ValueError('Missing startup coverage or stable, empty-queue recovery tail')
        missed_times = [device['phase_s'] + slot * 5 for slot in device['missed']]
        if not any(94 <= value <= 100 for value in missed_times):
            raise ValueError('Loop stall did not produce an explicitly logged missed slot')
        if any(not (90 <= value <= 100 or workload['down_s'] <= value <= workload['up_s'] + 10)
               for value in missed_times):
            raise ValueError('Unexplained missed slot outside deliberate fault windows')
        heap = fields(lines, 'elapsed_s=') + fields(lines, 'M08 diag ')
        if not heap or min(int(row['free_heap_bytes']) for row in heap) <= 0:
            raise ValueError('Missing or exhausted sampled free heap')
        receipt_measurements, packet_measurements = [], []
        delivery = delivery_evidence(folder, device, workload['mapping'], workload['down_s'], workload['up_s'],
                                     errors=report['errors'], measurements=receipt_measurements)
        windows = timeout_windows(folder, device, workload['mapping'])
        capture = m16_capture.assess(folder, timeout_windows=windows)
        if not capture['ok']:
            raise ValueError('Stress capture: ' + '; '.join(capture['errors']))
        wire = wire_evidence(folder, capture, device, workload['mapping'],
                             delivery['outage_lost_telemetry_sequences'], errors=report['errors'],
                             measurements=packet_measurements)
        report.update(ok=not report['errors'], session_id=workload['session_id'], clock_mapping=workload['mapping'],
            tick_wraps_observed=workload['tick_wraps_observed'], real_sensor_samples=workload['samples'],
            coverage=dict(healthy_burst=True, bounded_queue=True, overflow=True,
                          broker_recovery=True, missed_slot_recovery=True, configuration_restored=True,
                          receipt_timing=not delivery['late_receipts'],
                          wire_slot_timing=not wire['late_packets'] and not wire['slots_without_packets']),
            device=dict(slots=len(device['slots']), missed_slots=device['missed'], outcomes=dict(outcomes),
                        max_queue=device['max_queue'], healthy_burst_queue=device['burst_queue'],
                        alarm_fates=dict(sent=len(device['sent']), dropped=len(device['dropped'])),
                        max_device_slot_offset_s=device['max_device_slot_offset_s']),
            delivery=delivery, capture=capture, wire=wire,
            min_sampled_free_heap_bytes=min(int(row['free_heap_bytes']) for row in heap))
        report['observed_connect_timeouts'] = len(windows)
        report['runtime_diagnostics'] = runtime_diagnostics(lines, device, delivery)
        report['transport_diagnostics'] = transport_diagnostics(receipt_measurements, packet_measurements)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        report['ok'] = False
        report['errors'].append(str(error))
    return report


def main(argv=None):
    """Save m16-stress-summary.json and return zero only on acceptance."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.run.is_dir():
        parser.error('Choose an existing recorded stress run folder')
    report = assess(args.run)
    (args.run / 'm16-stress-summary.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())

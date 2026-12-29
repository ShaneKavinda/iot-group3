"""M22 explicit byte, common-clock latency and full-session counting rules."""
from collections import Counter
from datetime import datetime
from decimal import Decimal
import math
import statistics
import json

import numpy as np

from check_m09 import fields
from reconcile_m08 import parse_device_log, parse_receipts, reconcile


def describe(values):
    values = list(values)
    if any(not math.isfinite(v) for v in values):
        raise ValueError('Nonfinite measurement')
    return dict(count=len(values), minimum=min(values, default=None), maximum=max(values, default=None),
                mean=statistics.fmean(values) if values else None,
                median=statistics.median(values) if values else None,
                p95=float(np.quantile(values, .95, method='linear')) if values else None)


def bandwidth(packets, start_s, end_s):
    start, end = Decimal(str(start_s)), Decimal(str(end_s))
    if not start.is_finite() or not end.is_finite() or end <= start:
        raise ValueError('Invalid half-open bandwidth interval')
    def total(selected):
        selected = [r for r in selected if r['direction'] == 'pico_to_broker']
        return dict(ipv4_bytes=sum(int(r['ip_length_bytes']) for r in selected),
                    packets=len(selected), retransmitted_packets=sum(int(r['retransmission']) for r in selected),
                    tcp_payload_bytes=sum(int(r['tcp_payload_bytes']) for r in selected))
    return dict(primary=total(r for r in packets if start <= Decimal(r['timestamp_s']) < end),
                whole_capture=total(packets), start_s=float(start), end_s=float(end),
                duration_s=float(end - start), byte_layer='IPv4 total length')


def corroborate(receipts, subscriber_lines, device_lines, session_id):
    """Check receipt timestamps against historically sealed subscriber output."""
    messages = [r for r in receipts if 'event' not in r]
    observed = fields(subscriber_lines, 'M07 received_at_utc=')
    def identity(row, log=False):
        return (row['received_at_utc'], row['topic'], row['device_id'], row['session_id'],
                int(row['seq']), row['kind'], row.get('event_id') if row.get('event_id') != 'none' else None,
                row['retained'] == 'True' if log else row['retained'])
    if (any(r.get('valid') is not True or r.get('retained') is not False
            or r.get('session_id') != session_id or r['kind'] not in ('telemetry', 'alarm') for r in messages)
            or any('message=invalid' in line for line in subscriber_lines)
            or Counter(identity(r) for r in messages) != Counter(identity(r, True) for r in observed)):
        raise ValueError('Receipts do not match sealed subscriber timestamps/identities')
    attempts = fields(device_lines, 'M07 publish_attempt ')
    sent = {(r['session_id'], int(r['seq'])): r for r in attempts}
    if len(sent) != len(attempts):
        raise ValueError('Duplicate device publication identity')
    for row in messages:
        publication = sent.get((row['session_id'], row['seq']))
        if (publication is None or publication['kind'] != row['kind']
                or publication['topic'] != row['topic'] or int(publication['qos']) != 0
                or int(publication['payload_bytes']) != row['payload_bytes']):
            raise ValueError('Receipt does not match device publication contract')


def latency(events, receipts, origin_s, start_s, end_s, resolution_s):
    if not math.isfinite(resolution_s) or resolution_s < 0:
        raise ValueError('Invalid receipt timestamp resolution')
    # M11 deliberately preserves the packet epoch as an exact decimal string.
    start = Decimal(str(origin_s)) + Decimal(str(start_s))
    end = Decimal(str(origin_s)) + Decimal(str(end_s))
    if not start.is_finite() or not end.is_finite() or end <= start:
        raise ValueError('Invalid calibrated latency interval')
    alarms = [r for r in receipts if r.get('valid') and r.get('kind') == 'alarm']
    by_id = {}
    for row in alarms:
        if row['event_id'] in by_id:
            raise ValueError('Duplicate alarm receipt')
        at = datetime.fromisoformat(row['received_at_utc'])
        if at.tzinfo is None:
            raise ValueError('Receipt timestamp lacks UTC offset')
        by_id[row['event_id']] = at.timestamp()
    observations, outside, seen = [], 0, set()
    for event in events:
        if event['event_id'] in seen:
            raise ValueError('Duplicate actual onset identity')
        seen.add(event['event_id'])
        onset, uncertainty = event['onset_epoch_s'], event['uncertainty_s'] + resolution_s
        if not math.isfinite(onset) or not math.isfinite(uncertainty) or uncertainty < 0:
            raise ValueError('Invalid calibrated onset or uncertainty')
        if not start <= Decimal(str(onset)) < end:
            outside += 1
            continue
        if event['event_id'] not in by_id:
            raise ValueError('Onset lacks an alarm receipt')
        delay = by_id[event['event_id']] - onset
        if delay < -uncertainty:
            raise ValueError('Receipt precedes actual onset beyond clock uncertainty')
        observations.append(dict(event_id=event['event_id'], transition=event['transition'],
            onset_epoch_s=onset, received_epoch_s=by_id[event['event_id']], latency_ms=delay * 1000,
            uncertainty_ms=uncertainty * 1000, lower_ms=(delay - uncertainty) * 1000,
            upper_ms=(delay + uncertainty) * 1000))
    return dict(observations=observations, latency_ms=describe(r['latency_ms'] for r in observations),
        lower_bound_ms=describe(r['lower_ms'] for r in observations),
        upper_bound_ms=describe(r['upper_ms'] for r in observations),
        max_uncertainty_ms=max((r['uncertainty_ms'] for r in observations), default=None),
        events_outside_primary_interval=outside)


def reliability(records, receipts, lines, session_id):
    """All-session accounting; distinct physical samples are not receipt identities."""
    sessions, _ = parse_device_log(lines)
    received, invalid, _ = parse_receipts(json.dumps(r) for r in receipts)
    if set(sessions) != {session_id} or set(received) - {session_id}:
        raise ValueError('Mixed device sessions in reliability evidence')
    reconciled = reconcile(sessions, received)[session_id]
    attempts = sessions[session_id]['attempted']
    returned = {int(r['seq']) for r in fields(lines, 'M07 publish_result=call_returned ')
                if r['session_id'] == session_id}
    delivered = set(received.get(session_id, []))
    samples = [r for r in records if r['record_type'] == 'M10_SAMPLE']
    valid_samples = [r for r in samples if r['valid'] is True and all(
        type(r.get(k)) in (int, float) and math.isfinite(r[k]) for k in ('real_temp_c', 'real_pressure_pa'))]
    events = {r['event_id'] for r in records if r['record_type'] == 'M10_EVENT'}
    messages = [r for r in receipts if r.get('valid') and 'event' not in r]
    alarms = Counter(r['event_id'] for r in messages if r['kind'] == 'alarm')
    kinds = Counter(r['kind'] for r in messages)
    heap = [int(r['free_heap_bytes']) for r in fields(lines, 'elapsed_s=') + fields(lines, 'M08 diag ')]
    diagnostics = fields(lines, 'M08 diag ')
    if not heap or min(heap) <= 0 or not diagnostics:
        raise ValueError('Missing or nonpositive sampled heap/diagnostic evidence')
    boots = fields(lines, 'M08 boot ')
    drops = fields(lines, 'M16 event=dropped ')
    missing, extra = sorted(events - set(alarms)), sorted(set(alarms) - events)
    duplicate_events = sum(n - 1 for n in alarms.values())
    slot_rows = fields(lines, 'M16 slot=')
    return dict(real_sensor_samples=len(samples), valid_real_sensor_samples=len(valid_samples),
        invalid_real_sensor_samples=len(samples) - len(valid_samples),
        genuine_publish_attempts=len(attempts), sent_genuine_messages=len(returned & attempts),
        publish_failures_logged=len(sessions[session_id]['failed']), delivered_unique_messages=len(delivered & attempts),
        delivery_rate_percent=100 * len(delivered & returned & attempts) / len(returned & attempts) if returned & attempts else None,
        telemetry_receipts=kinds['telemetry'], alarm_receipts=kinds['alarm'],
        reading_bearing_delivered_messages=len(delivered & attempts), distinct_delivered_sensor_samples=None,
        invalid_receipts=invalid, failed_on_device=len(reconciled['failed_on_device']),
        lost_after_send=len(reconciled['lost_after_send']), unexpected_receipts=len(reconciled['unexpected']),
        duplicate_message_ids=len(reconciled['duplicates']), actual_events=len(events),
        events_missing=len(missing), unexpected_event_ids=len(extra), duplicate_event_receipts=duplicate_events,
        event_bijection_verified=not missing and not extra and not duplicate_events,
        explicit_queue_drops=len(drops), merged_event_counter=None,
        missed_slots=sum(int(r['count']) for r in fields(lines, 'M16 slots_missed ')),
        stale_telemetry_slots=sum(r['content'] == 'last_valid_telemetry' for r in slot_rows),
        reconnect_successes=max(int(r['reconnect_count']) for r in
            diagnostics + fields(lines, 'M08 reconnect=ok ')),
        reconnect_attempts_logged=len(fields(lines, 'M18 reconnect_start ')),
        disconnected_diagnostic_samples=sum(r['connected'] != '1' for r in diagnostics),
        workload_startups=sum(r['record_type'] == 'M10_READY' for r in records),
        runtime_restarts_detected=max(0, sum(r['record_type'] == 'M10_READY' for r in records) - 1),
        reset_cause_observations=[r['reset_cause'] for r in boots] if boots else None,
        watchdog_boot_flags=[int(r['watchdog_reset']) for r in boots] if boots else None,
        tracebacks_logged=sum(line.startswith('Traceback ') for line in lines), independent_crash_counter=None,
        min_sampled_free_heap_bytes=min(heap), heap_samples=len(heap),
        capture_completed='M09 capture_complete=true' in lines,
        config_restored='M09 restored_config=true led_commanded=off' in lines)


def paired(records):
    blocks, result = {}, []
    for row in records:
        blocks.setdefault(row['block_id'], []).append(row)
    for block_id, block in sorted(blocks.items()):
        if Counter(r['mode'] for r in block) != Counter(('B0', 'D1', 'D2', 'D3')):
            raise ValueError('Paired block needs exactly one recording of each mode')
        if len({(r['schedule_sha256'], r['split'], r['bandwidth']['start_s'], r['bandwidth']['end_s'],
                 r['bandwidth']['duration_s'], r['bandwidth']['byte_layer']) for r in block}) != 1:
            raise ValueError('Matched baseline differs in schedule, split or interval')
        baseline = next(r for r in block if r['mode'] == 'B0')
        reference = baseline['bandwidth']['primary']['ipv4_bytes']
        if reference <= 0:
            raise ValueError('Matched B0 byte denominator must be positive')
        for row in sorted(block, key=lambda r: r['mode']):
            value = row['bandwidth']['primary']['ipv4_bytes']
            result.append(dict(block_id=block_id, mode=row['mode'], assignment_id=row['assignment_id'],
                baseline_assignment_id=baseline['assignment_id'], baseline_bytes=reference,
                mode_bytes=value, overhead_bytes=value - reference,
                overhead_percent=100 * (value - reference) / reference))
    return result


def aggregate(records, pairs):
    result = {}
    for mode in ('B0', 'D1', 'D2', 'D3'):
        selected = [r for r in records if r['mode'] == mode]
        matched = [r for r in pairs if r['mode'] == mode]
        observations = [v for r in selected for v in r['latency']['observations']]
        baseline = sum(r['baseline_bytes'] for r in matched)
        additive = ('real_sensor_samples', 'valid_real_sensor_samples', 'invalid_real_sensor_samples',
            'genuine_publish_attempts', 'sent_genuine_messages', 'publish_failures_logged',
            'delivered_unique_messages', 'reading_bearing_delivered_messages', 'telemetry_receipts', 'alarm_receipts',
            'invalid_receipts', 'failed_on_device', 'lost_after_send', 'unexpected_receipts', 'duplicate_message_ids',
            'actual_events', 'events_missing', 'unexpected_event_ids', 'duplicate_event_receipts',
            'explicit_queue_drops', 'missed_slots', 'stale_telemetry_slots', 'reconnect_successes',
            'reconnect_attempts_logged', 'disconnected_diagnostic_samples', 'runtime_restarts_detected', 'tracebacks_logged')
        totals = {key: sum(r['reliability'][key] for r in selected) for key in additive}
        totals.update(distinct_delivered_sensor_samples=None, merged_event_counter=None, independent_crash_counter=None,
            event_bijection_verified=all(r['reliability']['event_bijection_verified'] for r in selected),
            continuous_ticks_verified=all(r['continuous_ticks_verified'] for r in selected),
            reset_cause_observations=[r['reliability']['reset_cause_observations'] for r in selected],
            delivery_rate_percent=100 * totals['delivered_unique_messages'] / totals['sent_genuine_messages']
                if totals['sent_genuine_messages'] else None)
        result[mode] = dict(sessions=len(selected), paired_blocks=len(matched),
            primary_ipv4_bytes=describe(r['bandwidth']['primary']['ipv4_bytes'] for r in selected),
            whole_capture_ipv4_bytes=describe(r['bandwidth']['whole_capture']['ipv4_bytes'] for r in selected),
            paired_overhead_percent=describe(r['overhead_percent'] for r in matched),
            ratio_of_totals_overhead_percent=100 * sum(r['overhead_bytes'] for r in matched) / baseline if baseline else None,
            event_latency_ms=describe(v['latency_ms'] for v in observations),
            event_latency_lower_bound_ms=describe(v['lower_ms'] for v in observations),
            event_latency_upper_bound_ms=describe(v['upper_ms'] for v in observations),
            max_clock_uncertainty_ms=max((v['uncertainty_ms'] for v in observations), default=None),
            session_latency_medians_ms=describe(r['latency']['latency_ms']['median'] for r in selected),
            session_minimum_free_heap_bytes=describe(r['reliability']['min_sampled_free_heap_bytes'] for r in selected),
            reliability=totals)
    return result

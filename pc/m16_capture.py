"""Private M16 stress capture audit; normal M11 acceptance is unchanged.

Only payload-free SYN/RST refusals or SYN-only attempts matched to measured device
timeouts inside the broker outage may lack TLS. Data-bearing flows require TLS 1.3.
"""
import csv
import hashlib
import json
from pathlib import Path
import tempfile

from capture_tools import CaptureConfig, CaptureError, isolated_environment, run_tool, tool_path
from extract_metadata import COLUMNS, READ_FIELDS, field_rows, normalize, tls_quality, tcp_gap_quality


def classify_flows(raw, tls, down_epoch, up_epoch, timeout_windows=()):
    """Separate TLS connections from evidenced outage refusals or bounded timeouts."""
    grouped = {}
    for row in raw:
        grouped.setdefault(row['tcp.stream'], []).append(row)
    complete, refused, timed_out, used_windows = [], [], [], set()
    for number, (stream, packets) in enumerate(grouped.items(), 1):
        flow_id = 'flow_' + str(number).zfill(4)
        evidence = tls['streams'].get(stream, {})
        if evidence and all(evidence.values()):
            complete.append(flow_id)
            continue
        flags = [int(row['tcp.flags'], 0) for row in packets]
        syn = next((row for row in packets if int(row['tcp.flags'], 0) & 0x12 == 0x02), None)
        reverse_reset = syn is not None and any(
            int(row['tcp.flags'], 0) & 0x04
            and row['ip.src'] == syn['ip.dst'] and row['ip.dst'] == syn['ip.src']
            and row['tcp.srcport'] == syn['tcp.dstport'] and row['tcp.dstport'] == syn['tcp.srcport']
            for row in packets)
        if any(int(row['tcp.len']) for row in packets):
            raise CaptureError('Data-bearing flow {} did not complete TLS 1.3; inspect device reconnect errors'.format(flow_id))
        if (syn is None
                or any(value & 0x12 == 0x12 for value in flags)
                or any(not down_epoch <= float(row['frame.time_epoch']) <= up_epoch for row in packets)):
            raise CaptureError('Incomplete connection is not a payload-free attempt wholly inside the broker outage')
        if reverse_reset:
            refused.append(flow_id)
            continue
        syn_only = all(int(row['tcp.flags'], 0) & 0x3f == 0x02
                       and all(row[key] == syn[key] for key in ('ip.src', 'ip.dst', 'tcp.srcport', 'tcp.dstport'))
                       for row in packets)
        match = next((index for index, window in enumerate(timeout_windows)
                      if index not in used_windows and syn_only
                      and all(window['start_epoch_s'] <= float(row['frame.time_epoch']) <= window['end_epoch_s']
                              for row in packets)), None)
        if match is None:
            raise CaptureError('SYN-only flow has no unique, bounded device ETIMEDOUT attempt')
        used_windows.add(match)
        timed_out.append(dict(flow_id=flow_id, timeout_slot=timeout_windows[match]['slot']))
    if len(complete) < 2 or not (refused or timed_out) or tls['decoded_mqtt_packets']:
        raise CaptureError('Need initial/recovered TLS 1.3 flows, evidenced failed attempts and no decoded MQTT')
    return {'complete_tls_flows': complete, 'outage_refused_flows': refused,
            'outage_timeout_flows': timed_out}


def assess(folder, timeout_windows=()):
    """Re-read original packets, enforce lifecycle/quality and save private metadata."""
    folder = Path(folder)
    private, pcaps = folder / 'events_private', folder / 'pcaps'
    private.mkdir(exist_ok=True)
    pcaps.mkdir(exist_ok=True)
    table = private / 'm16-packets.csv'
    table.unlink(missing_ok=True)
    report = dict(ok=False, errors=[], policy='m16-outage-refusal-or-measured-timeout-v2',
                  analyzer_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    try:
        actions = [json.loads(line) for line in (private / 'm16-host-actions.jsonl').read_text().splitlines()]
        if [row['action'] for row in actions] != ['broker_down', 'broker_up']:
            raise CaptureError('Require exactly one confirmed broker outage and restart')
        down, up = [row['epoch_s'] for row in actions]
        if not down < up:
            raise CaptureError('Broker action clocks do not increase')
        lifecycle = json.loads((pcaps / 'capture-lifecycle.json').read_text())
        expected = dict(state='closed', forced_stop=False, returncode=0,
                        stop_requested=True, ready_observed=True, recording_complete=True, packets_dropped=0)
        if any(lifecycle.get(key) != value for key, value in expected.items()):
            raise CaptureError('Capture was incomplete, forced, missing readiness or dropped packets')
        config = CaptureConfig(**lifecycle['config'])
        config.validate(require_interface=False)
        capture = pcaps / 'traffic.pcapng'
        report['capture_sha256'] = hashlib.sha256(capture.read_bytes()).hexdigest()
        tool = tool_path('tshark', config.wireshark_dir)
        report['tshark_version'] = run_tool([tool, '-v']).splitlines()[0]
        with tempfile.TemporaryDirectory(prefix='m16-capture-') as temporary:
            env = isolated_environment(temporary)
            sanitized = Path(temporary) / 'no-secrets.pcapng'
            run_tool([tool_path('editcap', config.wireshark_dir), '--discard-all-secrets',
                      str(capture), str(sanitized)], env)
            total = len(field_rows(tool, sanitized, config, ('frame.number',), env, 'frame'))
            raw = field_rows(tool, sanitized, config, READ_FIELDS, env)
            packets, quality = normalize(raw, config)
            if not packets or total != len(packets) or lifecycle.get('packets_captured') != total:
                raise CaptureError('Empty capture, off-flow traffic or inconsistent packet count')
            if quality['truncated_frames'] or quality['fragmented_packets']:
                raise CaptureError('Truncated or fragmented capture')
            if quality['missing_segments']:
                review = tcp_gap_quality(tool, sanitized, config, env)
                report['tcp_gap_review'] = review
                if not review['ok']:
                    raise CaptureError('Unexplained TCP byte gaps')
            tls = tls_quality(tool, sanitized, config, env)
            report.update(classify_flows(raw, tls, down, up, timeout_windows))
            report.update(quality, selected_frames=total, packets_dropped=0,
                          analysis_secrets_discarded=True, tls=tls)
        with table.open('w', encoding='utf-8', newline='') as output:
            writer = csv.DictWriter(output, fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerows(packets)
        report.update(ok=True, metadata_sha256=hashlib.sha256(table.read_bytes()).hexdigest())
    except (OSError, ValueError, KeyError, TypeError, CaptureError) as error:
        report['errors'].append(str(error))
        table.unlink(missing_ok=True)
    (pcaps / 'm16-stress-quality.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return report

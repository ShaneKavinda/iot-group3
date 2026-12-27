"""M11 PCAP-to-whitelisted-metadata boundary; no private application inputs."""
import argparse
import csv
from decimal import Decimal, InvalidOperation
import hashlib
import io
import json
from pathlib import Path
import tempfile
import re

from capture_tools import CaptureConfig, CaptureError, ROOT, isolated_environment, run_tool, tool_path

COLUMNS = ('timestamp_s', 'flow_id', 'direction', 'ip_length_bytes',
           'tcp_payload_bytes', 'tcp_flags', 'retransmission')
READ_FIELDS = ('frame.time_epoch', 'ip.src', 'ip.dst', 'tcp.srcport', 'tcp.dstport',
               'tcp.stream', 'ip.len', 'tcp.len', 'tcp.flags', 'frame.cap_len', 'frame.len',
               'tcp.analysis.retransmission', 'tcp.analysis.fast_retransmission',
               'tcp.analysis.spurious_retransmission', 'tcp.analysis.lost_segment',
               'ip.flags.mf', 'ip.frag_offset')
TLS_FIELDS = ('tcp.stream', 'tcp.flags', 'tls.handshake.type',
              'tls.handshake.extensions.supported_version', 'tls.record.content_type', 'tls.record.opaque_type')
GAP_FIELDS = ('tcp.stream', 'tcp.stream.client.contiguity_count',
              'tcp.stream.server.contiguity_count', 'tcp.analysis.ack_lost_segment',
              'tcp.analysis.spurious_retransmission')
GAP_POLICY = 'wireshark-contiguity-and-unseen-ack-v1'


def field_rows(tool, capture, config, fields, env, display_filter=None):
    if not fields or not set(fields) <= set(READ_FIELDS + TLS_FIELDS + GAP_FIELDS + ('frame.number',)):
        raise CaptureError('Unknown or forbidden TShark export field')
    command = [tool, '-n', '-2', '-o', 'tls.keylog_file:', '-o', 'tcp.analyze_sequence_numbers:TRUE',
               '-d', f'tcp.port=={config.broker_port},tls', '-r', str(capture),
               '-Y', config.display_filter() if display_filter is None else display_filter,
               '-T', 'fields', '-E', 'header=y', '-E', 'quote=d', '-E', 'occurrence=a']
    for field in fields:
        command.extend(['-e', field])
    output = run_tool(command, env)
    reader = csv.DictReader(io.StringIO(output), delimiter='\t')
    if reader.fieldnames != list(fields):
        raise CaptureError('Unexpected TShark field schema')
    rows = list(reader)
    if any(set(row) != set(fields) or any(value is None for value in row.values()) for row in rows):
        raise CaptureError('Malformed or multi-layer TShark field row')
    return rows


def normalize(rows, config):
    packets, flows = [], {}
    counts = {'truncated_frames': 0, 'missing_segments': 0, 'fragmented_packets': 0, 'retransmitted_packets': 0}
    origin, previous = None, None
    for row in rows:
        if set(row) != set(READ_FIELDS):
            raise CaptureError('Unknown or missing raw metadata column')
        forward = (row['ip.src'] == config.pico_ip and row['ip.dst'] == config.broker_ip
                   and row['tcp.dstport'] == str(config.broker_port))
        reverse = (row['ip.src'] == config.broker_ip and row['ip.dst'] == config.pico_ip
                   and row['tcp.srcport'] == str(config.broker_port))
        if not (forward or reverse) or not row['tcp.stream'].isdigit():
            raise CaptureError('Row is outside the selected IPv4 TCP flow')
        try:
            timestamp = Decimal(row['frame.time_epoch'])
            length, payload = int(row['ip.len']), int(row['tcp.len'])
            flags = int(row['tcp.flags'], 0)
            stored, wire = int(row['frame.cap_len']), int(row['frame.len'])
            fragment_offset = int(row['ip.frag_offset'] or '0')
        except (ValueError, InvalidOperation) as error:
            raise CaptureError('Invalid numeric packet metadata') from error
        if (not timestamp.is_finite() or timestamp < 0 or (previous is not None and timestamp < previous)
                or not 40 <= length <= 65535 or not 0 <= payload <= length - 40
                or not 0 <= flags <= 65535 or not 0 <= stored <= wire):
            raise CaptureError('Invalid lengths, flags, or nonmonotonic capture timestamps')
        if origin is None:
            origin = timestamp
        previous = timestamp
        counts['truncated_frames'] += stored < wire
        counts['missing_segments'] += bool(row['tcp.analysis.lost_segment'])
        counts['fragmented_packets'] += row['ip.flags.mf'] == '1' or fragment_offset > 0
        retransmission = any(row[key] for key in ('tcp.analysis.retransmission',
                            'tcp.analysis.fast_retransmission', 'tcp.analysis.spurious_retransmission'))
        counts['retransmitted_packets'] += retransmission
        stream = row['tcp.stream']
        if stream not in flows:
            flows[stream] = 'flow_' + str(len(flows) + 1).zfill(4)
        packets.append(dict(zip(COLUMNS, (format(timestamp - origin, '.9f'), flows[stream],
                            'pico_to_broker' if forward else 'broker_to_pico',
                            length, payload, flags, int(retransmission)))))
    return packets, dict(counts, flow_count=len(flows), reconnect_flows=max(0, len(flows) - 1),
                         capture_epoch_origin_s=str(origin) if origin is not None else None)


def tls_quality(tool, capture, config, env):
    rows = field_rows(tool, capture, config, TLS_FIELDS, env)
    flows = {}
    for row in rows:
        flow = flows.setdefault(row['tcp.stream'], {'syn': False, 'syn_ack': False,
            'client_hello': False, 'server_hello_tls13': False, 'encrypted_record_packets': 0})
        flags = int(row['tcp.flags'], 0)
        flow['syn'] |= flags & 0x12 == 0x02
        flow['syn_ack'] |= flags & 0x12 == 0x12
        hello = row['tls.handshake.type'].split(',')
        flow['client_hello'] |= '1' in hello
        flow['server_hello_tls13'] |= ('2' in hello
            and '0x0304' in row['tls.handshake.extensions.supported_version'].split(','))
        flow['encrypted_record_packets'] += ('23' in row['tls.record.content_type'].split(',')
                                     or '23' in row['tls.record.opaque_type'].split(','))
    mqtt = field_rows(tool, capture, config, ('frame.number',), env,
                     '(' + config.display_filter() + ') && mqtt')
    ok = bool(flows) and not mqtt and all(all(data.values()) for data in flows.values())
    return {'ok': ok, 'protocol_policy': 'TLS 1.3', 'streams': flows,
            'decoded_mqtt_packets': len(mqtt)}


def tcp_gap_quality(tool, capture, config, env):
    """Review final byte coverage using Wireshark 4.6+ private analysis fields."""
    rows = field_rows(tool, capture, config, GAP_FIELDS, env)
    streams, acked_unseen, spurious = {}, 0, 0
    for row in rows:
        if set(row) != set(GAP_FIELDS) or not row['tcp.stream'].isdigit():
            raise CaptureError('Malformed TCP gap-review row')
        stream = streams.setdefault(row['tcp.stream'], {})
        for field, key in zip(GAP_FIELDS[1:3], ('client_contiguity_count', 'server_contiguity_count')):
            value = row[field]
            if not isinstance(value, str) or not value.isdigit():
                raise CaptureError('Missing TCP stream contiguity evidence; Wireshark 4.6+ required')
            stream[key] = int(value)
        acked_unseen += bool(row['tcp.analysis.ack_lost_segment'])
        spurious += bool(row['tcp.analysis.spurious_retransmission'])
    # The two-pass dissector supplies final stream coverage. Keep the upstream
    # loss flags and every retransmission; only fully covered gaps are explained.
    ok = bool(streams) and not acked_unseen and not spurious and all(
        row['client_contiguity_count'] == row['server_contiguity_count'] == 1
        for row in streams.values())
    return {'ok': ok, 'policy': GAP_POLICY, 'acked_unseen_segments': acked_unseen,
            'spurious_retransmissions': spurious,
            'streams': {'flow_' + str(index).zfill(4): value
                        for index, value in enumerate(streams.values(), 1)},
            'scope': 'Observed TCP byte coverage; original lost transmissions are not reconstructed'}


def extract(capture, output, config, lifecycle=None):
    capture, output = Path(capture).resolve(), Path(output).resolve()
    private, metadata = output / 'pcaps', output / 'metadata_only'
    private.mkdir(parents=True, exist_ok=True)
    metadata.mkdir(exist_ok=True)
    (output / 'events_private').mkdir(exist_ok=True)
    csv_path = metadata / 'packets.csv'
    if capture == csv_path.resolve():
        raise CaptureError('Input capture cannot also be the output metadata CSV')
    csv_path.unlink(missing_ok=True)  # Derived features must not survive a failed re-audit.
    if lifecycle is not None and not isinstance(lifecycle, dict):
        lifecycle = {'state': 'invalid', 'error': 'Lifecycle must be a JSON object'}
    report = {'ok': False, 'errors': [], 'byte_layer': 'IPv4 total length',
              'tcp_gap_policy': GAP_POLICY,
              'analyzer_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              'capture_file': str(capture), 'schema': list(COLUMNS),
              'config': {'pico_ip': config.pico_ip, 'broker_ip': config.broker_ip,
                         'broker_port': config.broker_port},
              'packets_dropped': None if lifecycle is None else lifecycle.get('packets_dropped'),
              'lifecycle': lifecycle}
    try:
        config.validate(require_interface=False)
        digest = hashlib.sha256()
        with capture.open('rb') as source:
            for block in iter(lambda: source.read(1048576), b''):
                digest.update(block)
        report['capture_sha256'] = digest.hexdigest()
        tool = tool_path('tshark', config.wireshark_dir)
        report['tshark_version'] = run_tool([tool, '-v']).splitlines()[0]
        with tempfile.TemporaryDirectory(prefix='m11-analysis-') as temporary:
            env = isolated_environment(temporary)
            # Embedded pcapng secrets and personal keylog preferences must never
            # cause decryption, even for an externally supplied offline capture.
            sanitized = Path(temporary) / 'no-secrets.pcapng'
            run_tool([tool_path('editcap', config.wireshark_dir), '--discard-all-secrets',
                      str(capture), str(sanitized)], env)
            report['analysis_secrets_discarded'] = True
            total = len(field_rows(tool, sanitized, config, ('frame.number',), env, 'frame'))
            raw = field_rows(tool, sanitized, config, READ_FIELDS, env)
            if not raw:
                raise CaptureError('Zero matching Pico/broker packets; check interface and addresses')
            packets, quality = normalize(raw, config)
            report.update(quality, captured_frames=total, selected_frames=len(packets),
                          excluded_frames=total - len(packets), tls=tls_quality(tool, sanitized, config, env))
            report['unexplained_tcp_gaps'] = report['missing_segments']
            if report['missing_segments']:
                report['tcp_gap_review'] = tcp_gap_quality(tool, sanitized, config, env)
                if report['tcp_gap_review']['ok']:
                    report['unexplained_tcp_gaps'] = 0
        errors = report['errors']
        if not report['tls']['ok']:
            errors.append('Incomplete TCP/TLS 1.3 flow, no encrypted records, or decoded MQTT')
        if any(report[key] for key in ('truncated_frames', 'unexplained_tcp_gaps', 'fragmented_packets')):
            errors.append('Truncation, unexplained TCP gaps, or unsupported IPv4 fragmentation')
        if report['excluded_frames']:
            errors.append('Raw capture contains off-flow traffic; filtered rows are not released')
        if (lifecycle is None or lifecycle.get('state') != 'closed'
                or lifecycle.get('forced_stop') is not False or lifecycle.get('returncode') != 0
                or lifecycle.get('stop_requested') is not True or lifecycle.get('ready_observed') is not True
                or lifecycle.get('recording_complete') is not True):
            errors.append('Missing or unsuccessful capture lifecycle; closure/readiness is unverified')
        if report['packets_dropped'] is None:
            errors.append('Capture drop statistics are unknown')
        elif report['packets_dropped']:
            errors.append('Capture tool reported dropped packets')
        if lifecycle is not None and lifecycle.get('packets_captured') != total:
            errors.append('Capture packet count differs from the closed file')
        if not errors:
            with csv_path.open('w', encoding='utf-8', newline='') as destination:
                writer = csv.DictWriter(destination, fieldnames=COLUMNS)
                writer.writeheader()
                writer.writerows(packets)
            read_metadata(csv_path)
            report.update(ok=True, metadata_sha256=hashlib.sha256(csv_path.read_bytes()).hexdigest())
    except (CaptureError, OSError, ValueError, KeyError) as error:
        report['errors'].append(str(error))
    if not report['ok']:
        csv_path.unlink(missing_ok=True)
    schema = {'columns': list(COLUMNS), 'time_origin': 'first selected packet',
              'time_unit': 'seconds', 'length_unit': 'bytes', 'byte_layer': 'IPv4',
              'keep_ack_only_packets': True, 'keep_retransmissions': True}
    (metadata / 'schema.json').write_text(json.dumps(schema, indent=2), encoding='utf-8')
    (private / 'quality-report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return report


def read_metadata(path):
    with Path(path).open(encoding='utf-8', newline='') as source:
        reader = csv.DictReader(source)
        if reader.fieldnames != list(COLUMNS):
            raise CaptureError('Unknown, missing, or forbidden attacker feature column')
        result, previous = [], Decimal(0)
        for row in reader:
            if set(row) != set(COLUMNS) or any(value is None for value in row.values()):
                raise CaptureError('Malformed metadata CSV row')
            try:
                timestamp = Decimal(row['timestamp_s'])
                length, payload = int(row['ip_length_bytes']), int(row['tcp_payload_bytes'])
                flags, retransmission = int(row['tcp_flags']), int(row['retransmission'])
            except (ValueError, InvalidOperation) as error:
                raise CaptureError('Non-numeric metadata CSV value') from error
            if (not timestamp.is_finite() or timestamp < previous
                    or not 40 <= length <= 65535 or not 0 <= payload <= length - 40
                    or not 0 <= flags <= 65535 or retransmission not in (0, 1)
                    or row['direction'] not in ('pico_to_broker', 'broker_to_pico')
                    or re.fullmatch(r'flow_\d{4,}', row['flow_id']) is None):
                raise CaptureError('Invalid metadata CSV value')
            previous = timestamp
            result.append(row)
        if not result:
            raise CaptureError('Metadata CSV contains no packets')
        return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--capture', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--pico-ip', required=True)
    parser.add_argument('--broker-ip', required=True)
    parser.add_argument('--broker-port', type=int, default=8883)
    parser.add_argument('--wireshark-dir', default='')
    parser.add_argument('--lifecycle', type=Path)
    args = parser.parse_args(argv)
    output = args.output.resolve()
    if not output.is_relative_to((ROOT / 'data').resolve()):
        parser.error('Write private capture evidence and metadata under data/')
    lifecycle_path = args.lifecycle or args.capture.parent / 'capture-lifecycle.json'
    try:
        try:
            lifecycle = json.loads(lifecycle_path.read_text(encoding='utf-8')) if lifecycle_path.is_file() else None
        except (OSError, ValueError):
            lifecycle = {'state': 'invalid', 'error': 'Unreadable or malformed lifecycle JSON'}
        config = CaptureConfig('', args.pico_ip, args.broker_ip, args.broker_port, args.wireshark_dir)
        report = extract(args.capture, output, config, lifecycle)
    except (OSError, ValueError, CaptureError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())

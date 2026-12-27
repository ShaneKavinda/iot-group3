"""M12 metadata-only windows. Private labels are handled by label_windows.py."""
import argparse
import csv
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path
import statistics

from extract_metadata import read_metadata
from capture_tools import CaptureError

ROOT = Path(__file__).resolve().parents[1]
DIRECTIONS = ('pico_to_broker', 'broker_to_pico')
STATISTICS = ('packet_count', 'ip_bytes', 'tcp_payload_bytes', 'ip_length_mean_bytes',
              'ip_length_std_bytes', 'ip_length_max_bytes', 'interarrival_mean_s',
              'interarrival_std_s', 'burst_count', 'burst_max_packets')
FEATURE_COLUMNS = tuple(f'{direction}_{name}' for direction in DIRECTIONS for name in STATISTICS)
WINDOW_COLUMNS = ('window_id', *FEATURE_COLUMNS)


def load_protocol(path):
    protocol = json.loads(Path(path).read_text(encoding='utf-8'))
    expected = json.loads((ROOT / 'experiments/phase2_protocol.json').read_text(encoding='utf-8'))
    if not isinstance(protocol, dict) or set(protocol) != set(expected):
        raise ValueError('Unknown or missing protocol fields')
    # Changes to analysis rules require an explicit code/protocol revision.
    adjustable = {'revision', 'status', 'split_counts'}
    if any(type(protocol[key]) is not type(value) or protocol[key] != value
           for key, value in expected.items() if key not in adjustable):
        raise ValueError('Unsupported protocol rules; revise implementation before collection')
    if (not isinstance(protocol['revision'], str) or not protocol['revision']
            or protocol['status'] not in ('provisional_pending_two_pilots', 'frozen_after_pilots')
            or not isinstance(protocol['split_counts'], dict)
            or set(protocol['split_counts']) != {'pilot', 'train', 'validation', 'test'}
            or any(type(v) is not int or v < expected['split_counts'][k]
                   for k, v in protocol['split_counts'].items())):
        raise ValueError('Invalid protocol revision, status, or independent-session counts')
    return protocol


def feature_schema(protocol):
    schema = {'columns': list(FEATURE_COLUMNS), 'join_columns': ['window_id'],
              'window_s': protocol['window_s'], 'burst_gap_s': protocol['burst_gap_s'],
              'anchor': protocol['anchor'], 'warmup_s': protocol['warmup_s'],
              'analysis_s': protocol['analysis_s'],
              'std_convention': 'population', 'byte_layer': 'IPv4 total length',
              'gap_policy': 'within_direction_and_window', 'burst_size_unit': 'packets',
              'empty_policy': protocol['empty_policy'],
              'keep_ack_only_packets': True, 'keep_retransmissions': True}
    encoded = json.dumps(schema, sort_keys=True, separators=(',', ':')).encode()
    return dict(schema, sha256=hashlib.sha256(encoded).hexdigest())


def summarize(packets, burst_gap):
    lengths = [int(row['ip_length_bytes']) for row in packets]
    times = [Decimal(row['timestamp_s']) for row in packets]
    gaps = [b - a for a, b in zip(times, times[1:])]
    bursts = []
    for index in range(len(packets)):
        if index == 0 or gaps[index - 1] > burst_gap:
            bursts.append(1)
        else:
            bursts[-1] += 1
    return dict(zip(STATISTICS, (
        len(packets), sum(lengths), sum(int(row['tcp_payload_bytes']) for row in packets),
        statistics.mean(lengths) if lengths else None,
        statistics.pstdev(lengths) if lengths else None,
        max(lengths) if lengths else None,
        float(statistics.mean(gaps)) if gaps else None,
        float(statistics.pstdev(gaps)) if gaps else None,
        len(bursts), max(bursts, default=0))))


def make_windows(packets, protocol):
    width = Decimal(str(protocol['window_s']))
    duration = Decimal(str(protocol['analysis_s']))
    if not packets or Decimal(packets[0]['timestamp_s']) != 0:
        raise ValueError('Metadata must start at the first selected packet (t=0)')
    first = packets[0]
    if first['direction'] != 'pico_to_broker' or int(first['tcp_flags']) & 0x12 != 0x02:
        raise ValueError('First selected packet must be the observable Pico SYN')
    start = Decimal(first['timestamp_s']) + Decimal(str(protocol['warmup_s']))
    end = start + duration
    if Decimal(packets[-1]['timestamp_s']) < end:
        raise ValueError('Packet evidence does not span the complete analysis interval')
    if len({row['flow_id'] for row in packets}) != 1:
        raise ValueError('Reconnect/multiple flows require exclusion from primary M12 dataset')
    buckets = [{direction: [] for direction in DIRECTIONS} for _ in range(int(duration / width))]
    for row in packets:
        timestamp = Decimal(row['timestamp_s'])
        if start <= timestamp < end:
            buckets[int((timestamp - start) // width)][row['direction']].append(row)
    windows = []
    for index, bucket in enumerate(buckets):
        result = {'window_id': index}
        for direction in DIRECTIONS:
            stats = summarize(bucket[direction], Decimal(str(protocol['burst_gap_s'])))
            result.update({f'{direction}_{key}': value for key, value in stats.items()})
        windows.append(result)
    return windows, start


def write_features(path, windows):
    with Path(path).open('x', encoding='utf-8', newline='') as destination:
        writer = csv.DictWriter(destination, fieldnames=WINDOW_COLUMNS)
        writer.writeheader()
        writer.writerows(windows)


def read_features(path):
    """Return only numeric model columns, dropping join identifiers explicitly."""
    values = []
    with Path(path).open(encoding='utf-8', newline='') as source:
        reader = csv.DictReader(source)
        if reader.fieldnames != list(WINDOW_COLUMNS):
            raise ValueError('Unknown, missing, or forbidden window feature column')
        for index, row in enumerate(reader):
            if (set(row) != set(WINDOW_COLUMNS) or row['window_id'] != str(index)
                    or any(value is None for value in row.values())):
                raise ValueError('Malformed window row or nonconsecutive join identifier')
            numeric = []
            for key in FEATURE_COLUMNS:
                value = None if row[key] == '' else float(row[key])
                if value is not None and (not math.isfinite(value) or value < 0):
                    raise ValueError('Invalid numeric window feature')
                if value is None and not any(part in key for part in ('_mean_', '_std_', '_max_bytes')):
                    raise ValueError('Only undefined statistics may be missing')
                numeric.append(value)
            values.append(numeric)
    if not values:
        raise ValueError('Empty feature table')
    return values


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--packets', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True, help='New directory for unlabeled features')
    parser.add_argument('--protocol', type=Path, default=ROOT / 'experiments/phase2_protocol.json')
    args = parser.parse_args(argv)
    try:
        protocol = load_protocol(args.protocol)
        windows, _ = make_windows(read_metadata(args.packets), protocol)
        args.output.mkdir(parents=True, exist_ok=False)
        write_features(args.output / 'windows.csv', windows)
        (args.output / 'feature-schema.json').write_text(
            json.dumps(feature_schema(protocol), indent=2), encoding='utf-8')
    except (OSError, ValueError, CaptureError) as error:
        parser.exit(1, f'{error}\n')
    print(f'Wrote {len(windows)} unlabeled windows; no dataset acceptance is implied.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

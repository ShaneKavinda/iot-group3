"""Rebuild real-sensor demo diagnostics without changing capture acceptance."""
import argparse
import csv
import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
import tempfile

from capture_tools import CaptureConfig, isolated_environment, tool_path, run_tool
from extract_metadata import extract, field_rows, normalize, READ_FIELDS
from live_alarm_inference import FrozenAlarmModels
from check_m09 import fields
from make_windows import DIRECTIONS, summarize
import m20_common as common


def rows(path):
    return [json.loads(line) for line in Path(path).read_text(encoding='utf-8').splitlines() if line.strip()]


def receipt_correspondence(predictions, receipt_times):
    """Describe receipt-window agreement, never substitute receipts for onsets."""
    result = {}
    for name in predictions[0]['detectors']:
        counts = dict(positive_receipt_present=0, positive_receipt_absent=0,
                      negative_receipt_present=0, negative_receipt_absent=0)
        for row in predictions:
            present = any(row['start_s'] <= at < row['end_s'] for at in receipt_times)
            key = ('positive' if row['detectors'][name] else 'negative') + '_receipt_' + ('present' if present else 'absent')
            counts[key] += 1
        result[name] = counts
    return result


def review_capture(run, output):
    """Keep strict audit failures; separately extract private diagnostic packets."""
    lifecycle = common.read(run / 'pcaps/capture-lifecycle.json')
    config = CaptureConfig(**lifecycle['config'])
    quality = extract(run / 'pcaps/traffic.pcapng', output, config, lifecycle)
    # This branch never releases accepted metadata or overrides the failed audit.
    # It only supports explicitly provisional inspection of the observed packets.
    with tempfile.TemporaryDirectory(prefix='demo-no-secrets-') as temporary:
        env = isolated_environment(temporary)
        sanitized = Path(temporary) / 'capture.pcapng'
        run_tool([tool_path('editcap', config.wireshark_dir), '--discard-all-secrets',
                  str(run / 'pcaps/traffic.pcapng'), str(sanitized)], env)
        raw = field_rows(tool_path('tshark', config.wireshark_dir), sanitized, config, READ_FIELDS, env)
        packets, counts = normalize(raw, config)
    common.store(output / 'diagnostic-packets.json', packets)
    if quality['capture_sha256'] != common.sha(run / 'pcaps/traffic.pcapng'):
        raise ValueError('Capture changed during analysis')
    return quality, packets, counts


def compare_predictions(predictions, packets, models, mode):
    """Compare saved feature vectors and predictions against packet-derived values."""
    if not predictions or len({p['window_id'] for p in predictions}) != len(predictions):
        raise ValueError('Missing or duplicate prediction windows')
    if not packets or len({p['flow_id'] for p in packets}) != 1:
        raise ValueError('Missing or multiple packet flows')
    if (Decimal(packets[0]['timestamp_s']) != 0 or packets[0]['direction'] != 'pico_to_broker'
            or int(packets[0]['tcp_flags']) & 0x12 != 2):
        raise ValueError('Diagnostic capture must start at Pico SYN')
    matches = []
    for i, row in enumerate(predictions):
        start = Decimal(str(models.rules['warmup_s'])) + i * Decimal(str(models.rules['window_s']))
        end = start + Decimal(str(models.rules['window_s']))
        if (row['window_id'] != i or row['mode'] != mode or Decimal(str(row['start_s'])) != start
                or Decimal(str(row['end_s'])) != end or Decimal(packets[-1]['timestamp_s']) < end):
            raise ValueError('Prediction identity, interval or packet coverage mismatch')
        features = {}
        for direction in DIRECTIONS:
            selected = [p for p in packets if p['direction'] == direction
                        and start <= Decimal(p['timestamp_s']) < end]
            features.update({direction + '_' + k: v for k, v in
                summarize(selected, Decimal(str(models.rules['burst_gap_s']))).items()})
        rebuilt = models.predict(mode, features)
        matches.append(dict(window_id=i, features_match=row['features'] == features,
                            predictions_match=all(row[k] == v for k, v in rebuilt.items())))
    return matches


def analyze_run(run, output, models):
    """Return public counts plus private timeline evidence for one physical run."""
    run = common.private_path(run)
    session = common.read(run / 'session.json')
    mode = session['defense_mode']
    saved = common.read(run / 'live-demo/summary.json')
    if saved['model_binding'] != models.binding or session['workload_mode'] != 'real-demo':
        raise ValueError('Live model binding or workload mismatch')
    quality, packets, counts = review_capture(run, output)
    predictions = rows(run / 'live-demo/predictions.jsonl')
    comparison = compare_predictions(predictions, packets, models, mode)
    raw_live = rows(run / 'live-demo/raw-metadata.jsonl')
    pico_ip = quality['config']['pico_ip']
    syn = next(r for r in raw_live if r['ip.src'] == pico_ip and int(r['tcp.flags'], 0) & 0x12 == 2)
    anchor_match = Decimal(syn['frame.time_epoch']) == Decimal(counts['capture_epoch_origin_s'])
    lines = (run / 'device.log').read_text(encoding='utf-8').splitlines()
    samples = fields(lines, 'elapsed_s=')
    transitions = fields(lines, 'alarm_transition=')
    attempts = fields(lines, 'M07 publish_attempt ')
    returned = fields(lines, 'M07 publish_result=call_returned ')
    receipts = [r for r in rows(run / 'receipts.jsonl') if r.get('valid')]
    sent = {(r['session_id'], int(r['seq'])) for r in returned}
    received = {(r['session_id'], int(r['seq'])) for r in receipts}
    alarms = [r for r in receipts if r['kind'] == 'alarm']
    origin = Decimal(counts['capture_epoch_origin_s'])
    receipt_times = [float(Decimal(str(datetime.fromisoformat(r['received_at_utc']).timestamp())) - origin) for r in alarms]
    start, end = predictions[0]['start_s'], predictions[-1]['end_s']
    selected = [r for r in packets if start <= float(r['timestamp_s']) < end]
    diagnostic_match = anchor_match and all(r['features_match'] and r['predictions_match'] for r in comparison)
    summary = dict(mode=mode, session_status=session['status'],
        requested_duration_s=session['requested_duration_s'], windows=len(predictions),
        interval_s=[start, end], fresh_capture_ok=quality['ok'], capture_errors=quality['errors'],
        saved_replay_verified=saved['metadata_replay_verified'],
        feature_matching_windows=sum(r['features_match'] for r in comparison),
        prediction_matching_windows=sum(r['predictions_match'] for r in comparison),
        syn_anchor_exact_match=anchor_match,
        syn_anchor_difference_ns=float((Decimal(syn['frame.time_epoch']) - origin) * Decimal(1000000000)),
        diagnostic_features_predictions_match=diagnostic_match,
        provisional=not (quality['ok'] and saved['metadata_replay_verified'] and diagnostic_match),
        tls_ok=quality.get('tls', {}).get('ok', False), packets_dropped=quality.get('packets_dropped'),
        primary=predictions[0]['primary'],
        primary_positive_windows=sum(p['predicted_transition'] for p in predictions),
        receipt_window_correspondence=receipt_correspondence(predictions, receipt_times),
        positive_windows={name: sum(p['detectors'][name] for p in predictions) for name in predictions[0]['detectors']},
        ipv4_outbound_bytes=sum(int(p['ip_length_bytes']) for p in selected if p['direction'] == 'pico_to_broker'),
        interval_packets=len(selected), sample_count=len(samples),
        sensor_span_s=float(samples[-1]['elapsed_s']) - float(samples[0]['elapsed_s']),
        minimum_sampled_heap_bytes=min(int(s['free_heap_bytes']) for s in samples),
        activated=sum(r['alarm_transition'] == 'activated' for r in transitions),
        cleared=sum(r['alarm_transition'] == 'cleared' for r in transitions),
        alarm_receipts=len(alarms), alarm_receipts_in_interval=sum(start <= t < end for t in receipt_times),
        publish_attempts=len(attempts), returned_messages=len(sent), delivered_unique_messages=len(received),
        missing_after_return=len(sent - received), unexpected_receipts=len(received - sent),
        duplicate_receipts=len(receipts) - len(received),
        capture_complete_marker=any('M09 capture_complete=true' in s for s in lines),
        restored_config=any('M09 restored_config=true' in s for s in lines),
        actual_onset_latency_ms=None, onset_accuracy=None)
    details = dict(predictions=predictions, replay=comparison, packets=packets,
                   samples=samples, transitions=transitions, receipt_times_s=receipt_times)
    common.store(output / 'diagnostics.json', details)
    return summary, details


def analyze(collection, output, public_output):
    """Analyze an explicit four-mode collection and bind all inputs/outputs."""
    from plot_live_demo import render
    output = common.private_path(output)
    public_output = Path(public_output).resolve()
    if not public_output.is_relative_to(common.ROOT / 'results'):
        raise ValueError('Public results must stay under results/')
    if output.exists() or public_output.exists():
        raise ValueError('Refusing to overwrite an existing analysis')
    selection = common.read(collection)
    modes = ('B0', 'D1', 'D2', 'D3')
    if set(selection['runs']) != set(modes) or len(set(selection['runs'].values())) != 4:
        raise ValueError('Supply exactly one distinct run per mode')
    models = FrozenAlarmModels(selection['models'])
    output.mkdir(parents=True)
    public_output.mkdir(parents=True)
    common.store(output / 'collection.json', selection)
    summaries, details, bindings = {}, {}, {}
    names = ('session.json', 'manifest.json', 'device.log', 'receipts.jsonl',
             'pcaps/traffic.pcapng', 'pcaps/capture-lifecycle.json', 'live-demo/summary.json',
             'live-demo/predictions.jsonl', 'live-demo/raw-metadata.jsonl')
    for mode in modes:
        run = common.private_path(selection['runs'][mode])
        if common.read(run / 'session.json')['defense_mode'] != mode:
            raise ValueError('Selected run mode mismatch')
        bindings[mode] = {name: common.sha(run / name) for name in names}
        summaries[mode], details[mode] = analyze_run(run, output / mode, models)
        if bindings[mode] != {name: common.sha(run / name) for name in names}:
            raise ValueError('Run evidence changed during analysis')
    baseline = summaries['B0']['ipv4_outbound_bytes']
    for mode in modes:
        summaries[mode]['observed_bytes_difference_vs_B0_percent'] = 100 * (summaries[mode]['ipv4_outbound_bytes'] - baseline) / baseline
    report = dict(revision='real-sensor-demo-v1', modes=summaries,
        excluded_attempts=selection.get('excluded_attempts', []), model_binding=models.binding,
        limitations=['One real-sensor run per mode; exploratory descriptive demo, not M23 evaluation.',
            'Capture status and exact-anchor replay status are separate; diagnostic feature matches do not override either audit.',
            'No calibrated device-to-PC onset clock: onset accuracy and actual-onset latency are unmeasured.',
            'Subscriber receipt timestamps are not onset labels, especially for fixed-rate modes.',
            'Thermal traces use device elapsed time; packet/prediction plots use Pico SYN time.',
            'Different manual warming/cooling events; byte differences are unpaired, not defense overhead estimates.',
            'LED commands in logs do not establish independent physical LED observation.',
            'Predictions cover [15,90) s; sensor, delivery and heap counts cover whole recorded sessions.'])
    common.store(public_output / 'summary.json', report)
    columns = ('mode', 'session_status', 'windows', 'primary', 'primary_positive_windows', 'fresh_capture_ok', 'provisional',
               'feature_matching_windows', 'prediction_matching_windows', 'syn_anchor_difference_ns',
               'ipv4_outbound_bytes', 'minimum_sampled_heap_bytes', 'alarm_receipts',
               'returned_messages', 'delivered_unique_messages')
    with (public_output / 'summary.csv').open('x', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows({k: summaries[m][k] for k in columns} for m in modes)
    render(report, details, public_output)
    sources = {name: common.sha(common.ROOT / 'pc' / name) for name in (
        'analyze_live_demo.py', 'plot_live_demo.py', 'live_alarm_inference.py', 'extract_metadata.py', 'make_windows.py')}
    manifest = dict(inputs=bindings, model_binding=models.binding, sources=sources,
                    public_sha256={p.name: common.sha(p) for p in public_output.iterdir()})
    common.store(output / 'analysis-manifest.json', manifest)
    print({m: dict(status=summaries[m]['session_status'], diagnostic_match=summaries[m]['diagnostic_features_predictions_match']) for m in modes})
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--collection', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--public-output', type=Path, required=True)
    args = parser.parse_args(argv)
    analyze(args.collection, args.output, args.public_output)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

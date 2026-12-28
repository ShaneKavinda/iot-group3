"""Render measured M16 figures and an aggregate report from a recorded Pico run.

Alarm inputs are scheduled/simulated; board, sensor reads and network are physical.
Raw evidence stays under data/. These figures do not establish burst/recovery tests.
"""
import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

import check_m16
from check_m09 import fields
from extract_metadata import read_metadata
import m10_evidence

ROOT = Path(__file__).resolve().parents[1]
COLORS = {'telemetry': '#2563a6', 'alarm': '#c65324'}


def load_run(folder):
    """Audit the run and load clock-aligned measurements, verifying evidence hashes."""
    folder = Path(folder).resolve()
    report = check_m16.assess(folder)
    if report['ok'] is not True:
        raise ValueError('M16 audit failed: ' + '; '.join(report['errors']))
    audit = m10_evidence.assess(folder)
    quality = json.loads((folder / 'pcaps/quality-report.json').read_text(encoding='utf-8'))
    manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
    evidence = ('manifest.json', 'device.log', 'receipts.jsonl', 'pcaps/traffic.pcapng',
                'pcaps/quality-report.json', 'metadata_only/packets.csv',
                'events_private/schedule.json', 'events_private/device-private.jsonl',
                'events_private/host-clock.json', 'events_private/sync.jsonl')
    hashes = {name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in evidence}
    for name, key in (('pcaps/traffic.pcapng', 'capture_sha256'),
                      ('metadata_only/packets.csv', 'metadata_sha256')):
        if hashes[name] != quality[key]:
            raise ValueError('Capture report hash mismatch: ' + name)
    if hashes['events_private/schedule.json'] != manifest['schedule_sha256']:
        raise ValueError('Recorded schedule hash mismatch')
    receipts = [row for row in m10_evidence.rows(folder / 'receipts.jsonl') if row.get('valid')]
    epoch = [datetime.fromisoformat(row['received_at_utc']).timestamp() for row in receipts]
    to_device = check_m16.device_time(folder, audit['clock_mapping'])
    times = [to_device(value) for value in epoch]
    slot_s, phase = report['slots']['slot_s'], report['slots']['phase_s']
    indexes = [round((value - phase) / slot_s) for value in times]
    grid = [phase + index * slot_s for index in indexes]
    residual_ms = [(value - target) * 1000 for value, target in zip(times, grid)]
    received = {row['event_id']: stamp for row, stamp in zip(receipts, epoch)
                if row['kind'] == 'alarm'}
    events = audit['aligned_events']
    delays = [received[row['event_id']] - row['onset_epoch_s'] for row in events]
    packets = list(read_metadata(folder / 'metadata_only/packets.csv'))
    totals = {index: [0, 0] for index in indexes}
    origin = float(quality['capture_epoch_origin_s'])
    for row in packets:
        size = int(row['tcp_payload_bytes'])
        if row['direction'] != 'pico_to_broker' or not size:
            continue
        position_s = to_device(origin + float(row['timestamp_s'])) - phase
        index = round(position_s / slot_s)
        if index in totals and abs(position_s - index * slot_s) <= report['slots']['tolerance_s']:
            totals[index][0] += 1
            totals[index][1] += size
    lines = (folder / 'device.log').read_text(encoding='utf-8').splitlines()
    private = list(m10_evidence.rows(folder / 'events_private/device-private.jsonl'))
    sample = next(row for row in private if row['record_type'] == 'M10_SAMPLE')
    period = next(row['tick_period_ms'] for row in private if row['record_type'] == 'M10_READY')
    tick_zero = sample['ticks_ms'] - sample['elapsed_ms']
    heap = fields(lines, 'elapsed_s=') + fields(lines, 'M08 diag ')
    heap_points = sorted((((int(row['pico_ticks_ms']) - tick_zero) % period) / 1000,
                          int(row['free_heap_bytes'])) for row in heap)
    queues = fields(lines, 'M16 event=queued ')
    return dict(folder=folder, report=report, audit=audit, quality=quality, hashes=hashes,
                manifest=manifest, receipts=receipts, times=times, grid=grid,
                residual_ms=residual_ms, events=events, delays=delays,
                packet_counts=[totals[index][0] for index in indexes],
                wire_bytes=[totals[index][1] for index in indexes], heap=heap_points,
                max_queue=max((int(row['queued_events']) for row in queues), default=0))


def save_figure(fig, output, name):
    """Save both a readable PNG and an exportable vector PDF."""
    fig.text(0.01, 0.01, 'Recorded Pico W run | scheduled alarm inputs | '
             'normal connection only; bursts/recovery untested', fontsize=8, color='#4b5563')
    for extension in ('png', 'pdf'):
        fig.savefig(output / (name + '.' + extension), dpi=180, bbox_inches='tight')
    plt.close(fig)


def plot_slots(data, output):
    """Show actual receipts over the full run and their residual from the slot grid."""
    fig, axes = plt.subplots(2, 1, figsize=(11, 6.5), sharex=True)
    fig.subplots_adjust(hspace=0.35, bottom=0.15, top=0.86)
    fig.suptitle('M16: one received message in every 5-second slot', fontsize=15)
    counts = Counter(round((value - data['grid'][0]) / 5) for value in data['times'])
    for kind, color in COLORS.items():
        positions = [position for position, row in enumerate(data['receipts']) if row['kind'] == kind]
        x = [data['grid'][position] for position in positions]
        y = [counts[round((value - data['grid'][0]) / 5)] for value in x]
        axes[0].vlines(x, 0, y, colors=color, alpha=0.55, linewidth=1)
        axes[0].scatter(x, y, s=14, color=color, label='{} ({})'.format(kind.title(), len(x)))
        axes[1].scatter([data['times'][position] for position in positions],
                        [data['residual_ms'][position] for position in positions], s=15, color=color)
    axes[0].set(ylim=(0, 1.45), yticks=[0, 1], ylabel='Receipts per slot',
                title='{} slots; no missing slots and no extra alarm publishes'.format(len(data['times'])))
    axes[0].legend(loc='upper right', ncol=2)
    tolerance_ms = data['report']['slots']['tolerance_s'] * 1000
    axes[1].axhline(tolerance_ms, color='#7c2431', linestyle='--', label='Audit tolerance: +/-500 ms')
    axes[1].axhline(-tolerance_ms, color='#7c2431', linestyle='--')
    axes[1].axhline(0, color='#777777', linewidth=0.8)
    axes[1].set(ylim=(-550, 550), xlabel='Pico workload elapsed time (s)',
                ylabel='Receipt offset (ms)', title='Offset from the fitted 5 s grid; '
                'maximum absolute offset {:.1f} ms'.format(max(map(abs, data['residual_ms']))))
    axes[1].legend(loc='lower right')
    for ax in axes:
        ax.grid(axis='y', alpha=0.2)
        ax.set_xlim(0, data['times'][-1] + 5)
    save_figure(fig, output, 'slot-cadence')


def plot_delivery(data, output):
    """Show a zoomed onset/receipt timeline and measured latency for every alarm."""
    fig, axes = plt.subplots(2, 1, figsize=(11, 7))
    fig.subplots_adjust(hspace=0.55, bottom=0.20, top=0.86)
    fig.suptitle('M16: alarm transitions wait for a slot; all {} alarms received'.format(
        len(data['events'])), fontsize=15)
    received = {row['event_id']: time for row, time in zip(data['receipts'], data['times'])
                if row['kind'] == 'alarm'}
    for time in data['grid']:
        if time <= 90:
            axes[0].axvline(time, color='#d1d5db', linestyle=':', linewidth=1)
    for event in data['events']:
        onset, receipt = event['elapsed_ms'] / 1000, received[event['event_id']]
        if onset > 90:
            continue
        active = event['transition'] == 'activated'
        color = COLORS['alarm'] if active else COLORS['telemetry']
        axes[0].plot([onset, receipt], [1, 0], color=color, linewidth=1.5)
        axes[0].scatter([onset], [1], marker='^' if active else 'v', color=color, s=60)
        axes[0].scatter([receipt], [0], marker='o', color=color, s=40)
        axes[0].text(onset, 1.16, 'ON' if active else 'OFF', ha='center', color=color, fontsize=9)
    axes[0].set(xlim=(0, 90), ylim=(-0.3, 1.65), yticks=[0, 1],
                yticklabels=['PC alarm receipt', 'Logged LED command'],
                xlabel='Pico workload elapsed time (s)',
                title='First 90 s: dotted lines are publication slots; LED commands are not visual observations')
    uncertainty = data['report']['clock_uncertainty_s']
    for transition, label, color in (('activated', 'Activation', COLORS['alarm']),
                                      ('cleared', 'Clearing', COLORS['telemetry'])):
        indexes = [index for index, event in enumerate(data['events']) if event['transition'] == transition]
        axes[1].errorbar([index + 1 for index in indexes], [data['delays'][index] for index in indexes],
                         yerr=uncertainty, fmt='o', color=color, capsize=3, markersize=4, label=label)
    axes[1].axhline(5, color='#666666', linestyle=':', label='One slot: 5 s')
    axes[1].axhline(5.5, color='#7c2431', linestyle='--', label='Audit bound: 5.5 s')
    axes[1].set(xlabel='Alarm transition number', ylabel='Onset-to-receipt delay (s)',
                xlim=(0, len(data['events']) + 1), ylim=(0, 6),
                title='Median {:.3f} s; maximum {:.3f} s; mapping uncertainty +/-{:.1f} ms'.format(
                    data['report']['delivery']['median_delay_s'], max(data['delays']), uncertainty * 1000))
    handles, labels = axes[1].get_legend_handles_labels()
    fig.legend(handles, labels, loc='lower center', bbox_to_anchor=(0.52, 0.05), ncol=4, fontsize=9)
    axes[1].grid(axis='y', alpha=0.2)
    save_figure(fig, output, 'alarm-delivery')


def plot_wire_heap(data, output):
    """Show captured outbound TCP bytes per publication slot and sampled free heap."""
    fig, axes = plt.subplots(2, 1, figsize=(11, 6.7), sharex=True)
    fig.subplots_adjust(hspace=0.4, bottom=0.15, top=0.86)
    fig.suptitle('M16: measured slot traffic and memory headroom', fontsize=15)
    for kind, color in COLORS.items():
        indexes = [index for index, row in enumerate(data['receipts']) if row['kind'] == kind]
        axes[0].scatter([data['grid'][index] for index in indexes],
                        [data['wire_bytes'][index] for index in indexes], s=20, color=color, label=kind.title())
    packet_counts = ', '.join(map(str, sorted(set(data['packet_counts']))))
    axes[0].set(ylabel='TCP payload bytes / slot',
                ylim=(min(data['wire_bytes']) - 24, max(data['wire_bytes']) + 26),
                title='Outbound TCP data packets per matched slot: {}; alarm slots remain larger'.format(packet_counts))
    axes[0].legend(loc='upper right', ncol=2)
    x, y = zip(*data['heap'])
    axes[1].plot(x, [value / 1024 for value in y], color='#35685b', linewidth=0.8)
    minimum_index = min(range(len(y)), key=y.__getitem__)
    axes[1].scatter([x[minimum_index]], [y[minimum_index] / 1024], color='#c65324', s=40, zorder=3)
    axes[1].annotate('Minimum: {} bytes'.format(y[minimum_index]),
                     xy=(x[minimum_index], y[minimum_index] / 1024),
                     xytext=(35, 18), textcoords='offset points', arrowprops=dict(arrowstyle='->'))
    axes[1].set(xlabel='Pico workload elapsed time (s)', ylabel='Sampled free heap (KiB)',
                ylim=(0, max(y) / 1024 + 5), title='Sampled free heap only; transient allocation peaks were not measured')
    for ax in axes:
        ax.grid(axis='y', alpha=0.2)
        ax.set_xlim(0, data['times'][-1] + 5)
    save_figure(fig, output, 'wire-and-heap')


def write_summary(data, output):
    """Write aggregate provenance, measurements and explicit acceptance limits."""
    quality, audit = data['quality'], data['audit']
    report = {
        'milestone': 'M16', 'milestone_complete': False,
        'scope': 'Physical Pico W/BMP280 and TLS network; scheduled/simulated alarm inputs',
        'run_directory': data['folder'].relative_to(ROOT).as_posix(),
        'recorded_run_evidence': data['report'],
        'workload': {key: data['manifest'][key] for key in (
            'event_origin', 'schedule_seed', 'analysis_ms', 'warmup_ms', 'schedule_sha256')},
        'real_sensor_samples_in_audit': audit['sample_count'],
        'clock_mapping': audit['clock_mapping'],
        'tick_wraps_observed': audit['tick_wraps_observed'],
        'maximum_logged_queue_depth': data['max_queue'],
        'sampled_heap': {'minimum_bytes': min(value for _, value in data['heap']),
                         'maximum_bytes': max(value for _, value in data['heap']),
                         'sample_count': len(data['heap']),
                         'scope': 'Sensor and diagnostic snapshots; not transient allocation peaks'},
        'capture_quality': {key: quality[key] for key in (
            'ok', 'selected_frames', 'flow_count', 'reconnect_flows', 'packets_dropped',
            'truncated_frames', 'missing_segments', 'unexplained_tcp_gaps',
            'retransmitted_packets', 'tls', 'tshark_version', 'analyzer_sha256')},
        'restoration': {'config_hash_verified_and_led_commanded_off':
                        'M09 restored_config=true led_commanded=off' in
                        (data['folder'] / 'device.log').read_text(encoding='utf-8')},
        'wire_scope': 'Sum of captured outbound TCP payload bytes within +/-0.5 s of each '
                      'matched publication slot; connection setup and teardown excluded. '
                      'Not MQTT payload sizes or proof of constant TLS record size.',
        'evidence_sha256': data['hashes'],
        'deployed_sources_match_worktree': {
            name: hashlib.sha256((ROOT / 'pico' / name).read_bytes()).hexdigest() == digest
            for name, digest in data['manifest']['deployed_sha256'].items()},
        'render_sources_sha256': {
            name: hashlib.sha256((ROOT / 'pc' / name).read_bytes()).hexdigest()
            for name in ('plot_m16.py', 'check_m16.py', 'm10_evidence.py')},
        'figures': ['slot-cadence', 'alarm-delivery', 'wire-and-heap'],
        'limits': [
            'Normal healthy-connection behavior passes; milestone remains incomplete.',
            'Queue depth reached only one: bursts and eight-event overflow were not exercised.',
            'No publish timeout, reconnect, overloaded loop or tick rollover was observed.',
            'LED commands are logged; visible LED behavior was not independently observed here.',
            'Minimum sampled free heap is low; no sustained-memory or allocation-margin claim.',
            'Figures describe this one recording, not repeated-run reliability or timing secrecy.'],
    }
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return report


def main(argv=None):
    """Reproduce figures and the aggregate summary after successful evidence checks."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=ROOT / 'results/figures/m16')
    parser.add_argument('--summary', type=Path, default=ROOT / 'results/m16_summary.json')
    args = parser.parse_args(argv)
    data = load_run(args.run)
    args.output.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({'font.size': 10, 'axes.spines.top': False, 'axes.spines.right': False})
    for render in (plot_slots, plot_delivery, plot_wire_heap):
        render(data, args.output)
    report = write_summary(data, args.summary)
    print(json.dumps({'recorded_run_ok': report['recorded_run_evidence']['ok'],
                      'milestone_complete': report['milestone_complete'],
                      'figures': str(args.output), 'summary': str(args.summary)}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

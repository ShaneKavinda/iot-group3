"""Plot measured receipt/packet offsets, retaining a failed audit's FAILED label."""
import argparse
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

import check_m16_stress as audit


def render(folder, output):
    """Render diagnostics from a structurally valid run; never grant acceptance."""
    folder, output = Path(folder), Path(output)
    report = audit.assess(folder)
    if not all(name in report for name in ('delivery', 'wire', 'capture', 'device')):
        raise ValueError('Run lacks complete diagnostic evidence: ' + '; '.join(report['errors']))
    workload = audit.workload_evidence(folder)
    lines = (folder / 'device.log').read_text(encoding='utf-8').splitlines()
    device = audit.ledger(lines, workload['period'])
    receipts, packets, errors = [], [], []
    delivered = audit.delivery_evidence(folder, device, workload['mapping'], workload['down_s'],
        workload['up_s'], errors=errors, measurements=receipts)
    audit.wire_evidence(folder, report['capture'], device, workload['mapping'],
        delivered['outage_lost_telemetry_sequences'], errors=errors, measurements=packets)
    status = 'PASSED' if report['ok'] else 'FAILED'
    runtime = report.get('runtime_diagnostics', {})
    show_sender = runtime.get('available') is True
    fig, axes = plt.subplots(3 if show_sender else 2, 1,
                             figsize=(11, 8.6 if show_sender else 6.7), sharex=True)
    fig.subplots_adjust(hspace=0.6 if show_sender else 0.4,
                        bottom=0.16 if show_sender else 0.20, top=0.87 if show_sender else 0.84)
    fig.suptitle('M16 stress timing: ' + status, fontsize=16,
                 color='#35685b' if report['ok'] else '#a52a3a')
    for ax, rows, title, ylabel in (
            (axes[0], receipts, 'PC MQTT receipts relative to their logged publication slots', 'Receipt offset (ms)'),
            (axes[1], packets, 'Captured outbound TCP data relative to the nearest successful slot', 'Packet offset (ms)')):
        on_time = [row for row in rows if abs(row['offset_s']) <= 0.5]
        late = [row for row in rows if abs(row['offset_s']) > 0.5]
        for selected, color, label in ((on_time, '#2563a6', 'Within tolerance'),
                                       (late, '#a52a3a', 'Outside tolerance')):
            ax.scatter([row['slot_elapsed_s'] for row in selected],
                       [row['offset_s'] * 1000 for row in selected], color=color, s=22, label=label)
        ax.axhline(500, color='#7c2431', linestyle='--', label='Audit limit: +500 ms')
        ax.axhline(-500, color='#7c2431', linestyle='--')
        ax.axhline(0, color='#777777', linewidth=0.8)
        ax.axvspan(workload['down_s'], workload['up_s'], color='#6b7280', alpha=0.12)
        ax.set(title=title, ylabel=ylabel, xlim=(0, workload['end_s'] + 10))
        ax.grid(axis='y', alpha=0.2)
        if late:
            worst = max(late, key=lambda row: abs(row['offset_s']))
            align_right = worst['slot_elapsed_s'] > workload['end_s'] / 2
            ax.annotate('seq {} / slot {}: {:.1f} ms'.format(worst['seq'], worst['slot'], worst['offset_s'] * 1000),
                xy=(worst['slot_elapsed_s'], worst['offset_s'] * 1000),
                xytext=(-35 if align_right else 35, -25 if worst['offset_s'] >= 0 else 25),
                ha='right' if align_right else 'left',
                textcoords='offset points', arrowprops=dict(arrowstyle='->'), fontsize=9)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc='lower center', bbox_to_anchor=(0.5, 0.045), ncol=3, fontsize=9)
    lower = min(-600, min(row['offset_s'] * 1000 for row in receipts + packets) - 250)
    upper = max(600, max(row['offset_s'] * 1000 for row in receipts + packets) + 250)
    for ax in axes[:2]:
        ax.set_ylim(lower, upper)
    if show_sender:
        timings = {int(row['slot']): row for row in audit.fields(lines, 'M16 timing ')}
        successful = [row for row in device['slots'] if row['outcome'] == 'sent']
        late_slots = {row['slot'] for row in delivered['late_receipts']}
        ax = axes[2]
        for row in successful:
            slot = int(row['slot'])
            duration_ms = int(timings[slot]['call_duration_ms'])
            ax.scatter([row['elapsed_s']], [duration_ms], color='#35685b', s=20)
            if slot in late_slots:
                ax.scatter([row['elapsed_s']], [duration_ms], facecolors='none', edgecolors='#a52a3a',
                           s=100, linewidths=1.5)
        ax.axvspan(workload['down_s'], workload['up_s'], color='#6b7280', alpha=0.12)
        ax.grid(axis='y', alpha=0.2)
        ax.set(ylabel='Slot call duration (ms)', ylim=(0, max(20, runtime['max_successful_publish_call_ms'] * 1.3)),
               title='Successful slot calls: max {} ms; min pre-call heap {} B. '
                     'Rings mark late receipts.'.format(runtime['max_successful_publish_call_ms'],
                                                       runtime['min_heap_before_successful_publish_bytes']))
    axes[-1].set_xlabel('Pico workload elapsed time (s)')
    fig.text(0.01, 0.01, 'Recorded physical board/network; simulated alarm inputs. Grey: broker outage. '
             'Failed diagnostics are not completion evidence.', fontsize=8)
    output.mkdir(parents=True, exist_ok=True)
    base = output / (folder.name + '-timing')
    for extension in ('png', 'pdf'):
        fig.savefig(base.with_suffix('.' + extension), dpi=180, bbox_inches='tight')
    plt.close(fig)
    return base


def main(argv=None):
    """Save a PNG and vector PDF named after the actual run directory."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=Path('results/figures/m16-stress-timing'))
    args = parser.parse_args(argv)
    print(render(args.run, args.output))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

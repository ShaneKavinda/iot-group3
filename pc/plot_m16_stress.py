"""Plot actual queue/outcome evidence only after a recorded M16 stress audit passes."""
import argparse
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

import check_m16_stress


def render(folder, output):
    """Render queue depth and slot outcomes with the observed fault windows."""
    folder, output = Path(folder), Path(output)
    report = check_m16_stress.assess(folder)
    if not report['ok']:
        raise ValueError('Stress evidence did not pass: ' + '; '.join(report['errors']))
    workload = check_m16_stress.workload_evidence(folder)
    lines = (folder / 'device.log').read_text(encoding='utf-8').splitlines()
    device = check_m16_stress.ledger(lines, workload['period'])
    output.mkdir(parents=True, exist_ok=True)
    fig, axes = plt.subplots(2, 1, figsize=(11, 6.8), sharex=True)
    fig.subplots_adjust(hspace=0.35, bottom=0.18, top=0.86)
    fig.suptitle('M16 recorded stress run: bounded queue and return to fixed slots', fontsize=14)
    slots = device['slots']
    axes[0].step([0] + [row['elapsed_s'] for row in slots],
                 [0] + [int(row['queued_events']) for row in slots], where='post', color='#2563a6')
    axes[0].axhline(8, color='#7c2431', linestyle='--', label='Queue bound: eight events')
    axes[0].set(ylim=(-0.5, 9.5), ylabel='Queued alarms after slot',
                title='{} alarms sent; {} oldest-event drops; queue empty after recovery'.format(
                    len(device['sent']), len(device['dropped'])))
    axes[0].legend(loc='upper left', fontsize=9)
    styles = [('sent', 'telemetry', 0, '#2563a6', 'o', 'Telemetry'),
              ('sent', 'alarm', 1, '#c65324', 'o', 'Alarm'),
              ('reconnected', None, 2, '#35685b', '^', 'Reconnected'),
              ('disconnected', None, 3, '#666666', 'x', 'Disconnected'),
              ('failed', None, 4, '#a52a3a', 'x', 'Publish failed')]
    for outcome, content, y, color, marker, label in styles:
        times = [row['elapsed_s'] for row in slots if row['outcome'] == outcome
                 and (content is None or row['content'] == content)]
        axes[1].scatter(times, [y] * len(times), color=color, marker=marker, s=22, label=label)
    missed = [device['phase_s'] + slot * 5 for slot in device['missed']]
    axes[1].scatter(missed, [5] * len(missed), color='black', marker='|', s=100, label='Missed slot')
    axes[1].set(yticks=range(6), yticklabels=['Telemetry', 'Alarm', 'Reconnected', 'Disconnected', 'Failed', 'Missed'],
                ylim=(-0.5, 5.5), xlabel='Pico workload elapsed time (s)', title='One outcome per serviced slot; no catch-up burst')
    for ax in axes:
        ax.axvspan(workload['down_s'], workload['up_s'], color='#6b7280', alpha=0.12)
        ax.axvspan(94, 96, color='#c65324', alpha=0.2)
        ax.set_xlim(0, slots[-1]['elapsed_s'] + 5)
        ax.grid(axis='y', alpha=0.2)
    handles, labels = axes[1].get_legend_handles_labels()
    fig.legend(handles, labels, loc='lower center', bbox_to_anchor=(0.5, 0.045), ncol=6, fontsize=8)
    fig.text(0.01, 0.01, 'Physical-board recording; simulated alarm inputs and loop stall. '
             'Grey: confirmed broker outage. Orange: planned loop stall.', fontsize=8)
    for extension in ('png', 'pdf'):
        fig.savefig(output / ('stress-recovery.' + extension), dpi=180, bbox_inches='tight')
    plt.close(fig)
    return output


def main(argv=None):
    """Re-audit raw evidence before producing PNG/PDF proof figures."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=Path('results/figures/m16-stress'))
    args = parser.parse_args(argv)
    print(render(args.run, args.output))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

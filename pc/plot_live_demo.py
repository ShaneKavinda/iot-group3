"""Descriptive real-sensor demo figures; failed captures remain provisional."""
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

MODES = ('B0', 'D1', 'D2', 'D3')


def render(report, details, output):
    """Draw predictions, thermal traces and observed traffic/delivery diagnostics."""
    plt.rcParams.update({'svg.hashsalt': 'real-sensor-demo-v1', 'font.family': 'DejaVu Sans'})
    figures = {}
    fig, axes = plt.subplots(4, 1, figsize=(12, 9), sharex=True)
    names = ('rule', 'logistic_count_timing', 'logistic_size', 'logistic_combined')
    for ax, mode in zip(axes, MODES):
        rows = details[mode]['predictions']
        values = np.asarray([[r['detectors'][name] for r in rows] for name in names])
        ax.imshow(values, aspect='auto', origin='lower', interpolation='nearest',
                  extent=(15, 90, -.5, 3.5), cmap='Blues', vmin=0, vmax=1)
        for at in details[mode]['receipt_times_s']:
            if 15 <= at < 90:
                ax.axvline(at, color='#d14900', linewidth=1.5)
        ax.set(yticks=range(4), yticklabels=names, xlim=(15, 90),
               title=mode + ' | primary: ' + report['modes'][mode]['primary'] +
               (' | capture PASS' if report['modes'][mode]['fresh_capture_ok'] else ' | capture FAIL') +
               (' | replay PASS' if report['modes'][mode]['saved_replay_verified'] else ' | strict replay FAIL'))
    axes[-1].set_xlabel('Seconds after Pico SYN; dark = predicted transition, orange = subscriber alarm receipt (not onset truth)')
    fig.suptitle('Frozen-model predictions on real sensor runs; receipt lines are not accuracy labels')
    figures['prediction_timeline'] = fig

    fig, axes = plt.subplots(4, 1, figsize=(12, 9), sharex=True)
    for ax, mode in zip(axes, MODES):
        samples = details[mode]['samples']
        ax.plot([float(s['elapsed_s']) for s in samples], [float(s['proc_temp_c']) for s in samples], label='processed temperature')
        ax.axhline(22.5, color='#c0392b', linestyle='--', label='ON 22.5 C')
        ax.axhline(22, color='#247c42', linestyle=':', label='OFF 22.0 C')
        for event in details[mode]['transitions']:
            ax.axvline(float(event['elapsed_s']), color='#c0392b' if event['alarm_transition'] == 'activated' else '#247c42', alpha=.5)
        ax.set(ylabel=mode + ' / deg C', title='Device-clock trace' + (' (strict replay not accepted)' if report['modes'][mode]['provisional'] else ''))
    axes[0].legend(fontsize=8, loc='upper right')
    axes[-1].set_xlabel('Device elapsed seconds; not calibrated to the packet/SYN clock')
    fig.suptitle('Physical temperature recordings and logged activation/clearing transitions')
    figures['temperature_transitions'] = fig

    fig, axes = plt.subplots(1, 3, figsize=(14, 4))
    x = np.arange(4)
    for name in names:
        offset = (names.index(name) - 1.5) * .18
        axes[0].bar(x + offset, [report['modes'][m]['positive_windows'][name] for m in MODES], .17, label=name)
    axes[0].set(ylabel='Positive windows / 15', ylim=(0, 17), title='Predictions, not measured accuracy')
    axes[0].scatter(x, [sum(r['positive_receipt_present'] + r['negative_receipt_present']
                         for name, r in report['modes'][m]['receipt_window_correspondence'].items()
                         if name == 'rule') for m in MODES], color='black', marker='x',
                    label='receipt-bearing windows (not onset truth)', zorder=5)
    axes[0].legend(fontsize=6)
    axes[1].bar(x, [report['modes'][m]['ipv4_outbound_bytes'] for m in MODES])
    axes[1].set(ylabel='Observed outbound IPv4 bytes [15,90) s', title='Different manual workloads; unpaired')
    for offset, key, label in ((-.18, 'returned_messages', 'publish returned'), (.18, 'delivered_unique_messages', 'unique delivered')):
        axes[2].bar(x + offset, [report['modes'][m][key] for m in MODES], .35, label=label)
    axes[2].set(ylabel='Whole-session message count', title='Logged send/delivery counts')
    axes[2].legend(fontsize=7)
    for ax in axes:
        ax.set_xticks(x, MODES)
    fig.suptitle('Real-sensor demo diagnostics; see per-mode capture and strict replay status')
    figures['comparison'] = fig
    for name, fig in figures.items():
        fig.tight_layout()
        fig.savefig(output / (name + '.png'), dpi=140, metadata={'Software': 'IoT live demo'})
        fig.savefig(output / (name + '.svg'), metadata={'Date': None, 'Creator': 'IoT live demo'})
        plt.close(fig)

"""Deterministic headless M23 figures from verified comparison records."""
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from m23_comparison import MODES, design


def render(public, records, output):
    """Render the six required figure families in PNG and SVG."""
    rules = design()['plots']
    plt.rcParams.update({'font.family': rules['font_family'], 'svg.hashsalt': rules['svg_hashsalt']})
    figures = {}
    x = np.arange(len(MODES))
    fig, axes = plt.subplots(1, 2, figsize=(13, 5))
    detectors = list(public['inference']['B0']['models'])
    colors = plt.get_cmap('tab10')
    for ax, metric in zip(axes, ('f1', 'balanced_accuracy')):
        for i, detector in enumerate(detectors):
            offset = (i - 2.5) * 0.1
            pooled = [public['inference'][m]['models'][detector]['pooled'][metric] for m in MODES]
            ax.scatter(x + offset, pooled, color=colors(i), label=detector, marker='s', s=32)
            for j, mode in enumerate(MODES):
                values = public['inference'][mode]['models'][detector]['held_out_sessions']
                ax.scatter([j + offset + (k - .5) * .025 for k in range(len(values))], [v[metric] for v in values],
                           color=colors(i), marker='_', s=65)
        ax.scatter(x, [public['inference'][m]['random_reference'][metric]['mean'] for m in MODES],
                   marker='x', color='black', label='random draw mean')
        ax.set(xticks=x, xticklabels=MODES, ylim=(-0.04, 1.06), ylabel=metric.replace('_', ' '))
        ax.grid(axis='y', alpha=.2)
    axes[0].legend(fontsize=7)
    fig.suptitle('Held-out inference: pooled squares, both session ticks; random mean is not a CI')
    figures['inference'] = fig

    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    for shift, scope in ((-.17, 'all'), (.17, 'test')):
        modes = public['costs'][scope]
        label = '8 sessions/mode' if scope == 'all' else '2 held-out sessions/mode'
        axes[0].bar(x + shift, [modes[m]['primary_ipv4_bytes']['mean'] for m in MODES], .32, label=label)
        axes[1].bar(x + shift, [modes[m]['paired_overhead_percent']['mean'] for m in MODES], .32, label=label)
    for ax, ylabel in zip(axes, ('Mean IPv4 bytes / 600 s', 'Mean paired overhead vs B0 (%)')):
        ax.set(xticks=x, xticklabels=MODES, ylabel=ylabel)
        ax.axhline(0, color='black', linewidth=.6)
        ax.legend(fontsize=8)
    fig.suptitle('Observed outbound IPv4 bytes, ACKs and retransmissions included')
    figures['bytes_overhead'] = fig

    fig, axes = plt.subplots(1, 2, figsize=(12, 4))
    for ax, scope in zip(axes, ('all', 'test')):
        for mode in MODES:
            values = sorted(v['latency_ms'] for r in records
                            if r['mode'] == mode and (scope == 'all' or r['split'] == 'test')
                            for v in r['cost']['latency']['observations'])
            ax.step(values, np.arange(1, len(values) + 1) / len(values), where='post', label=mode)
        ax.set(xlabel='Actual-onset to receipt (ms)', ylabel='Empirical cumulative fraction',
               title='8 sessions/mode' if scope == 'all' else '2 held-out sessions/mode')
        ax.legend()
    fig.suptitle('Latency point estimates; clock bounds in tables are calibration uncertainty, not CIs')
    figures['latency'] = fig

    fig, ax = plt.subplots(figsize=(8, 4))
    for shift, scope in ((-.12, 'all'), (.12, 'test')):
        for i, mode in enumerate(MODES):
            values = public['costs'][scope][mode]['session_values']
            ax.scatter([i + shift] * len(values), [v['minimum_free_heap_bytes'] for v in values],
                       marker='o' if scope == 'all' else 'x', color=colors(i),
                       label=('all 8 sessions' if scope == 'all' else '2 held-out sessions') if i == 0 else None)
    ax.set(xticks=x, xticklabels=MODES, ylabel='Minimum sampled free heap (bytes)',
           title='Whole-session samples; transient allocation peaks unmeasured')
    ax.legend()
    figures['heap'] = fig

    fig, axes = plt.subplots(1, 2, figsize=(12, 4))
    for ax, scope in zip(axes, ('all', 'test')):
        rows = [public['costs'][scope][m]['reliability'] for m in MODES]
        ax.bar(x - .18, [r['sent_genuine_messages'] for r in rows], .35, label='publish calls returned')
        ax.bar(x + .18, [r['delivered_unique_messages'] for r in rows], .35, label='unique delivered messages')
        for i, row in enumerate(rows):
            ax.text(i, 0, 'events {}/{}\nmissing {}\ndrops {}'.format(
                row['actual_events'] - row['events_missing'], row['actual_events'],
                row['events_missing'], row['explicit_queue_drops']), ha='center', va='bottom', fontsize=8)
        ax.set(xticks=x, xticklabels=MODES, ylabel='Whole-session message count',
               title='8 accepted sessions/mode' if scope == 'all' else '2 held-out sessions/mode')
        ax.legend(fontsize=7)
    fig.suptitle('Healthy accepted recordings; unique sensor samples and crash/merge counters unmeasured')
    figures['reliability'] = fig

    fig, axes = plt.subplots(1, 2, figsize=(12, 4))
    for mode in MODES:
        cost = public['costs']['test'][mode]
        gain = public['privacy_gain'][mode]['balanced_accuracy_reduction_pp']
        for panel, (ax, value) in enumerate(zip(axes, (cost['paired_overhead_percent']['mean'], cost['event_latency_ms']['p95']))):
            ax.scatter(value, gain)
            offset = (-28, 12 if mode in ('B0', 'D2') else -18) if panel else (5, 8)
            ax.annotate(mode, (value, gain), xytext=offset, textcoords='offset points')
    for ax, xlabel in zip(axes, ('Mean paired IPv4 overhead vs B0 (%)', 'Actual-onset latency p95 (ms)')):
        ax.set(xlabel=xlabel, ylabel='B0 minus defense balanced accuracy (pp)')
        ax.grid(alpha=.2)
        ax.margins(x=.15, y=.22)
    fig.suptitle('Matched held-out population: 2 sessions/mode; validation-selected primaries')
    figures['tradeoffs'] = fig
    if set(figures) != set(design()['required_figures']):
        raise ValueError('Missing required M23 figure family')
    for name, fig in figures.items():
        fig.tight_layout()
        for extension in rules['formats']:
            metadata = {'Date': None, 'Creator': 'M23'} if extension == 'svg' else {'Software': 'M23'}
            fig.savefig(output / (name + '.' + extension), dpi=rules['dpi'], metadata=metadata)
        plt.close(fig)

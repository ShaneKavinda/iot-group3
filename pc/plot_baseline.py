"""M14 review figures: packet size, traffic rate and event-centred views.

Private onsets are joined here for display only; they never enter model features.
Run through `review_baseline.py --figures`, which supplies audited sessions.
"""
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

PICO, BROKER, EVENT = '#257de0', '#00b894', '#f47230'
INK, MUTED, GRID = '#191919', '#666666', '#e6e6e6'
DIRECTIONS = (('pico_to_broker', 'Pico to broker', PICO), ('broker_to_pico', 'Broker to Pico', BROKER))


def style(ax, title, xlabel, ylabel):
    ax.set_title(title, loc='left', color=INK, fontsize=11)
    ax.set_xlabel(xlabel, color=MUTED)
    ax.set_ylabel(ylabel, color=MUTED)
    ax.tick_params(colors=MUTED)
    ax.grid(axis='y', color=GRID, linewidth=.8)
    ax.set_axisbelow(True)
    for side in ('top', 'right'):
        ax.spines[side].set_visible(False)


def save(fig, path, note):
    fig.supxlabel(note, fontsize=8.5, color=MUTED, x=.01, ha='left')
    fig.savefig(path, dpi=160)
    plt.close(fig)


def draw_packets(ax, session, start, end, threshold, size=16):
    for direction, label, color in DIRECTIONS:
        points = [(t, n) for t, d, n in session.packets if d == direction and start <= t < end]
        ax.scatter(*zip(*points), s=size, color=color, label=label, zorder=3, linewidths=0)
    for index, (onset, _) in enumerate(o for o in session.onsets if start <= o[0] < end):
        ax.axvspan(onset - session.uncertainty_s, onset + session.uncertainty_s, color=EVENT, alpha=.45,
                   linewidth=.8, label='Logged alarm on/off (± clock uncertainty)' if not index else None)
    ax.axhline(threshold, color=INK, linewidth=1, linestyle='--', label=f'Attacker rule: {threshold:.0f} bytes')
    ax.set_xlim(start, end)
    ax.set_ylim(0, 800)


def timeline(sessions, threshold, path):
    fig, axes = plt.subplots(len(sessions), 1, figsize=(13, 3.3 * len(sessions) + 1),
                             layout='constrained', squeeze=False)
    for ax, session in zip(axes[:, 0], sessions):
        draw_packets(ax, session, session.start_s, session.end_s, threshold)
        style(ax, f'{session.assignment}: packet sizes and logged alarm changes',
              'Seconds since the first captured packet', 'IPv4 packet length (bytes)')
    handles, labels = axes[0, 0].get_legend_handles_labels()
    fig.legend(handles, labels, loc='outside upper right', ncols=4, frameon=False)
    save(fig, path, 'Held-out B0 sessions. Real Pico W, TLS 1.3; alarm input was scheduled (simulated).')


def zoom(session, threshold, path, seconds=60):
    start = session.start_s
    fig, ax = plt.subplots(figsize=(11, 4.4), layout='constrained')
    draw_packets(ax, session, start, start + seconds, threshold, size=34)
    style(ax, f'{session.assignment}: first {seconds} s of the analysis interval',
          'Seconds since the first captured packet', 'IPv4 packet length (bytes)')
    fig.legend(*ax.get_legend_handles_labels(), loc='outside upper right', ncols=4, frameon=False)
    save(fig, path, 'About 343 bytes: telemetry. 407: alarm. 747: alarm and telemetry in one TCP packet.')


def event_centred(sessions, threshold, path, span=5.0, step=.5):
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(11, 7), sharex=True, layout='constrained')
    edges = np.arange(-span, span + step / 2, step)
    onsets = [(s, onset) for s in sessions for onset, _ in s.onsets]
    for direction, label, color in DIRECTIONS:
        offsets = [(t - onset, n) for s, onset in onsets for t, d, n in s.packets
                   if d == direction and -span <= t - onset < span]
        x, y = np.array(offsets, dtype=float).T
        top.scatter(x, y, s=20, color=color, alpha=.55, linewidths=0, label=label, zorder=3)
        volume = np.histogram(x, edges, weights=y)[0] / (len(onsets) * step)
        bottom.stairs(volume, edges, color=color, linewidth=2, label=label)
    width = max(s.uncertainty_s for s in sessions)
    for ax in (top, bottom):
        ax.axvspan(-width, width, color=EVENT, alpha=.45, linewidth=.8, label='Logged alarm on/off (± clock uncertainty)')
    top.axhline(threshold, color=INK, linewidth=1, linestyle='--', label=f'Attacker rule: {threshold:.0f} bytes')
    style(top, f'Packets around all {len(onsets)} held-out alarm changes', '', 'IPv4 packet length (bytes)')
    style(bottom, 'Mean traffic volume around the same changes', 'Seconds relative to the alarm change',
          'IPv4 bytes per second')
    top.set_ylim(0, 800)
    bottom.set_ylim(0)
    bottom.set_xlim(-span, span)
    fig.legend(*top.get_legend_handles_labels(), loc='outside upper right', ncols=4, frameon=False)
    save(fig, path, f'Volume uses {step} s bins. Alarm input was scheduled (simulated).')


def traffic_rate(session, path):
    width = (session.end_s - session.start_s) / len(session.labels)
    edges = session.start_s + width * np.arange(len(session.labels) + 1)
    fig, axes = plt.subplots(2, 1, figsize=(13, 6.4), sharex=True, layout='constrained')
    # Equal counts overlap exactly, so the second direction is dashed.
    for (direction, label, color), dash in zip(DIRECTIONS, ('-', (0, (3, 3)))):
        times, sizes = np.array([(t, n) for t, d, n in session.packets if d == direction]).T
        axes[0].stairs(np.histogram(times, edges)[0], edges, color=color, linewidth=2, linestyle=dash, label=label)
        axes[1].stairs(np.histogram(times, edges, weights=sizes)[0], edges, color=color, linewidth=2, linestyle=dash)
    for ax in axes:
        first = True
        for left, value in zip(edges, session.labels):
            if value:
                ax.axvspan(left, left + width, color=EVENT, alpha=.22, linewidth=0,
                           label='Window containing an alarm change' if first else None)
                first = False
        ax.set_ylim(0)
        ax.set_xlim(edges[0], edges[-1])
    style(axes[0], f'{session.assignment}: packets per {width:.0f} s window', '', 'Packets')
    style(axes[1], f'{session.assignment}: traffic volume per {width:.0f} s window',
          'Seconds since the first captured packet', 'IPv4 bytes')
    fig.legend(*axes[0].get_legend_handles_labels(), loc='outside upper right', ncols=3, frameon=False)
    save(fig, path, 'An alarm window without extra packets means the alarm shared a TCP packet with telemetry.')


def controls(result, path):
    models, post_hoc = result['test_models'], result['post_hoc_controls']
    rows = [('Packet-size rule (primary)', models['rule']['f1']),
            ('Timing and packet counts only', models['logistic_count_timing']['f1']),
            ('Schedule position only, no traffic*', post_hoc['schedule_position_reference']['pooled']['f1']),
            ('Random guess (mean of 1,000)', result['random_reference_f1']['mean']),
            ('Always "no event"', models['majority']['f1'])]
    fig, ax = plt.subplots(figsize=(9, 3.6), layout='constrained')
    names, values = zip(*rows[::-1])
    ax.barh(names, values, height=.55, color=PICO)
    for index, value in enumerate(values):
        ax.text(value + .012, index, f'{value:.2f}', va='center', color=INK)
    style(ax, 'Held-out F1 compared with references', 'F1 (1.0 is perfect)', '')
    ax.grid(axis='y', visible=False)
    ax.grid(axis='x', color=GRID, linewidth=.8)
    ax.set_xlim(0, 1.1)
    save(fig, path, '* Post hoc M14 control: learned from training/validation labels, uses no packets.')


def render(result, sessions, directory):
    """Write all figures; `sessions` come from review_baseline.load_sessions."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    test = [s for s in sessions if s.split == 'test']
    threshold = result['threshold_ip_bytes']
    timeline(test, threshold, directory / 'packet-size-timeline.png')
    zoom(test[0], threshold, directory / 'packet-size-zoom.png')
    event_centred(test, threshold, directory / 'event-centred.png')
    for session in test:
        traffic_rate(session, directory / f'traffic-rate-{session.assignment}.png')
    controls(result, directory / 'controls.png')

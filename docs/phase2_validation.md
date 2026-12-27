# M14: does the baseline really leak event information?

Status: **Gate 2 passed**, 2026-12-27, for the scheduled B0 workload. Team review pending.
No new hardware run was made. This reviews the physical Pico W recordings accepted
in [M12](M12-pi.md) and the frozen predictions from [M13](M13-baseline.md).

## Answer

M13 found every held-out alarm window with no false alarms. A score that perfect
could be a real leak or a mistake, so M14 tried to disprove it. It held up:

- The Pico sends about 343-byte packets for telemetry and 407-byte packets for
  alarms. If both are due together, TCP merges them into one 747-byte packet.
- All 60 held-out alarm changes were followed by a packet of at least 407 bytes,
  within 0.112 s (median 0.088 s). No other held-out packet was that large.
- The size difference comes from the application: alarm messages also carry
  `event_id` and `event_state` (`pico/telemetry.py`, `_publish`).

![Packet sizes and alarm changes](../results/figures/m14_baseline/packet-size-timeline.png)

![Traffic around each alarm change](../results/figures/m14_baseline/event-centred.png)

More figures: [60 s zoom](../results/figures/m14_baseline/packet-size-zoom.png),
[traffic rate test_01](../results/figures/m14_baseline/traffic-rate-test_01.png),
[traffic rate test_02](../results/figures/m14_baseline/traffic-rate-test_02.png),
[comparison with references](../results/figures/m14_baseline/controls.png).

## How we tried to disprove it

| Possible mistake | Check | Result |
|---|---|---|
| Files changed or mixed up | Rebuild all ten sessions: PCAP to metadata to windows and labels, and compare with the accepted dataset | No differences |
| Labels used as features | Only the 20 whitelisted size/timing columns are accepted; the rule reproduces its saved predictions from them | Passed |
| Same session in training and test | Unique session, schedule and seed per assignment | Passed |
| Choices made after seeing test labels | Freeze, then predictions, then label access, by saved timestamps | Correct order |
| Wrong metrics | Recompute all M13 models and 1,000 random references | Identical |
| Clock error | Largest held-out uncertainty is 0.046 s, against 5 s windows | Too small to matter; no ambiguous windows |
| Startup effects | First 15 s excluded | Passed |
| **Result only reflects the regular schedule** | See below | Real weakness in the workload, but it does not explain the result |

## Finding: the alarm schedule is predictable

Every M10 schedule has one alarm on/off pair per 40 s, always early in the cycle.
A guess from **window position alone, with no traffic**, therefore scores:

| Held-out result | F1 | Balanced accuracy |
|---|---:|---:|
| Packet-size rule (primary) | 1.000 | 1.000 |
| Timing and packet counts only | 0.879 | 0.892 |
| **Schedule position only, no traffic** | **0.696** | **0.839** |
| Random mean | 0.251 | 0.501 |

Random guessing therefore understates what someone who knows the schedule can do.
Two checks show that the size rule does not depend on this:

- M13 features contain no window position or time.
- Comparing only windows at the same place in the 40 s cycle (120 windows where
  both classes occur), the size rule makes 0 errors.

Rotating the labels in time drops F1 from 1.0 to a mean of 0.24. Whole-cycle
rotations still average 0.65, which is the same regularity showing up again.

**For M15 to M20:** report the schedule-position reference next to random guessing.
A defense cannot push a schedule-aware attacker below about 0.70 F1 on this
workload. Less regular schedules would need a new protocol revision and new sessions.

## Size and timing are separate leaks

The timing-only detector missed 13 of 60 alarm windows. All 13 had the usual
packet count, because the alarm shared a TCP packet with telemetry. Size still
exposed them. This supports testing padding (D1) and constant rate (D2) separately.

For M15, telemetry payloads in the 2026-12-25 recordings were 175 to 185 bytes and
alarms 241 to 247 bytes. The current `PADDING_TARGET_BYTES = 160` is too small for either. Padding
also will not hide two messages merged into one packet.

## Gate 2 decision

| Condition | Result |
|---|---|
| Evidence rebuilt without differences, including PCAP re-extraction | Pass |
| Frozen M13 rule: beats majority and random, pooled and in both sessions, and random 95th percentile (0.333) | Pass |
| Beats the schedule-position reference, pooled and in both sessions (added in M14) | Pass |
| Every held-out alarm change has a large packet, and no large packet is unexplained | Pass |

## Limits

- Alarm input was scheduled, not natural. Only two independent test sessions, one
  Pico and one network were used, so no confidence interval is claimed.
- The M14 controls were designed after the test labels had been opened. They can
  reveal problems, but they are not a new held-out test. Nothing was retuned.
- In `train_01`, one alarm packet reached the observer 4.5 s after its onset, in the
  next window. The device log shows it was published on time; the cause of the
  delay is unknown. It gives two label disagreements in training and none in test.
- `models.joblib` was hash-checked but not loaded, so logistic predictions were
  rescored, not regenerated. The primary rule was fully reproduced.

## Reproduce

Needs TShark and the private data directory. Do not commit that directory: its
session folders contain configuration files with credentials.

```bash
.venv/bin/python pc/review_baseline.py --data data --figures results/figures/m14_baseline
.venv/bin/python -m unittest discover -s tests -p "test_m14.py"
```

On Windows use `.venv/Scripts/python.exe`. The command exits with 0 only if Gate 2
passes, and writes [the aggregate evidence](../results/phase2_baseline_summary.json).

Verified on macOS with TShark: all 8 M14 tests passed. The full suite of 237 tests
gave 229 passed, 6 skipped and 2 failures unrelated to M14: this Python has no
`tkinter` (`test_experiment_gui`), and one `test_experiment_control` test compares
`/var` with `/private/var`.

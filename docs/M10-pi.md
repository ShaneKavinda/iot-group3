# M10 — Repeatable workload and private ground truth

Status: **Complete.** Physical scheduled run and replay passed evidence review
on 2026-12-24. Owner: Codex (implementation/audit), Shane (physical runs).

## Accepted physical run and replay

| Evidence | First run | Replay |
|---|---|---|
| Run folder under `data/experiments/` | `20261224T140441_870339Z` | `20261224T141929_867316Z` |
| Device session | `516c989f898b7d55` | `37fd40b2a7e095fa` |
| Audit | Pass, no errors | Pass, no errors |
| Valid real sensor samples | 656 | 656 |
| Sensor sample span | 655.992 s | 655.992 s |
| Messages attempted / received | 161 / 161 | 161 / 161 |
| Actual alarm transitions | 30 (15 activation/clearing pairs) | 30 (15 activation/clearing pairs) |
| Paired clock markers | 130 | 131 |
| Clock uncertainty | 38.8474 ms | 30.2552 ms |
| Estimated device/host drift | -17.4803 ppm | -16.4411 ppm |
| Configuration restored | Yes | Yes |

Both runs used byte-identical seed-31 schedules with SHA-256
`3229b58ce2e84dd06dbc7bce4364a8835afb258e6d72cbb0c05bb66ef6170049`,
632 s analysis, 15 s warm-up, 652 s scheduled total, ON/OFF thresholds
23.5/22.5 degrees C, and identical deployed-source hashes. These observed
settings differ from the illustrative 600 s example below. Corresponding
step IDs and transition states match; device-relative actual onsets differ
by at most 5 ms. This is replay timing variation, not network notification latency.

The existing audit was rerun on both bundles and returned exit code 0 without
changing acceptance rules. Each private `m10-summary.json` and `events.jsonl`
was regenerated from saved raw records. Markers bracket the analysis interval;
uncertainty is below the 0.5 s requirement. Delivery has no failed, missing,
duplicate or unexpected IDs. No reconnect, traceback or memory exhaustion was
recorded. Minimum sampled heap was only 160 bytes in each run and remains a
headroom limitation. Physical tick rollover was not observed; host tests cover it.

Reviewed summary: [results/m10_summary.json](../results/m10_summary.json).
These are physical device runs with **simulated alarm inputs**, not new
real-demo observations. M11 packet capture is separate; this sign-off measures
the PC clock mapping required for later capture alignment, not an already
collected Phase 2 packet dataset. Gate 2 is not passed by M10 alone.

## Run from the GUI

1. Launch `run_experiments.cmd` with the existing provisioned board, broker and
   client configuration. Close other serial monitors.
2. Select workload **scheduled**, analysis duration **600 s**, seed **31**, and
   **15 episodes**. Set the desired ON/OFF thresholds in degrees C. The generated
   high input is ON + 1 C; low input is OFF - 1 C. Both must fit the provisioned
   sensor bounds. Leave source upload selected for the first run of this version.
3. Leave the replay path empty to generate a schedule, or select a previously
   stored `events_private/schedule.json` to replay it. Replay requires matching
   ON/OFF thresholds and analysis duration; seed/episode fields are ignored.
4. Start the experiment. Real BMP280 reads continue at 1 Hz; the stored input
   drives the existing three-sample filter, hysteresis, LED and B0 publication
   paths. The scheduled input is simulated, even though the sensor, board and
   network are physical. No manual heating is needed in this mode.
5. A 600 s analysis schedule adds 15 s warm-up and 5 s tail; the runner captures
   at least another 2 s between publication slots, then drains the subscriber
   for 15 s and restores the original board configuration. Setup adds time too.
6. Review `summary.json` and `events_private/m10-summary.json`. M10 uses a
   separate evidence audit; the real-demo LED observation form is disabled.

Select **real-demo** for ordinary physical sensor-controlled alarms. The runner
explicitly stages `EXPERIMENT_SCHEDULE_FILE = None` for that run and restores
the exact original configuration afterward.

## CLI schedule generation and replay

The CLI invocation below is illustrative; the accepted physical runs above used
the GUI. Start the provisioned broker and deploy all current `run_m09.SOURCES`
(nine files, including `experiment_workload.py` and `defense.py`) first, or use GUI source upload.

```powershell
$m10Stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$m10Schedule = "data/m10_schedules/$m10Stamp-seed31.json"
$m10Run = "data/experiments/m10-$m10Stamp"
.\.venv\Scripts\python.exe pc/generate_schedule.py --seed 31 --duration-s 600 --episodes 15 --on-c 22.5 --off-c 22.0 --output $m10Schedule
.\.venv\Scripts\python.exe pc/run_m09.py --port COM8 --schedule $m10Schedule --duration-s 622 --on-c 22.5 --off-c 22.0 --output $m10Run
.\.venv\Scripts\python.exe pc/m10_evidence.py --output $m10Run
```

The generator refuses to overwrite a stored schedule. Replay uses its complete
realized steps and exact SHA-256 digest, not a second random generator on the
Pico. Each episode has randomized onset spacing and 8–12 s high input, with at
least 6 s between alternating steps. Schedules are versioned and bounded to
100 episodes / 64 KiB. Invalid real sensor reads are not replaced with plausible
synthetic readings; the evidence audit rejects invalid/incomplete sensor logs.

## Private records and alignment

| File | Meaning |
|---|---|
| `manifest.json` | Deployed source hashes, origin, schedule seed/hash and timing |
| `events_private/schedule.json` | Exact replayed steps, seed, thresholds, analysis/warm-up duration |
| `events_private/device-private.jsonl` | Ready, planned step, real/input/processed sample, actual event, USB marker records |
| `events_private/host-clock.json` | Paired PC monotonic/epoch anchor, anchor uncertainty and final wall-clock change |
| `events_private/sync.jsonl` | Paired USB sends/replies, nonce, device elapsed time/ticks and host round-trip times |
| `events_private/sync-unanswered.jsonl`, `sync-unmatched.jsonl` | Missing/late marker diagnostics, when present |
| `events_private/m10-summary.json` | Reconciliation, clock mapping, uncertainty, rollover checks and errors |
| `events_private/events.jsonl` | Aligned actual onsets only after a passing evidence audit; empty on failure |

All records remain under gitignored `data/`. The private serial logs include
raw real temperature/pressure, injected input and processed temperature with
explicit units. The MQTT schema is unchanged; scheduled processed temperatures
are simulated values and must not be presented as real sensor measurements.

`M10_EVENT` is recorded immediately after the LED command and before bulk serial
logging; it references the actual threshold transition and the forthcoming shared
publisher event ID. Planned steps alone are never treated as actual ground truth.
Event records include session/event IDs, origin `simulated`, seed, schedule hash,
planned time, applied step ID, device ticks and trigger reference.

The host sends numbered USB markers every 5 s through its existing capture
connection. The normal application polls stdin during short sleep slices and
echoes its unwrapped elapsed time and ticks. No REPL command or soft reset is
used for synchronization. Tick increments use `ticks_diff`; the reported tick
period permits independent rollover verification. Sampling and MQTT operations
can delay replies; such delay increases the measured round-trip uncertainty.

The mapper interpolates between first/last marker midpoints and checks all
intermediate residuals. Its conservative uncertainty allowance is maximum
half-round-trip + maximum residual + PC anchor uncertainty + absolute measured
wall-clock change. Marker times must increase, imply drift within 5000 ppm,
and bracket the complete analysis interval. This is a plausibility bound and
measured mapping, not a statement of hardware clock accuracy. The audit requires
uncertainty <= 0.5 s; otherwise usable-looking aligned event labels are removed.
No Pico tick value is interpreted directly as a PC timestamp or epoch.

Physical demo observations remain separate: existing real-demo manifests use
`event_origin=real-demo`; M09 observer reports document visible LED behavior.
Scheduled logs must never inherit those observations as proof of physical events.

## Verification and physical acceptance

Host tests replay a complete virtual 600 s schedule through the real loop,
filter/hysteresis and publisher, test deterministic replays, repeated tick wraps,
invalid sensor input, clock drift/uncertainty, missing alarms, USB parsing and
staging/cancellation rollback. These tests are synthetic and establish no
physical USB timing bound, firmware compatibility or visible LED result.

Implementation verification: 157 host tests passed (nine opt-in skips), all four
desktop smoke tests passed, and the schedule-generator CLI produced the expected
620 s realized schedule for a 600 s analysis interval. Syntax and whitespace
checks passed. The 12 M10-specific tests include deterministic full-run replay,
clock-failure label suppression and serial/staging cleanup.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_m10*.py -v
```

For future M10 acceptance runs, collect a scheduled physical run and a replay of
the saved schedule. Confirm real sensor sampling, actual-versus-planned
activation/clearing, receipt IDs, configuration restoration and passing clock
audits for both runs. Save session IDs and measured uncertainty; timing may vary
between physical replays and must be reported rather than forced to equality.
Use the existing fresh-hardware-boot procedure. Do not treat this implementation
as M11 packet-capture or metadata-extraction completion.

The USB implementation follows the MicroPython 1.29.0
[poll/ipoll API](https://docs.micropython.org/en/v1.29.0/library/select.html),
[stdin stream](https://docs.micropython.org/en/v1.29.0/library/sys.html), and
[wrapping tick APIs](https://docs.micropython.org/en/v1.29.0/library/time.html).

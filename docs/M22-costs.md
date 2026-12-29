# M22 cost accounting

Status: **M22 complete**, 2026-12-29. The independent rebuild passed for all
32 sessions and eight matched blocks with `ok: true`,
`milestone_complete: true`, zero errors and exit code zero.

This analysis uses all 32 accepted M20 sessions, grouped into eight matched
schedule blocks. It implements [M22-plan.md](M22-plan.md) and the explicit rules
in [m22_protocol.json](../experiments/m22_protocol.json). It does not collect
new data, fit models or change the M19–M21 evidence.

## Run and reproduce

From the repository root in PowerShell, with the existing dependencies and
Wireshark installation available:

```powershell
.venv\Scripts\python.exe pc/run_m22.py --state data/m20_collection/state.json --dataset data/phase4_dataset_v1 --output data/m22_analysis_v2
.venv\Scripts\python.exe pc/check_m22.py --run data/m22_analysis_v2 --output results/m22_summary.json
```

The analyzer refuses to overwrite an existing output directory. Once this saved
run exists, execute only the second command to independently reproduce it.
For a new analysis, choose a new output directory and retain earlier evidence.
Both commands need read access to preserved experiment logs and packet captures;
restricted execution environments may require permission to read those files.
The analyzer runs offline and does not change Windows network settings.

The audit must return exit code zero with `ok: true` and
`milestone_complete: true`. It creates a temporary private rebuild, re-extracts
all 32 original captures, regenerates cost records, and compares them with the
sealed report. It also checks source, rule, input and dependency bindings.

The private run contains `protocol.json`, `cost-report.json`,
`analysis-manifest.json`, seals and per-session fresh capture reviews. Each
record links to the M20-sealed artifacts and to the M22 receipt-file hash.
`cost-report.json` retains per-event latency observations and matched-block
overhead records for later M23 comparisons. Keep those identities and raw
logs private. The public [audit summary](../results/m22_summary.json) contains
per-mode aggregates and provenance hashes.

## Interpret the scopes correctly

**Bandwidth:** the primary interval is `[15, 615)` seconds after the first
selected Pico SYN, matching M21's frozen 600-second feature interval. Sum IPv4
total lengths of all observed Pico-to-broker packets, including TCP ACKs and
retransmissions. Count repeat transmissions as observed, and include headers.
The secondary whole-capture total includes connection setup and closure. These
are PC-capture observations, not Ethernet framing, Wi-Fi airtime or unobserved
packets lost before reaching the capture point.

For each defense, pair its bytes with B0 from the same reserved block, schedule,
split and interval. The paired percentage is
`100 * (mode_bytes - B0_bytes) / B0_bytes`. Mean paired percentages and the ratio
of summed bytes have different denominators; both are labeled separately.
Negative overhead is retained. Per-session values and ranges are descriptive,
not population confidence intervals.

**Latency:** join actual M10 threshold transition IDs with subscriber receipts.
Use the affine USB device-to-PC mapping and host clock anchor, rather than
planned schedule times or USB-log arrival times. Include actual onsets within
the primary interval, even if the corresponding receipt arrives after its end.
Latencies are in milliseconds. Each observation carries a symmetric bound from
its recorded clock uncertainty plus one microsecond for receipt timestamp
resolution. Small negative estimates inside that bound remain visible; larger
causality violations fail. Median and linear p95 describe the observations.
Bounds describe clock calibration uncertainty, not statistical confidence or
an independently measured network-delay error. No event/window bootstrap is used.

**Reliability and heap:** counts cover the full device session, including warmup
and tail, rather than the primary bandwidth interval. A sent genuine message
means a logged `publish` call returned; a valid subscriber receipt establishes
delivery. QoS 0 call return alone is not delivery confirmation. Telemetry and
alarm messages both carry readings, but receipt logs contain no distinct sample
IDs. Report sampled valid real BMP280 readings separately from delivered
reading-bearing messages; unique delivered sample counts remain null. Published
temperature values follow the simulated workload, not the private real readings.

An event-ID bijection establishes that every recorded transition has exactly
one delivered alarm. Missing/duplicate events and explicit queue drops are
counted; a separate firmware merge counter is unavailable. Runtime restart
detection uses workload startup records and independently verified continuous
device ticks. Missing reset-cause/crash instrumentation remains null; an initial
watchdog boot flag is not counted as a runtime reset. The heap minimum combines
sample and diagnostic records, and does not measure transient allocation peaks.

The data deliberately contains accepted healthy runs. Excluded attempts and M18
outage/stall recordings remain separate, so these counts do not estimate general
deployment failure rates. No measured energy or radio-power claim is made.

## Receipt provenance and validation

M20's accepted manifests did not hash `receipts.jsonl`. M22 seals their current
bytes without modifying M20. Every receipt's timestamp and identity must also
match the already sealed subscriber log, and its payload length must match the
sealed device publication log. A later receipt-file change fails the M22 audit,
including changes that leave numerical aggregates unchanged.

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -p test_m22.py -q
.venv\Scripts\python.exe -m unittest discover -s tests -q
```

`data/m22_analysis_v1/` is retained as a failed partial analysis: the first
attempt encountered M11's exact string epoch at the latency boundary. The
corrected implementation accepts that representation and writes the completed
analysis to `data/m22_analysis_v2/`. This was a host analysis failure, not a
failure of a physical recording. M23 owns consolidated privacy/cost figures.

## Saved cost observations: 2026-12-29

The saved analysis covers eight sessions per mode and eight matched schedule
blocks. These values describe that accepted collection:

| Mode | Mean observed IPv4 bytes / 600 s | Mean paired overhead vs B0 | Event median / p95 (ms) | Minimum sampled heap (bytes) |
|---|---:|---:|---:|---:|
| B0 | 64,414 | 0.00% | 89.74 / 103.09 | 64 |
| D1 | 84,375 | +30.99% | 85.95 / 101.23 | 96 |
| D2 | 52,286 | −18.83% | 3,048.99 / 5,034.62 | 21,328 |
| D3 | 67,680 | +5.07% | 3,051.41 / 5,034.24 | 21,456 |

Each mode contributes 240 calibrated event latencies, with per-session and
per-event uncertainty retained in the private report. Latency values are point
estimates; consult the clock bounds before interpreting small differences.
Maximum recorded uncertainty, including receipt resolution, is 173.55 ms for
B0, 65.75 ms for D1, 63.90 ms for D2 and 62.69 ms for D3.
The low B0/D1 sampled heap is retained as observed, without changing frozen
firmware or treating samples as measurements of transient allocation peaks.

Each mode recorded 4,984 valid real sensor samples across its eight complete
sessions. B0/D1 each delivered 1,232 of 1,232 logged sent messages; D2/D3 each
delivered 992 of 992. Every mode accounts for all 240 recorded events with one
alarm receipt each, no queue drops and no detected runtime restarts or
reconnects. These are counts from accepted healthy runs, not deployment failure
probabilities. The explicit merge, independent crash and distinct delivered
sample counters remain unmeasured, as documented above.

Validation: all 16 focused M22 tests passed; the full suite ran 423 tests with
13 skips and no failures. Python compilation and CLI help checks also passed.

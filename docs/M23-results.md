# M23 reproducible comparison results

Status: **M23 complete**, 2026-12-30; **Gate 4 passed**. The
[independent audit](../results/m23_summary.json) reports `ok: true`,
`milestone_complete: true`, `gate4_passed: true`, zero errors and exit code zero.

M23 combines the frozen M21 attacker evaluation and M22 cost accounting without
refitting models, changing predictions, collecting data or modifying measurement
seals. The comparison rules are in
[m23_protocol.json](../experiments/m23_protocol.json); the scope and exit criteria
are in [M23-plan.md](M23-plan.md).

## Generate and reproduce

From the repository root in PowerShell, using the existing pinned environment:

```powershell
.venv\Scripts\python.exe pc/run_m23.py --m21 data/m21_analysis_v1 --m22 data/m22_analysis_v2 --output data/m23_analysis_v4 --public-output results/m23
.venv\Scripts\python.exe pc/check_m23.py --run data/m23_analysis_v4 --output results/m23_summary.json
```

The first command refuses existing output directories. For the saved run, use
only the second command; choose new private and public directories for another
analysis. Both commands freshly audit M21 and independently rebuild M22 from
original captures. They need preserved local evidence and Wireshark; they run
offline without changing network settings or contacting hardware.

The private run seals its protocol, keyed session comparisons, anonymous report,
upstream audits and analysis manifest. The manifest records exact invocation,
Git revision/dirty state, source/input/output hashes and dependency versions.
The checker verifies bindings and rebuilds comparisons, public tables and all
six PNG/SVG figure families in a temporary private directory. Figures have fixed
SVG identifiers and no changing creation dates; their bytes must reproduce
under the recorded rendering environment. No success is inferred from old audit
flags. Only a fresh passing check sets `milestone_complete` and `gate4_passed`.

The initial `data/m23_analysis_v1/` attempt is retained. It stopped because Git's
Windows CRLF checkout conversion changed source hashes. For each affected file,
the LF representation was verified against its original sealed hash before
restoring those exact bytes. No scientific source content or evidence seal was
changed. Targeted [.gitattributes](../.gitattributes) rules preserve those bytes
and M23 sources on later checkouts. A remaining hash mismatch must be investigated,
not resealed or bypassed.

The second attempt, `data/m23_analysis_v2/`, is also retained: the sandbox
blocked a preserved broker-log read during the fresh M22 audit. Later runs
use approved access to the original local logs and captures. Restricted
environments may likewise require read permission for the saved experiment
artifacts; do not omit their validation to work around an access failure.

The v3 comparison successfully generated the numeric results. Visual review
found overlapping tradeoff labels, so its outputs were archived under
`data/m23_analysis_v3/public/` and v4 was generated with corrected labels and
separated held-out session markers. Earlier runs remain superseded evidence;
their manifests were not rewritten. V4 is the accepted final analysis. The
superseded v3 checker failed after its public outputs were archived; this is
not a failure of the physical recordings or of the final v4 comparison.

## Outputs and interpretation

Public artifacts under `results/m23/` contain aggregate metrics, anonymous
session values and figures. Raw labels, session/block identities, private paths,
raw timestamps and per-event records stay private. JSON retains confusion counts,
prevalence, exclusions, reliability denominators, null counters and clock bounds.
CSV tables provide compact inference and cost views.

Inference always uses the two held-out sessions per mode. Costs have two views:
all eight accepted sessions per mode, and only the two held-out sessions. The
tradeoff plots use the latter, with B0 paired within the same held-out block.
Bandwidth counts observed outbound IPv4 bytes including ACKs/retransmissions
over the frozen 600-second interval. Heap and reliability cover whole sessions.
Mean paired overhead and ratio-of-total-bytes overhead are distinct quantities.

Privacy gain is `100 * (B0 metric - defense metric)` in percentage points for
F1 and balanced accuracy, retaining negative values. Each mode keeps its
validation-selected primary; feature groups, majority, schedule-position and
random references remain visible. Random-draw summaries describe random guesses,
not confidence intervals across sessions.

The saved comparisons give the following held-out view. Each mode has two
sessions, 240 inference windows and 60 latency observations. Overhead is the
mean of the two test-block percentages relative to matched B0.

| Mode | Primary F1 | Balanced accuracy | F1 reduction (pp) | Balanced-accuracy reduction (pp) | IPv4 overhead | Latency median / p95 (ms) |
|---|---:|---:|---:|---:|---:|---:|
| B0 | 1.0000 | 1.0000 | 0.00 | 0.00 | 0.00% | 87.85 / 96.45 |
| D1 | 1.0000 | 1.0000 | 0.00 | 0.00 | +30.86% | 84.50 / 97.46 |
| D2 | 0.3295 | 0.5000 | 67.05 | 50.00 | -18.97% | 2,060.59 / 5,033.19 |
| D3 | 0.4000 | 0.5000 | 60.00 | 50.00 | +4.88% | 2,065.77 / 5,029.19 |

The all-session view has eight sessions and 240 latency observations per mode:

| Mode | Mean IPv4 bytes / 600 s | Mean paired overhead | Latency median / p95 (ms) | Minimum sampled heap (bytes) | Delivered / sent | Delivered events / actual |
|---|---:|---:|---:|---:|---:|---:|
| B0 | 64,414 | 0.00% | 89.74 / 103.09 | 64 | 1,232 / 1,232 | 240 / 240 |
| D1 | 84,375 | +30.99% | 85.95 / 101.23 | 96 | 1,232 / 1,232 | 240 / 240 |
| D2 | 52,286 | -18.83% | 3,048.99 / 5,034.62 | 21,328 | 992 / 992 | 240 / 240 |
| D3 | 67,680 | +5.07% | 3,051.41 / 5,034.24 | 21,456 | 992 / 992 | 240 / 240 |

Maximum recorded clock uncertainty is 173.55 ms across all sessions and
65.75 ms in the held-out subset. These are calibration bounds, not confidence
intervals; differences of a few milliseconds between modes are not established
network-delay improvements. Every session has its own bounds in the evidence.

Figures: [inference](../results/m23/inference.png),
[bytes and overhead](../results/m23/bytes_overhead.png),
[latency distributions](../results/m23/latency.png),
[heap](../results/m23/heap.png), [reliability](../results/m23/reliability.png),
[held-out tradeoffs](../results/m23/tradeoffs.png). Each has an adjacent SVG.
Machine-readable evidence: [comparison JSON](../results/m23/comparison.json),
[inference CSV](../results/m23/inference.csv), [cost CSV](../results/m23/costs.csv).

D1's unchanged inference despite padding must be reported as observed. D2's
lower bytes do not establish energy savings and must be weighed against delayed
alerts. D3's always-positive primary has balanced accuracy 0.5; its nonzero F1
does not establish discrimination. The schedule-position control demonstrates
residual predictability from the workload design beyond the traffic models.

## Limitations and validation

Two held-out sessions per mode support descriptive comparisons, not population
confidence intervals or window/event bootstrap claims. Workload onset labels are
simulated, and PC captures are an on-path observer proxy. Clock bounds describe
calibration uncertainty, not statistical confidence; small latency differences
must be interpreted against them. Sampled heap does not measure allocation
peaks. Missing distinct-sample, merge and crash counters remain unmeasured.
Accepted healthy recordings do not establish deployment failure rates. Energy,
radio power and Wi-Fi airtime are unmeasured. No new hardware validation is claimed.

```powershell
.venv\Scripts\python.exe -m compileall -q pc/m23_comparison.py pc/run_m23.py pc/check_m23.py pc/plot_m23.py tests/test_m23.py
.venv\Scripts\python.exe -m unittest discover -s tests -p test_m23.py -q
.venv\Scripts\python.exe -m unittest discover -s tests -q
```

All six focused M23 tests passed. The full host suite ran 429 tests with
13 skips and no failures. Syntax checks passed.

Synthetic checks cover matched joins and scopes, signed privacy gain, negative
overhead, retained nulls and primaries, missing/duplicate evidence, fresh upstream
audits, source/version/input/output tampering, overwrite refusal, public output
privacy, headless figure creation and deterministic rendering. The independent
v4 check freshly audited M21/M22 for all 32 recordings and rebuilt the private
comparisons and all 15 public artifacts, including every PNG/SVG, with identical
hashes. The public-output scan found no private session/block/schedule identities,
private paths, raw timestamps or per-event records. All six figures were visually
reviewed. Analysis revision is `m23-comparison-v1`, based on Git
`a216e762a524ad2afedd467fb76acde2139ba5f1` with a dirty working tree;
the audit records exact implementation hashes and installed versions.

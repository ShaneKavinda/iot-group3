# Completed real-sensor demo collection: 2026-12-30

All four new runs completed their 90-second recordings and passed original and
fresh capture-quality audits. Each produced 15 prediction windows over
`[15,90)` seconds after the Pico SYN. This collection is separate from the
earlier stopped runs. Original files, model artifacts and verification flags
were preserved. These descriptive observations do not replace M23 evaluation.

## Main findings

D3 shows the strongest over-triggering pattern, but D2 also produces surplus
positive windows relative to the two logged transitions. The selected primary
detector differs by mode; the rule row is not the selected D2 primary.

| Mode | Frozen primary | Positive windows / 15 | Logged activation / clearing | Alarm receipts in analysis interval |
|---|---|---:|---:|---:|
| B0 | Rule | 2 | 1 / 1 | 2 |
| D1 | Rule | 2 | 1 / 1 | 2 |
| D2 | Combined logistic | 4 | 1 / 1 | 2 |
| D3 | Rule, constant positive | 15 | 1 / 1 | 2 |

B0 and D1's positive windows coincide with their two receipt-bearing windows.
D2 has four positive windows without a receipt in those same windows; its two
receipt-bearing windows are predicted negative. Fixed-rate delivery can move
a receipt into a later window than the actual onset. This correspondence is
not an onset confusion matrix. Four positive windows versus two logged
transitions nevertheless shows D2 also over-triggering relative to recorded events.

D3 predicts a transition in every window, including 13 windows without an alarm
receipt. Its primary was already a constant-positive rule in frozen M21
selection; these outputs do not track the warming/cooling cycle. Describing
the defense as fooling the model should retain that existing detector
degeneracy. This does not establish that D3 eliminates all event leakage.

| Mode | Rule positives | Count/timing logistic | Size logistic | Combined logistic |
|---|---:|---:|---:|---:|
| B0 | 2 | 2 | 2 | 2 |
| D1 | 2 | 2 | 2 | 2 |
| D2 | 15 | 3 | 13 | 4 |
| D3 | 15 | 5 | 15 | 5 |

No models were reselected or retrained. Real manual warming differs from the
simulated training workload, and there is only one run per mode. The runs lack
M10 device/PC clock calibration: onset accuracy, precision/recall/F1 and
actual-onset latency remain unmeasured. Receipts annotate delivery, not onsets.

## Verification

All captures contain verified TLS traffic and report zero capture drops. All
60 saved feature vectors and every detector prediction reproduce exactly from
freshly extracted packet metadata. Capture quality and strict live replay are
distinct checks:

| Mode | Capture audit | Matching feature / prediction windows | Live minus saved SYN timestamp | Original strict replay |
|---|---|---:|---:|---|
| B0 | Pass | 15 / 15 | 0 ns | Pass |
| D1 | Pass | 15 / 15 | +100 ns | Fail |
| D2 | Pass | 15 / 15 | +100 ns | Fail |
| D3 | Pass | 15 / 15 | +100 ns | Fail |

Waiting for completion resolved the earlier lifecycle failures. It did not
resolve exact equality of the two capture streams' SYN timestamps. The 100 ns
differences did not change any reconstructed feature or prediction here.
Their cause is not established by this analysis. Original strict replay flags
remain failed; no tolerance was introduced and no recordings were resealed.

## Observed costs and delivery

| Mode | Outbound IPv4 bytes `[15,90)` s | Whole-session delivered / returned messages | Whole-session alarm receipts | Minimum sampled heap (bytes) |
|---|---:|---:|---:|---:|
| B0 | 7,268 | 20 / 20 | 2 | 1,056 |
| D1 | 9,588 | 20 / 20 | 2 | 176 |
| D2 | 6,428 | 18 / 18 | 2 | 55,872 |
| D3 | 8,460 | 18 / 18 | 2 | 55,808 |

Bytes include observed outbound IPv4 ACKs and retransmissions. Different manual
workloads make byte differences unpaired observations, not controlled overhead
estimates. No missing, unexpected or duplicate messages were found by joining
unique valid receipts to returned publish calls. Each trace records one
activation, one clearing and configuration restoration. Sampled heap does not
measure transient allocation peaks. Energy is unmeasured. Logged LED commands
are not an independent physical observer record.

## Figures and reproduction

- [Prediction timelines](../results/live_demo_completed_20261230/prediction_timeline.png): all detectors and receipt annotations on the SYN clock.
- [Temperature and transitions](../results/live_demo_completed_20261230/temperature_transitions.png): physical processed temperatures on the separate device clock.
- [Prediction, traffic and delivery comparison](../results/live_demo_completed_20261230/comparison.png).
- [Summary JSON](../results/live_demo_completed_20261230/summary.json) and [CSV](../results/live_demo_completed_20261230/summary.csv). Each figure also has an adjacent SVG.

The private collection explicitly selects the four new runs. The current
`data/live_demo_completed_analysis_v2/` retains fresh audits, diagnostic packets,
per-window comparisons and input/source/output hashes. Earlier analyses remain
preserved. Reproduce into new directories from the repository root:

```powershell
.venv\Scripts\python.exe pc/analyze_live_demo.py --collection data/live_demo_completed_collection_20261230.json --output data/live_demo_completed_reproduction --public-output results/live_demo_completed_reproduction
.venv\Scripts\python.exe -m unittest discover -s tests -p test_live_demo_analysis.py -q
```

Existing output directories are refused. Original captures and frozen models
must be available locally; analysis is offline and starts no hardware. The
earlier `results/live_demo_20261230/` includes stopped runs and is not pooled
here. M23 results remain unchanged. At this analysis stage M26 was still open.
The subsequent [M26 preparation](M26-preparation.md) uses accepted historical
physical evidence and controlled comparisons, with this recent collection as
qualified supplementary evidence. Its failed strict replay flags remain unchanged.

Validation: syntax checks and four focused analysis tests passed. The full host
suite ran 446 tests with 13 skips and no failures (exit code zero). Regenerating
all three PNG/SVG figure pairs produced identical hashes, and the saved analysis
source bindings match the final implementation.

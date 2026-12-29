# M21 evaluation workflow

Status: **M21 complete**, 2026-12-29. Independent audit passed with
`ok: true`, `milestone_complete: true`, no errors and exit code zero.

M21 trains separate metadata attackers for B0, D1, D2 and D3 using the accepted
M20 dataset. The prospective choices are in
[m21_protocol.json](../experiments/m21_protocol.json); the scope is in
[M21-plan.md](M21-plan.md). No hardware collection is needed.

## Run from the repository root

Use the existing project environment and keep the M20 evidence unchanged:

```powershell
.venv\Scripts\python.exe pc/run_m21.py select --dataset data/phase4_dataset_v1 --output data/m21_analysis_v1
.venv\Scripts\python.exe pc/run_m21.py freeze --run data/m21_analysis_v1
.venv\Scripts\python.exe pc/run_m21.py predict --run data/m21_analysis_v1
.venv\Scripts\python.exe pc/run_m21.py score --run data/m21_analysis_v1
.venv\Scripts\python.exe pc/check_m21.py --run data/m21_analysis_v1 --output results/m21_summary.json
```

These are implemented CLI commands. Selection creates a new directory and
refuses overwrites. It reads training and validation labels only. All four
modes are selected and frozen together. `predict` commits predictions for every
test feature row before `score` can read any test labels. The final scorer
excludes frozen ambiguous windows and uses the same metric conventions for all
models and references. There is no refit on validation or test data.

The audit must return exit code zero with `ok: true` and
`milestone_complete: true`. It checks frozen artifacts, regenerates predictions,
and recomputes validation and held-out reports. The audit does not select or
refit models. Repeating `predict`, `score` or the audit verifies/reproduces the
same bound artifacts. Sources and installed dependency versions must still
match the original selection.

## Retain evidence and the test boundary

The private run directory contains:

- `protocol.json`, `search.json`, `validation.json`: prospective design and
  validation-only candidate evaluation.
- `models.joblib`, `selection.json`, `lock.json`: per-mode fitted models,
  preprocessing, thresholds, training priors and frozen source/version bindings.
- `test-predictions.json`, `prediction-commit.json`: committed predictions for
  all modes, including fixed-seed random draws and schedule-position controls.
- `test-label-access.json`, `test-report.json`, `score-commit.json`: the first
  scoring access record and reproducible held-out reports.

Artifacts have SHA-256 seals and are immutable. Failed stages retain partial
evidence. Fix setup errors before test scoring; do not overwrite or reseal a
failed run to bypass checks. A partial write without a valid seal requires
investigation rather than automatic acceptance.

The persistent ledger in `data/m21_test_access/` binds the dataset to one scored
run. After first test-label access, selection and freezing are blocked, including
selection into a different directory. Do not remove the ledger to retune: a new
scientific selection requires fresh held-out recordings and a protocol review.
Synthetic tests use isolated datasets and ledgers. Keep models, predictions,
labels, raw evidence and split metadata private. The tracked audit summary
contains aggregate and anonymous per-session metrics, not individual labels.

## Models, references and interpretation

Each mode uses the same bounded M13 search: a threshold rule detector and
logistic regression for count/timing, size and combined metadata. Training alone
fits median imputation and scaling. Validation chooses thresholds and C values,
with fixed F1/balanced-accuracy/false-positive-rate ranking and deterministic
ties. The primary detector is selected between the rule and combined logistic
model, before test scoring. All feature groups are reported regardless of which
model wins selection.

Majority and fixed-seed Bernoulli random references use the mode's training
labels. The separate M14 schedule-position control estimates onset frequency
at each window position from training labels and selects a positive-rate cutoff
using validation F1. It receives no private realized schedule or test labels
during prediction. Schedule position and identifiers never enter traffic models.
If ambiguity leaves a position with no training support, the control fails
explicitly instead of inventing a frequency.

Report precision, recall, F1, false-positive rate, balanced accuracy, confusion
counts, prevalence and exclusions, pooled and for each held-out session. There
are only two independent test sessions per mode. Show both sessions; do not
bootstrap windows or present random-draw quantiles as session confidence
intervals. Count/timing includes packet and burst counts and is not strictly
timing-only. Size includes traffic-volume totals as declared in M13.

The labels describe actual activation/clearing onsets under the simulated
workload, not continuous alarm state. PC captures are a proxy for an on-path
observer. Weak results remain valid evaluation outcomes; they are not permission
to tune against test labels or proof of general privacy. Cost accounting remains
M22 and consolidated privacy/overhead comparisons remain M23.

## Verification

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -p test_m21.py -q
.venv\Scripts\python.exe -m unittest discover -s tests -q
```

The focused tests use synthetic four-mode data and do not access the real test
labels or modify the accepted M20 dataset.

## Saved evaluation: 2026-12-29

The commands above produced `data/m21_analysis_v1/` using the accepted dataset
manifest `dc294b8cb4b0e0a1888b7db950dc89de13b0ae230b56b5aeee9a4169a57cdce0`.
Each mode used 480 training, 240 validation and 240 held-out windows. The actual
dataset has no ambiguous windows. The analysis protocol hash is
`94cdf4486ede79fbc1f9d3246e0f2756856f8efaf12cb5c155bd0cee3a9165d4`.
All mode choices were frozen and predictions committed before scoring.

| Mode | Validation-selected primary | Held-out F1 | Balanced accuracy |
|---|---|---:|---:|
| B0 | Rule | 1.0000 | 1.0000 |
| D1 | Rule | 1.0000 | 1.0000 |
| D2 | Combined logistic | 0.3295 | 0.5000 |
| D3 | Rule (always positive) | 0.4000 | 0.5000 |

The D3 primary predicts every window positive; its F1 is not evidence of
discrimination. D2's primary remains the validation choice even though another
detector has higher held-out F1. The schedule-position reference has held-out
F1 0.6747 and balanced accuracy 0.8278 in each mode. These controls matter when
interpreting fixed-window inference results. Detailed per-group, reference and
per-session results are retained in the private reports; the final public audit
summary is [results/m21_summary.json](../results/m21_summary.json).
The audit regenerated all frozen predictions and reproduced validation and
held-out metrics without refitting or selecting models.

Host validation: 11 focused tests passed; the full suite ran 407 tests with 13
skips and no failures. No M20 artifacts were changed or resealed, and no new
physical recordings were needed for this analysis.

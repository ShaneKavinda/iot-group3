# M13 implementation plan: baseline event inference

Status: **Implemented and measured; M13 complete on 2026-12-26.**
Acceptance: [implemented workflow and results](M13-baseline.md) and
[reviewed aggregate evidence](../results/m13_summary.json). M14 and Gate 2 remain pending.
Planning owner: Codex, 2026-12-25. Dependency: accepted M12 dataset.
Scope update: the separate [alarm-delivery proof of concept](natural_alarm_delivery_poc.md)
is implemented and measured using host receipt-time labels on archived physical
data. This plan retains the original calibrated M12 device-onset target and
its full acceptance checklist; its measured results are now recorded separately.
This document expands [M13's milestone](implementation_milestones.md#m13---measure-the-baseline-attacker)
and the [Phase 2 design](phase2_implementation_plan.md#m13--baseline-inference-and-reference-models).

## 1. Starting point and scope

Use the existing B0 dataset at `data/m12_dataset_v1/`. Its private manifest is
`events_private/dataset-manifest.json`, reports `accepted_for_training: true`,
and has SHA-256 `313213c1712ef271aac79ec1b3f719c465da472d060f4db85aaadd17c2119794`.
See [M12 acceptance](M12-pi.md#accepted-physical-dataset) and
[reviewed evidence](../results/m12_summary.json).

| Split | Sessions | Windows | Positive | Negative | M13 use |
|---|---:|---:|---:|---:|---|
| Training | 4 | 480 | 120 | 360 | Fit models and preprocessing |
| Validation | 2 | 240 | 60 | 180 | Select parameters and primary detector |
| Test | 2 | 240 | 60 | 180 | Score frozen predictions |
| Pilot | 2 | 240 | 60 | 180 | Exclude from all fitting, selection and scoring |

There are 20 allowed metadata features, 5 s windows, and no ambiguous windows
in this accepted dataset. Preserve M12's window/label rules, scheduled event
origin, split assignments, TLS verification and raw recordings. M12 inspected
label integrity/prevalence; M13 has now measured classifier performance for this
original onset-target protocol. The design below was recorded before selection.

M13 is host-side work and needs no new Pico run or GUI controls. Deliver a
transparent detector and logistic regression, compare both with fixed reference
models, and save reproducible held-out metrics and ablations. M13 can be complete
with an honestly reported weak/negative result; M14 owns signal validation,
plots and the Gate 2 decision. Do not start defense modes or change the workload.

## 2. Proposed deliverables

The following files/interfaces are now implemented and validated.

| Proposed file | Responsibility |
|---|---|
| `experiments/m13_protocol.json` | Feature groups, search grid, tie rules, seeds, metric conventions and M14 comparison rule |
| `pc/attacker_data.py` | Manifest/hash validation, explicit split loading, private label joins and feature projection |
| `pc/attacker_models.py` | Transparent scores, logistic pipelines, bounded selection and references |
| `pc/attacker_metrics.py` | One metric/reporting implementation for validation, test and reference distributions |
| `pc/train_attacker.py` | Separate select, freeze, evaluate and reproduce stages; persistent run state |
| `tests/test_m13.py`, `tests/test_m13_runner.py` | Numerical, leakage-boundary, lifecycle and end-to-end regression tests |
| `docs/M13-baseline.md`, `results/m13_summary.json` | Implemented usage and actual reviewed acceptance evidence after evaluation |

Keep fitted models, selection logs, frozen configuration, per-window predictions
and detailed reports under a new gitignored `data/m13_v1/` directory. Put only
reviewed aggregate evidence in `results/m13_summary.json`; M14 later owns
`results/phase2_baseline_summary.json` and `docs/phase2_validation.md`.

## 3. Dataset and feature boundary

Require the accepted manifest digest above, frozen protocol/schema hashes and
the expected split/session/schedule identities. Recheck derived CSV/schema/label
hashes when their split is opened. Reject changed evidence, duplicate identities,
unknown features, malformed labels or inconsistent exclusion counts. Read the
derived dataset only; do not follow lineage paths into raw session folders.

Join labels inside each assignment using `(assignment_id, window_id)`; window
IDs repeat between sessions. Require one label per feature row and reject
duplicates/missing joins. Exclude ambiguous/null-label rows in every split;
reject contradictory or unexplained missing labels. Preserve exclusion counts.

Construct the numeric matrix exclusively through existing
`pc/make_windows.py:read_features`, in `FEATURE_COLUMNS` order. Convert its
`None` statistics to numeric missing values at the model boundary. Keep
assignment/session/window IDs and split provenance in separate evaluator data.
Never include labels, seeds, mode/origin, clock position, schedules, raw MQTT,
subscriber/device/broker records or event-relative time as model inputs.

Declare these disjoint feature groups before fitting, for both directions:

| Group | M12 statistic suffixes per direction | Columns |
|---|---|---:|
| Count/timing | `packet_count`, `interarrival_mean_s`, `interarrival_std_s`, `burst_count`, `burst_max_packets` | 10 |
| Size | `ip_bytes`, `tcp_payload_bytes`, `ip_length_mean_bytes`, `ip_length_std_bytes`, `ip_length_max_bytes` | 10 |
| Combined | Union of the two groups in canonical M12 order | 20 |

The count/timing group includes traffic volume counts; it is not a pure
timestamp-only experiment. Do not add missingness indicators or derive new
clock/identifier features. Record each model's exact feature list and units.

## 4. Detectors and model selection

**Transparent rule.** Calculate three readable scores from allowed columns:
total packet count across directions (packets/window), largest IPv4 packet
length across directions (bytes), and largest burst across directions (packets).
For this rule only, a missing directional maximum from an empty direction
contributes zero. Do not change the stored M12 missing-value representation.

Each candidate predicts an event when one score is at least a threshold.
Candidate cuts come only from distinct training scores, with constant-positive
and constant-negative candidates included explicitly. Search score families in
count/length/burst order and finite cuts in descending order; define constant
candidates separately so serialized JSON never needs infinity. This is a
bounded one-score rule search, without compound rules or timing-position inputs.

**Learned classifier.** Use a scikit-learn `Pipeline` containing median
`SimpleImputer(keep_empty_features=True)`, `StandardScaler`, and
`LogisticRegression(solver='lbfgs', max_iter=2000, tol=1e-4)`.
Retain the installed default L2 behavior without setting the deprecated
`penalty` parameter; keep `class_weight=None`. Fit every step on training only.
An entirely missing training column stays present with zero imputation; save
the fitted imputer/scaler and verify unchanged feature dimensions at prediction.
Treat convergence failure as an error to resolve before test scoring.

Fit each of the count/timing, size and combined projections with
`C` in `[0.01, 0.1, 1.0, 10.0]`. Select its probability cutoff from
`[0.25, 0.5, 0.75]`, predicting positive at equality. These are prospective
design choices, not values chosen from observed model performance.

Rank candidates by pooled validation F1, then balanced accuracy, then lower
false-positive rate, then their declared candidate order. For logistic ties,
order lower `C` first and higher cutoff first. Save the complete validation
search table and per-session metrics. Use only validation to choose the primary
detector between the selected combined logistic model and transparent rule;
prefer the transparent rule on a complete metric tie. Lock all ablations too,
but never choose the headline detector by its test performance. Keep the
selected training fit; do not refit with validation/test observations.

## 5. References and sanity checks

Fit a majority-class reference from training labels using
`DummyClassifier(strategy='most_frequent')`. Estimate the random reference's
positive probability from training labels only (currently 120/480 = 0.25).
Generate independent Bernoulli predictions for the canonical sorted
assignment/window order using 1,000 fixed seeds, `13000` through `13999`.
Save every seed and its pooled/per-session metrics; report the metric means,
medians and 5th/95th percentiles using linear quantile interpolation. Do not
pick the best random seed. Reference point estimates for M14 are the majority
metrics and the random metric means.

Before freezing, run a training-label permutation sanity check on the selected
combined logistic configuration: 20 seeds, `14000` through `14019`, shuffling
labels within each training session and preserving its prevalence. Refit on
permuted training labels and score validation only, with the already selected
hyperparameters/cutoff fixed. Save the distribution and investigate suspicious
performance using training/validation evidence before touching test files.
This diagnostic is not a significance test or another hyperparameter search.

## 6. Execution order and test isolation

Persist this sequence: `selected -> frozen -> predicted -> scored`.
The protocol's candidate grids, feature groups, seeds, metric conventions and
tie rules must be saved before validation selection begins.

1. **Select:** verify the accepted dataset manifest, load training/validation
   only, fit candidates/references, run the permutation diagnostic and save all
   choices. This stage must not open test or pilot feature/label files. Test
   artifact digests may be bound from the already accepted M12 manifest.
2. **Freeze:** write an immutable selection lock binding dataset/protocol/schema
   hashes, split IDs and expected derived-file hashes, selected models/weights,
   preprocessing, feature order, thresholds, reference prior/seeds, primary
   detector, source-file hashes, Git revision/dirty state and package versions.
   Require both binary classes in training and validation before freezing.
3. **Evaluate:** verify the lock and test feature hashes, produce predictions
   for all locked detectors/ablations/references, and save/hash those predictions
   before the scoring stage opens test labels. Only the scorer joins test
   labels; the prediction/model path receives numeric features alone. Require
   both classes in the pooled test split and report every test session.
4. **Reproduce:** recompute metrics from the same frozen predictions/labels and
   compare with saved counts/reports. This is an audit of the existing result,
   not a new independent test or another opportunity to select a detector.

Use new output directories and retain partial state on failure. Mark the first
test-label access, preserve locked predictions for scoring retries, and reject
changed models/configuration after that access. Re-running scoring for recovery
must use the identical frozen artifacts. Any subsequent retuning makes these
test sessions exploratory and requires new independent held-out recordings.

**Implemented CLI contract:**

| Stage | Intended interface |
|---|---|
| Select | `pc/train_attacker.py select --dataset data/m12_dataset_v1 --protocol experiments/m13_protocol.json --output data/m13_v1` |
| Freeze | `pc/train_attacker.py freeze --run data/m13_v1` |
| Evaluate | `pc/train_attacker.py evaluate --run data/m13_v1` |
| Reproduce | `pc/train_attacker.py reproduce --run data/m13_v1` |

No stage reconnects to the board, changes the accepted M12 dataset, or trains
on pilot sessions. The original plan-writing task did not fit models or score
test data. The subsequent implementation ran this lifecycle once against the
pinned accepted dataset; see [M13 baseline](M13-baseline.md).

## 7. Metrics and M14 handoff

Positive means at least one actual activation/clearing onset in the M12 window.
Report class order `[0, 1]`, confusion matrix `[[TN, FP], [FN, TP]]`, support,
prevalence, excluded-window counts, precision, recall, F1, false-positive rate
and balanced accuracy for each session and pooled split. Pool by summing
confusion counts, not by treating the mean session F1 as pooled F1.

| Metric | Definition | Zero-denominator behavior |
|---|---|---|
| Precision | `TP / (TP + FP)` | `0`, with an undefined-precision flag |
| Recall | `TP / (TP + FN)` | `null`, flag no positive support |
| F1 | `2 TP / (2 TP + FP + FN)` | `0`, with an undefined-F1 flag |
| False-positive rate | `FP / (FP + TN)` | `null`, flag no negative support |
| Balanced accuracy | Mean of recall and `TN / (TN + FP)` | `null` unless both classes occur |

Use the installed library metrics where their conventions match; make the
null/flag overrides explicit and test counts against hand-calculated fixtures.
Never serialize undefined values as NaN or silently replace missing labels.
Report candidate scores, the preselected primary detector, both references,
all three logistic feature groups, and the validation permutation diagnostic.

Bind the existing proposed M14 rule into the pretest protocol: the preselected
primary detector's pooled F1 and balanced accuracy must exceed both reference
point estimates, show improvement in both metrics over both references on each
test session,
and have pooled F1 above the random reference's 95th percentile. M14 must also
review the allowed-metadata signal and timelines before deciding Gate 2.
Retain outcomes even if the comparison fails; do not switch to a better-scoring
test ablation or revise this comparison after seeing test scores.

There are only two independent test sessions. Report their separate results;
do not use a window bootstrap or independent-window assumptions to manufacture
a narrow confidence interval. Random-reference percentiles describe simulated
reference performance, not confidence intervals for the learned detector.

## 8. Implementation increments and validation

Implement in this order; keep M12 artifacts unchanged and add source skeletons
before filling individual functions in edits of roughly 100-150 lines.

1. **Protocol and loader:** write the prospective protocol and feature groups;
   implement explicit split access and hash/label joins. Test rejection of
   changed/unaccepted manifests, extra/reordered columns, duplicate joins,
   unexplained null labels, mixed sessions and pilot inclusion.
2. **Metrics and references:** implement one reporting path, majority/random
   references and seed recording. Verify exact confusion counts, boundary
   conventions, pooled versus session metrics and deterministic random draws.
3. **Rule and logistic candidates:** implement the three scores and training-only
   pipelines. Test threshold equality, empty-direction scores, train-all-missing
   columns, fixed feature-group widths, convergence errors and deterministic ties.
4. **Selection and freeze:** implement validation selection, the permutation
   diagnostic and a model/configuration lock. Use sentinels/spies to prove that
   validation values never affect fitted imputer/scaler statistics and that
   select/freeze never open test or pilot files. Reject missing lock components.
5. **Scoring and reproduction:** implement the prediction-before-label boundary,
   per-session/pooled reports, artifact hashes and restart-safe lifecycle.
   Test tampered locks/models, source-version mismatch, second tuning attempts,
   interrupted scoring, cached-prediction recovery and new-output enforcement.
6. **Synthetic integration, then accepted-data run:** exercise the complete
   command lifecycle on synthetic session-separated fixtures, including an
   uninformative-label fixture. Assert reproducibility and boundaries rather
   than demanding a favorable score for arbitrary random labels. Then perform
   real selection/freeze/scoring once against the pinned accepted M12 dataset.
7. **Acceptance documentation:** independently recompute saved metrics from
   predictions and verify all hashes. Record actual commands, run IDs, source
   hashes, versions, exclusions, selected parameters and limitations. Update
   the milestone only after the checklist below passes.

During implementation, run syntax checks and the relevant new tests after
each increment, then the existing host suite once integration is ready.
The new tests are runnable as `python -m unittest discover -s tests -p "test_m13*.py" -v`.
No hardware validation is claimed by host tests; physical provenance comes from accepted M12 recordings.

## 9. Completion checklist

- [x] One transparent detector and one logistic classifier are implemented.
- [x] Majority/random references, three declared logistic ablations and the
  validation-only permutation diagnostic are saved reproducibly.
- [x] All feature/label joins, exclusions and preprocessing respect M12's split
  and metadata boundary; all leakage/lifecycle regression tests pass.
- [x] Dataset, protocol, models, thresholds, primary choice, sources, versions
  and reference seeds were frozen before first test-label access.
- [x] Measured held-out precision, recall, F1, false-positive rate, balanced
  accuracy, confusion counts and supports exist per session and pooled.
- [x] Saved predictions and manifests reproduce every reported metric.
- [x] `docs/M13-baseline.md` and `results/m13_summary.json` contain actual
  evidence, the next M14 action and any failed comparisons; no invented scores.
- [x] Mark M13's tasks/checkbox complete and update tracker counts. Leave M14
  and Gate 2 pending until their separate evidence review is complete.

## 10. API verification and references

At planning time, local inspection confirmed scikit-learn **1.9.1** and NumPy
**2.5.5**, matching [requirements](../requirements.txt). Installed estimator
signatures/docstrings confirmed the proposed pipeline components,
`keep_empty_features=True` behavior, supported logistic parameters and
`DummyClassifier` strategies. Implementation must retain this environment and
record resolved versions; no dependency upgrade is planned.
An isolated four-row synthetic compatibility check also passed: the proposed
pipeline fitted/predicted, and its entirely missing training column was retained
with zero imputation. This checked library behavior without opening M12 feature
or label files; it is not an implemented M13 experiment or acceptance result.

The official 1.9 documentation supports fitting preprocessing on training only
and keeping it attached to the estimator through a pipeline:
[common pitfalls and leakage prevention](https://scikit-learn.org/1.9/common_pitfalls.html).
Median imputation and retention of entirely missing training columns are
described in the [imputation guide](https://scikit-learn.org/1.9/modules/impute.html).
The estimator parameters and L2/solver behavior are documented in
[LogisticRegression](https://scikit-learn.org/1.9/modules/generated/sklearn.linear_model.LogisticRegression.html).
The finite grids, seed ranges, artifact lifecycle and selection policy above
are project design decisions that must be recorded before model selection.

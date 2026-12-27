# M13 baseline event inference

Status: **M13 complete**, measured and audited on 2026-12-26. Gate 2 passed in the later [M14 review](phase2_validation.md).

This implements [the M13 plan](M13-implementation-plan.md) for the accepted
[M12 dataset](M12-pi.md#accepted-physical-dataset). The target is an actual
activation or clearing **device onset** in a 5 s window. The separate
[alarm-delivery proof of concept](natural_alarm_delivery_poc.md) uses receipt
times and is a different experiment.

## Run and reproduce

Run from the repository root using the existing pinned environment:

```powershell
.venv/Scripts/python.exe pc/train_attacker.py select --dataset data/m12_dataset_v1 --protocol experiments/m13_protocol.json --output data/m13_v1
.venv/Scripts/python.exe pc/train_attacker.py freeze --run data/m13_v1
.venv/Scripts/python.exe pc/train_attacker.py evaluate --run data/m13_v1
.venv/Scripts/python.exe pc/train_attacker.py reproduce --run data/m13_v1
```

`select` requires a new output directory under gitignored `data/`. It persists
the prospective protocol before reading validation observations. It opens only
training and validation derived features/labels, never pilot/test derived
files or raw session lineage. The accepted manifest binds the expected
test-file hashes without opening those files.

`freeze` checks training/validation evidence again and locks the retained
training fits, choices, preprocessing statistics/weights, feature order/units,
split/session identities, references, protocol, source hashes, Git revision and
dirty state, and resolved package versions. There is no refit with validation.

`evaluate` opens verified test features, saves every detector/reference
prediction and its hash, commits predictions, then records first test-label
access before joining labels in the scorer. The prediction function receives
only a numeric feature matrix, fitted bundle and protocol. Private join IDs
remain evaluator provenance. Ambiguous windows are excluded with counts after
the scorer opens labels. For test references, RNG draws cover all feature rows
before exclusions; validation reference draws cover eligible rows. Neither
case depends on label values, and the accepted dataset has no exclusions.

`reproduce` verifies hashes and recomputes reports from the frozen predictions.
It neither fits models nor regenerates predictions. It audits the existing
result and is not another independent held-out experiment.

## Artifacts and recovery

The private run contains `protocol.json`, `models.joblib`, `search.json`,
`permutation.json`, `validation.json`, `selection.json`, `lock.json`,
`test-predictions.json`, `prediction-commit.json`, `test-label-access.json`,
`test-report.json`, `score-commit.json`, hash sidecars and `state.json`.
Detailed reference reports contain all 1,000 seeds, pooled and per-session
metrics, and linear-interpolation distribution summaries. The permutation
report contains all 20 seeds, their validation metrics and a pretest review.

JSON artifacts are published from complete temporary files using an exclusive
same-directory hard link; existing artifacts cannot be overwritten. Use a
single runner process per run. State updates use atomic replacement. A failed
stage retains its directory and partial files. If scoring is interrupted,
restore the unchanged original inputs and rerun `evaluate` on the same run;
committed predictions are reused and the original first-access marker persists.
Changed locks, models, sources, versions or predictions fail verification.

The dataset-level first-access ledger is
`data/m13_test_access/<dataset-manifest-sha256>.json`. Selection rejects datasets
whose test labels this runner already accessed. Keep this ledger together with
the run; deleting it does not restore an independent holdout. Hashes and local
ledgers provide an audit trail, not protection against someone replacing all
local evidence. Subsequent tuning requires independent held-out recordings.

## Measured evidence

Run `data/m13_v1` used the commands above with CPython 3.14.3, scikit-learn
1.9.1, NumPy 2.5.5, SciPy 1.18.1, joblib 1.6.0 and threadpoolctl 3.8.0.
The source revision was `00b77d8` with a dirty working tree; exact source hashes
and package versions are saved in the lock and [aggregate evidence](../results/m13_summary.json).
The manifest remained pinned to
`313213c1712ef271aac79ec1b3f719c465da472d060f4db85aaadd17c2119794`.
Training used 480 windows; validation and test each used 240. All ten original
session assignments were preserved; both pilots were excluded. There were no
ambiguous or otherwise excluded windows in the eight nonpilot sessions.

Validation selected the transparent rule **largest IPv4 packet length across
directions >= 407 bytes** as primary. The selected combined logistic model tied
its validation F1/balanced accuracy/FPR, so the declared tie rule preferred the
transparent detector. All three logistic projections selected `C=0.01` and
probability cutoff `0.75`. The search saved 45 candidates in declared order.
Every fit retained training-only preprocessing and the original training fit.

| Test model | Precision | Recall | F1 | FPR | Balanced accuracy | TN / FP / FN / TP |
|---|---:|---:|---:|---:|---:|---|
| Primary length rule | 1.0000 | 1.0000 | 1.0000 | 0.0000 | 1.0000 | 180 / 0 / 0 / 60 |
| Logistic count/timing | 1.0000 | 0.7833 | 0.8785 | 0.0000 | 0.8917 | 180 / 0 / 13 / 47 |
| Logistic size | 1.0000 | 1.0000 | 1.0000 | 0.0000 | 1.0000 | 180 / 0 / 0 / 60 |
| Logistic combined | 1.0000 | 1.0000 | 1.0000 | 0.0000 | 1.0000 | 180 / 0 / 0 / 60 |
| Majority negative | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.5000 | 180 / 0 / 60 / 0 |
| Random mean, 1,000 draws | 0.2511 | 0.2527 | 0.2512 | 0.2512 | 0.5008 | Per-seed counts saved privately |

Majority precision is undefined and reported as zero with its flag. Supports
are 60 positive and 180 negative windows. Pooling sums confusion counts.

| Primary test session | Support | Positive / negative | TN / FP / FN / TP | F1 | Balanced accuracy |
|---|---:|---|---|---:|---:|
| `test_01` | 120 | 30 / 90 | 90 / 0 / 0 / 30 | 1.0000 | 1.0000 |
| `test_02` | 120 | 30 / 90 | 90 / 0 / 0 / 30 | 1.0000 | 1.0000 |

Random seeds are 13000–13999, using the training prior 0.25. Pooled random F1
5th/95th percentiles are 0.173913/0.333333; balanced accuracy percentiles are
0.450000/0.552917. All per-session and pooled reference distributions are in
the public aggregate; each seed's full metrics remain in the private report.
The validation-only within-training-session permutation diagnostic used seeds
14000–14019: every permuted fit had validation F1 0 and balanced accuracy 0.5,
compared with 1.0/1.0 for the selected combined model. Neither prospective
review flag fired. This is a sanity check, not a significance test.

The lock was frozen at **17:43:52.872789 UTC**, before prediction commit and
first test-label access at **17:44:03.578505 UTC** on 2026-12-26.
Lock SHA-256: `78a86221d04c29f5a1119e4f553ad080eb3925cd2b4ed6628d1ddd6521090ce6`.
Prediction SHA-256: `63c368644268f69b84226c4df325924bbccd67e941691fa3b6d282874a977ad7`.
Report SHA-256: `a56fc89fa4726845bcb886319f11268f5b0fe19785bde8b1c4b4fbd089bce6b8`.

`reproduce` passed without refitting or regenerating predictions. A separate
standard-library audit, saved as `data/m13_acceptance_audit.py`, verified 47
hash checks, recomputed all 1,005 prediction vectors' pooled/per-session counts
and metrics (3,015 reports), and independently checked linear reference
quantiles and freeze/prediction/label-access ordering. Its source hash is in
the aggregate evidence. No pilot files were opened by this audit.

```powershell
.venv/Scripts/python.exe data/m13_acceptance_audit.py
.venv/Scripts/python.exe -m unittest discover -s tests -p "test_m13*.py" -v
.venv/Scripts/python.exe -m unittest discover -s tests -v
```

All 28 M13 tests passed. The full host suite ran 236 tests: **224 passed,
12 opt-in skips**. Syntax checks passed for all four new host modules and both
test modules. The private suite log is `data/m13_host_tests_20261226.txt`.

The predeclared numerical M14 rule passes pooled and in each test session,
including pooled F1 above the random 95th percentile. **M14 must still inspect
the allowed size/timing signal and event timelines before deciding Gate 2.**
There are only two independent test sessions, from the scheduled B0 workload.
These perfect scores do not establish natural-event generalization. No window
bootstrap or narrow confidence interval is claimed, and no new hardware run
was performed in M13. Physical provenance remains the accepted M12 recordings.

## Validation and API references

Synthetic tests cover exact counts/undefined metrics, canonical columns,
manifest/schema/feature/label hashes, malformed/duplicate/missing joins,
exclusions, split access, training-only imputation/scaling, retained all-missing
columns, threshold equality, tie order, fixed references, within-session label
permutation, source/version checks, lifecycle tampering, partial-publication and
scoring recovery. They include an uninformative-label fixture and do not demand
a favorable result for random labels. Host tests do not validate physical hardware.

The implementation was verified against installed scikit-learn 1.9.1 / NumPy
2.5.5 and their official references:
[SimpleImputer](https://scikit-learn.org/1.9/modules/generated/sklearn.impute.SimpleImputer.html),
[LogisticRegression](https://scikit-learn.org/1.9/modules/generated/sklearn.linear_model.LogisticRegression.html),
[NumPy quantile](https://numpy.org/doc/stable/reference/generated/numpy.quantile.html).
Median imputation keeps empty columns with zero fill; the L2 logistic default
is retained without the deprecated `penalty` parameter. Convergence warnings
are errors. Reference percentiles describe simulated reference performance,
not confidence intervals for the learned detector.

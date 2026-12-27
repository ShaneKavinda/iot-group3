# Natural alarm-delivery inference: measured proof of concept

Status: **Proof of concept demonstrated**, 2026-12-25.
Physical recording: Shane. Implementation, curation and analysis: Codex.

A detector selected on scheduled-alarm traffic identified **all eight physical
alarm-delivery windows**, with **zero false positives across 112 other windows**,
in the existing physical recording. Both a packet-length rule and logistic
regression achieved precision, recall and F1 of 1.0 on this recording.

The supported statement is: **an observer using encrypted-traffic metadata
could locate alarm deliveries within 5-second windows in this captured run**.
The figures below render the saved predictions and numerical results.

## Data and label definition

The physical source is `data/experiments/20261224T161620_702534Z/`, device
session `b6b534492fcc04cf`, previously accepted by M09/M11. It contains eight
real sensor-driven alarm transitions and eight matching received alarms. It
has a verified TLS 1.3 flow, 557 approved packet rows and zero capture drops.
The physical stimulus method is not inferred from the traffic or assumed to
be breathing; the evidence is the original real-demo sensor/LED/application log.

The other historical physical run, `20261224T124825_253556Z`, has ten alarm
transitions but no approved packet metadata, so it was excluded from this dataset.
The complete source inventory is saved privately as `data/natural_inventory_v1.json`.

This benchmark has an explicit new target, **`host_alarm_delivery`**: a window
is positive if the PC subscriber recorded a valid alarm receipt during it.
The subscriber's UTC receipt time is mapped to capture-relative time using
M11's private epoch origin. Windows are half-open, 5 s long, over `[15,615)` s
after the first Pico TCP SYN. There are 120 windows per session.

These are delivery-time labels, with host timestamps as recorded. They do not
establish calibrated device-onset timing or reuse M12's 0.5 s onset-uncertainty
claim. The user approved this target for the approximate-event proof of concept.
The accepted M12 onset dataset and its labels remain unchanged.

The same delivery-label rule was applied to scheduled training/validation data,
so both domains use the same prediction target:

| Role | Sessions | Windows | Positive | Negative |
|---|---:|---:|---:|---:|
| Scheduled training | 4 | 480 | 120 | 360 |
| Scheduled validation | 2 | 240 | 60 | 180 |
| Physical transfer evaluation | 1 | 120 | 8 | 112 |

Private source bindings: `data/delivery_poc_bindings_v1.json`.
Curated dataset: `data/natural_delivery_dataset_v1/`. Only scheduled training
and validation sessions were used for fitting/selection. The scheduled pilots
and scheduled test sessions were excluded from this proof of concept.

## Attacker inputs and frozen detectors

The model receives M12's 20 whitelisted packet count, length, byte-volume,
interarrival and burst features, through `read_features`. MQTT application data
remains protected by TLS; the feature table contains no MQTT
content, sensor readings, alarm IDs, receipt times, schedules, seeds or labels.
Private receipt logs supply scoring labels only.

Selection considered single-score rules for total packet count, largest packet
length and largest burst. Threshold cuts came from training observations and
were ranked on validation F1, balanced accuracy and false-positive rate.
The selected rule predicts an alarm window when the **largest IPv4 packet
length across either direction is at least 407 bytes**. This includes IPv4/TCP
headers and TLS overhead; 407 bytes is not a plaintext MQTT payload size.

Logistic regression used training-fitted median imputation (retaining entirely
missing columns), standard scaling, and `lbfgs`. The prospective grid was
`C = [0.01, 0.1, 1, 10]` and cutoffs `[0.75, 0.5, 0.25]`; validation selected
**C = 0.01**, cutoff **0.75**. Both detectors had validation F1 of 1.0, so
the fixed tie rule preselected the simpler packet-length detector as primary.

Models and parameters were frozen at **2026-12-25 20:44:21 UTC**, before
physical scoring, in `data/delivery_transfer_model_v1/`. The inference path
saved predictions before opening physical label files. No physical-data
retraining, threshold adjustment or choice of the best physical-scoring model
was performed.

## Observed event windows

![Observed physical alarm deliveries and frozen detector predictions](../results/figures/natural_delivery_poc_v1/b6b534492fcc04cf-timeline.png)

The upper panel shows Pico-to-broker packet counts per window. The lower panel
aligns private recorded alarm-delivery windows with each detector's predictions.
Each colored bar spans one 5 s window; time is relative to the first Pico SYN.
The packet-length rule was selected before this physical comparison; the
packet-count trace provides context rather than a post-hoc fitted rule.

All eight detected intervals, in capture-relative seconds, are:
`[235,240)`, `[270,275)`, `[295,300)`, `[350,355)`, `[455,460)`,
`[505,510)`, `[515,520)` and `[590,595)`.

## Quantitative evidence

![Confusion matrices from saved physical evaluation metrics](../results/figures/natural_delivery_poc_v1/confusion-matrices.png)

Matrices use rows = recorded labels, columns = predictions, in class order
`[no alarm, alarm]`: `[[TN, FP], [FN, TP]]`.

| Detector | TP | FP | FN | TN | Precision | Recall | F1 | False-positive rate | Balanced accuracy |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Frozen packet-length rule, primary | 8 | 0 | 0 | 112 | 1.0 | 1.0 | 1.0 | 0.0 | 1.0 |
| Frozen logistic regression | 8 | 0 | 0 | 112 | 1.0 | 1.0 | 1.0 | 0.0 | 1.0 |
| Training-majority reference | 0 | 0 | 8 | 112 | 0.0 | 0.0 | 0.0 | 0.0 | 0.5 |

The prevalence-matched random reference used the training prior, 0.25, and
1,000 fixed seeds, 13000-13999. Physical-run F1 mean was **0.106538**, with
95th percentile **0.216216**. Balanced-accuracy mean was **0.502067**, with
95th percentile **0.642857**. No favorable seed was selected.

This is one historical physical session with eight alarm deliveries, separate
from fitting/selection. It is exploratory transfer evidence, not a prospectively
reserved final physical test set or a population-wide accuracy estimate. No
independent-window confidence interval or universal privacy claim is made.

## Artifacts and reproduction

The [reviewed machine-readable summary](../results/natural_delivery_poc_summary.json)
records actual outcomes, artifact hashes and the two diagram paths. Detailed
private evidence remains under:

- `data/natural_delivery_dataset_v1/events_private/dataset-manifest.json`:
  seven source sessions, feature/label hashes and label target.
- `data/delivery_transfer_model_v1/model-lock.json`, `model-lock.sha256` and
  `models.joblib`: selected parameters, source/version hashes and frozen weights.
- `data/natural_delivery_evaluation_v1/predictions.json`, `label-access.json`,
  `metrics.json` and `random-reference.json`: predictions, scoring boundary,
  confusion counts and reference draws.
- `results/figures/natural_delivery_poc_v1/`: both diagrams included above.

These commands were executed successfully. Outputs already exist; reproduction
requires new output directory names and corresponding input-path substitutions:

```powershell
.\.venv\Scripts\python.exe pc/delivery_dataset.py --bindings data/delivery_poc_bindings_v1.json --output data/natural_delivery_dataset_v1
.\.venv\Scripts\python.exe pc/delivery_inference.py train --dataset data/natural_delivery_dataset_v1 --output data/delivery_transfer_model_v1
.\.venv\Scripts\python.exe pc/delivery_inference.py evaluate --run data/delivery_transfer_model_v1 --dataset data/natural_delivery_dataset_v1 --output data/natural_delivery_evaluation_v1
.\.venv\Scripts\python.exe pc/plot_delivery_proof.py --evaluation data/natural_delivery_evaluation_v1 --output results/figures/natural_delivery_poc_v1
```

Five new synthetic regression tests pass. They check window edges, invalid or
duplicate receipts, feature/label integrity, train-only preprocessing, missing
column retention, selection isolation, prediction-before-label ordering and
lock tampering. The host suite ran 208 tests: **196 passed, 12 opt-in skips**.
The saved log is `data/delivery_poc_host_tests_20261225.txt`. Syntax checks and
an independent recomputation of all three confusion matrices passed. Original
M12 manifest SHA-256 remains
`313213c1712ef271aac79ec1b3f719c465da472d060f4db85aaadd17c2119794`.

Runtime versions were scikit-learn 1.9.1, NumPy 2.5.5 and joblib 1.6.0;
installed signatures and runtime tests verified the APIs used. The pipeline
follows the official [training-only preprocessing guidance](https://scikit-learn.org/1.9/common_pitfalls.html)
and [LogisticRegression API](https://scikit-learn.org/1.9/modules/generated/sklearn.linear_model.LogisticRegression.html).

## Interpretation and next steps

This establishes the requested approximate-event proof of concept: visible
packet metadata reveals when alarms were delivered in this physical recording,
despite TLS protecting the message contents. It does not show that encryption
failed or disclose sensor values from ciphertext.

Collect fresh physical runs next and apply the same frozen detectors before
retuning. In the [existing GUI](experiment_gui.md), select **real-demo**, clear
the replay file, use **632 s**, keep **22.5 C ON / 22.0 C OFF** and enable M11
capture. Trigger alarms by physically warming/cooling the sensor at varied
times, complete the actual LED observation form, and require both M09 and M11
audits to pass. Curate the new session with a new `physical` assignment and
evaluate the existing frozen model using new output directories.

If performance is weak on those runs, historical physical data can
become exploratory training data for a natural-event model; reserve fresh
whole-session validation and final test recordings before that training.
Do not later treat recordings already used to inspect transfer as untouched tests.

Defense evaluation should repeat the same delivery target and metadata boundary
under the defense modes, measuring event detection and delivery/overhead together.
The full original M13 onset-target plan and M14/Gate 2 review remain pending;
this separately documented delivery-target prototype does not check them off.

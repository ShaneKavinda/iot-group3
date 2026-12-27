# M12: metadata windows, private labels and independent datasets

## Status and evidence

Status: **Complete**, 2026-12-25. Shane collected the physical recordings;
Codex implemented the pipeline and reviewed dataset acceptance. All ten
reserved sessions passed: two reviewed pilots and eight independent nonpilot
sessions collected after the protocol freeze. The dataset builder reports
`ok: true` and `accepted_for_training: true` in
`data/m12_dataset_v1/events_private/dataset-manifest.json`.

The saved M11 packet CSV produced 120 unlabeled windows under
`data/m12_unlabeled_m11_v1/metadata_only/`. A real provisional reservation of ten
distinct schedules is saved under `data/m12_reservation_v1/`. These artifacts
demonstrate feature generation and precollection assignment, not measured
classification performance. The completed physical dataset and its acceptance
are recorded in [reviewed evidence](../results/m12_summary.json).

## Accepted physical dataset

The source bindings are saved in `data/m12-bindings.json`. The original
reservation and frozen plan remain unchanged. Ten device session IDs, seeds,
schedule hashes and realized timing patterns are distinct; pilot source evidence
matches its frozen review. All eight nonpilot captures started after the
2026-12-25 16:01:23 UTC freeze, including the test sessions collected before
the training sessions. Their assignments were fixed before any recording.

| Split | Sessions | Windows | Positive | Negative | Ambiguous excluded |
|---|---:|---:|---:|---:|---:|
| Pilot, excluded from evaluation | 2 | 240 | 60 | 180 | 0 |
| Training | 4 | 480 | 120 | 360 | 0 |
| Validation | 2 | 240 | 60 | 180 | 0 |
| Test | 2 | 240 | 60 | 180 | 0 |

The dataset has 1,200 windows, including 960 nonpilot windows. Every window has
20 permitted model features loaded through `read_features`; join identifiers
are excluded from the model matrix. Labels remain in separate private files.
Each session passed M10/M11 and M12 checks, including observable-interval clock
coverage and the exact assigned schedule. Maximum uncertainty is 0.068324 s
(rounded up), below the 0.5 s limit. There are zero dropped packets, missing
segments, reconnects, ambiguous windows or onsets outside the analysis interval.

An independent verification of every source/derived hash, feature/label join
and raw-packet/window sum is saved in
`data/m12_dataset_v1/events_private/acceptance-verification.json`.
The analysis intervals contain 5,736 packets and 758,576 IPv4 bytes across all
ten sessions, exactly matching feature totals. All 6,138 captured packets
belong to the selected Pico/broker flows. These recordings use a real
Pico/BMP280 and TLS 1.3, with scheduled simulated alarm input.

The manifest reports `split_disjointness_verified: true`,
`pilots_excluded_from_evaluation: true` and `preprocessing_fitted: false`.
M13/M14 and Gate 2 remain pending; M12 establishes the dataset without model
training or a classification/privacy performance claim.

## Verified pilot and GUI handoff, 2026-12-25

Reserved `pilot_01` (seed 101) is bound to
`data/experiments/20261225T120555_099965Z/`, device session `1df0703179e9b9b3`.
M10 and M11 passed: 623 valid sensor samples, 30 scheduled alarm transitions,
154/154 delivered messages, one TLS 1.3 flow, 613 captured packets and zero
drops, missing segments or reconnects. USB clock uncertainty was **0.068324 s**
(rounded up), below the 0.5 s limit, with coverage of the full observable interval.
The original configuration was restored with hash verification; LED OFF was
commanded, without claiming a visual observer check.

M12 recomputed M10 evidence, checked M11 quality/hashes and clock coverage,
and generated 120 windows with 20 allowed model columns:
**30 positive, 90 negative, zero ambiguous**. Independent packet
and IPv4-byte sums over `[15,615)` matched: 572 packets and 75,784 bytes.
Separate features, private labels and a verification report are under
`data/m12_live_pilot_01/`. This is a physical device/TLS/capture recording with
scheduled simulated alarm input. This pilot is retained in the accepted dataset.

Reserved `pilot_02` (seed 102) is bound to
`data/experiments/20261225T152847_109538Z/`, session `071362f6fb936eca`.
It also passed M10/M11 and M12: 623 valid samples, 30 transitions, 154/154
messages, 612 captured packets, zero drops/reconnects, and clock uncertainty
**0.042371 s** (rounded up). It has 30 positive/90 negative windows and no
ambiguous windows or onsets outside the observer interval. Both pilots have
maximum sample gaps of 1.011 s and verified observer-interval clock coverage.
The separately reported run `20261225T151411_613612Z` replayed `pilot_01`
(seed 101); it is not the independent second pilot.

The actual pilot review is saved in `data/m12-pilot-review_20261225.txt`.
The 15 s warm-up, 5 s windows, 600 s analysis and 0.25 s burst gap were retained
without label-driven tuning. The plan was frozen at **2026-12-25 16:01:23 UTC**
(**18:01:23 Helsinki time**) in `data/m12_frozen_plan_v1/`. Both pilot bindings
are saved in `data/m12-live-bindings.json`; `data/m12-bindings.json` now contains
all ten accepted session paths.

The completed GUI collection used the following settings and assignments:

1. Keep both plans unchanged; do not reserve or freeze again. Start a new GUI
   run **after the freeze time** for each nonpilot assignment. Earlier recordings
   cannot be used as post-freeze training, validation or test evidence.
2. Select **scheduled**, **600 s**, ON **22.5 C**, OFF **22.0 C**, and enable
   M11 capture with the verified Wi-Fi/endpoints from the
   [GUI checklist](#gui-collection-checklist).
3. Browse each replay file from `data/m12_frozen_plan_v1/events_private/`:
   `train_01.json` through `train_04.json`, `validation_01.json`,
   `validation_02.json`, `test_01.json`, `test_02.json`. Keep the assigned split
   and create a fresh session folder for each run. Both M10 and M11 must pass.
4. All eight session paths were added to `data/m12-bindings.json`, retaining
   the two pilot bindings. This acceptance command has already completed:

   ```powershell
   .\.venv\Scripts\python.exe pc/build_dataset.py build --plan data/m12_frozen_plan_v1 --bindings data/m12-bindings.json --output data/m12_dataset_v1
   ```

The resulting manifest reports `accepted_for_training: true`. To reproduce the
build, choose a new output directory; existing datasets are never overwritten.

## Window and feature contract

[`phase2_protocol.json`](../experiments/phase2_protocol.json) is the provisional
template; the reviewed snapshot is `data/m12_frozen_plan_v1/protocol.json`.
[`make_windows.py`](../pc/make_windows.py) reads only M11's
strict packet whitelist. Its first packet must be a Pico-to-broker TCP SYN at
capture-relative time zero. The analysis interval is `[15,615)` seconds relative
to that observable connection reference: 120 non-overlapping, half-open windows
of 5 seconds. Neither events nor device ticks choose the anchor. A packet exactly
on a window edge goes into the following window; packets at 615 s are excluded.
Evidence must span the analysis end. Multiple flows/reconnects are excluded.

Each direction has ten features (20 model columns total): packet count, IPv4
total bytes, TCP payload bytes, IPv4 length mean/population standard deviation/
maximum in bytes, interarrival mean/population standard deviation in seconds,
burst count, and maximum burst size in packets. Successive packets within a
direction/window belong to the same burst when their gap is at most 0.25 s.
Bursts and gaps restart at each window edge. ACK-only packets and retransmissions
remain included, so byte totals retain their wire overhead.

Empty counts, byte totals and burst statistics are zero. Empty length statistics
and interarrival statistics with fewer than two packets are blank CSV values,
represented as `None` by the loader. Singleton length standard deviation is
zero; one interarrival gap has zero population standard deviation. No imputation
or scaling is fitted here. M13 must fit preprocessing on training sessions only,
including its handling of columns that are entirely missing during training.

`window_id` is a join key. `read_features(path)` returns only the 20 declared
numeric feature columns, in `FEATURE_COLUMNS` order; it drops that key and
rejects extra columns. Session ID, clock position, mode, seed, origin, event IDs
and labels never enter the model matrix. The feature schema and its SHA-256
include the aggregation/missing-value rules and units.

## Private labeling contract

[`label_windows.py`](../pc/label_windows.py) runs separately from feature
generation. Dataset building recomputes the M10 audit from private source
records, instead of trusting previously exported `events.jsonl` or success flags.
It maps actual activation **and** clearing onsets onto capture epoch time; planned
schedule steps and subscriber arrival times are not labels. USB markers must
bracket the entire observable analysis interval, including uncertainty margins;
mapping by extrapolation is rejected. Uncertainty above 0.5 s rejects labeling.

A positive window contains at least one actual onset, with no additional onset
tolerance. For nonzero uncertainty, if the closed interval `[onset-u,onset+u]`
crosses an edge, every analysis window touched by that interval is ambiguous.
Touching an edge with the upper endpoint includes the following window. An exact
onset with zero uncertainty follows the normal half-open convention. Ambiguous
windows receive `label: null`, and must be excluded in **all** splits, even if
another certain event is present in that window. Never impute missing labels.
Events outside the analysis interval are counted separately; their uncertainty
may still make an endpoint window ambiguous.

## Reserve, pilot, freeze and collect

The following workflow is verified by both synthetic tests and the accepted
physical collection above. The example paths are for a new collection; keep
the accepted reservation, freeze and dataset unchanged. Commands refuse to
overwrite reservations, freezes or datasets.

```powershell
.\.venv\Scripts\python.exe pc/build_dataset.py reserve --seeds 101 102 103 104 105 106 107 108 109 110 --output data/m12_new_plan
```

Seeds are assigned in this order: two pilots, four training, two validation,
two test sessions. Schedule files are under the plan's `events_private/` folder;
`split-manifest.json` assigns them before collection. `plan-lock.json` detects
accidental changes to the manifest, which also hashes its protocol snapshot.
Seed, schedule file hash, schedule-family identity and realized timing-pattern
hash must remain disjoint across splits. Timing fingerprints ignore temperature,
seed, formatting and warm-up offsets, catching paired/replayed timing patterns.
All initial reservations require distinct seeds and realized schedules.

Collect `pilot_01.json` and `pilot_02.json` as **scheduled** replay runs through
the existing experiment GUI, with M11 capture enabled, 600 s analysis duration,
and the schedule's exact ON/OFF thresholds. Keep TLS, topic, QoS 0, 1 s sensor
sampling, 5 s publication and B0 mode unchanged. Both M10 and M11 audits must pass
for each individual session. Raw captures, clocks, schedules and logs stay in
their original private session folders.

Create `data/m12-pilot-bindings.json`, mapping just `pilot_01` and `pilot_02`
to their actual session directory paths. Paths are resolved from the current
working directory; run commands from the repository root. Review both pilots'
class prevalence, uncertainty, capture coverage, stability and burst threshold.
Then record that review with the freeze command:

```powershell
.\.venv\Scripts\python.exe pc/build_dataset.py freeze --plan data/m12_new_plan --bindings data/m12-pilot-bindings.json --review-note "Record the actual pilot review here" --output data/m12_frozen_plan
```

Freeze requires two distinct audited pilot sessions, both classes in each pilot,
and collection after the original reservation. It copies unchanged schedule
assignments, saves pilot artifact hashes/review, and locks the protocol in a new
plan. Collect the eight nonpilot sessions **after** this freeze, using their
assigned replay files. Earlier sessions cannot be retrospectively held out.
If pilot rules need changes, revise the protocol/implementation explicitly and
reserve a fresh plan; do not alter a locked plan or reuse pilots as holdouts.

## GUI collection checklist

1. Launch `run_experiments.cmd` from the repository root. Close other serial
   monitors and wait for any command-line collection to finish before starting
   a GUI run: only one process can own the Pico serial port.
2. Select the provisioned Pico port (**COM8** on the 2026-12-25 bench), the local
   broker/client configurations, **Start a local broker**, and source upload.
   If a separately managed broker is already running, clear the broker checkbox.
3. Select **scheduled**. Set **Duration (s)** to **600**, alarm ON to **22.5 C**,
   and OFF to **22.0 C** for the current reserved schedules. Use the actual
   schedule's `analysis_ms / 1000`, `on_c`, and `off_c` if a new plan differs.
   The Workload dropdown defaults to **real-demo** after each launch; selecting
   a replay file alone does not switch it. The GUI rejects that mismatch before
   starting. A real-demo run has an M09 audit and cannot supply M12's scheduled
   ground truth, even if its M11 packet audit passes.
4. Browse **Replay schedule (optional)** to
   `data/m12_reservation_v1/events_private/pilot_01.json`. Replay uses the stored
   schedule; the seed/episodes fields do not generate a replacement. The 600 s
   setting adds the schedule's 15 s warm-up and 5 s tail automatically.
5. Select **Capture Pico/broker packets (M11)**. In **Capture setup**, select
   **Find interfaces** and the **Wi-Fi** interface. Enter the current Pico and
   broker IPv4 addresses and TLS port **8883**. The verified 2026-12-25 bench
   uses Pico **192.168.8.101**, broker **192.168.8.248**; recheck after network
   changes. Do not select loopback for the physical Pico.
6. Select **Start experiment**. Scheduled runs need no manual sensor warming
   or LED observation form. Keep USB, sensor power and Wi-Fi connected through
   recording, subscriber drain and configuration restoration. Allow roughly
   11-13 minutes per session including setup and cleanup.
7. Require both **M10 audit: passed** and **M11: passed**. Use **Open log folder**
   to record the exact session directory against `pilot_01`. Inspect
   `summary.json` and `pcaps/quality-report.json` if either audit fails; keep
   failed evidence and never bind that recording as accepted data. M12's
   builder additionally checks clock coverage and assignment consistency.
8. Repeat with `pilot_02.json`, binding it to a different new session directory.
   A pilot bindings file is a JSON object with exactly `pilot_01` and `pilot_02`
   as keys and their repository-relative session paths as string values.
   Review the two pilots and run the freeze command above before collecting
   training, validation or test sessions.
9. Browse each replay file from the **frozen plan's** `events_private/` folder:
   `train_01` through `train_04`, `validation_01`, `validation_02`, `test_01`,
   `test_02`. Keep every assignment in its reserved split and save a new run
   folder for each. Add those eight paths to a copy of the pilot bindings file,
   then run the build command below using the frozen plan.

A green GUI capture status does not establish M12 completion. The final dataset
manifest must report `accepted_for_training: true`, both classes per split and
disjoint session/schedule identities. Two pilots plus eight independent sessions
require about two hours; a short setup run or the host unit tests cannot replace
those recordings. The recorded alarm input is scheduled and simulated while
the physical Pico, BMP280 reads, TLS connection and packet capture are real.

If the device log reports `Wi-Fi connection timed out after 15 s`, that run is
failed even when the PC broker check passed. Wait for configuration restoration,
check that the lab access point is available, then retry the same unaccepted
assignment in a new run folder. Do not bind the failed folder or relax the
audit rules. A successful USB connection alone does not establish Wi-Fi or TLS
readiness on the Pico.

## Build and consume the dataset

Create a private bindings JSON object containing all ten assignment IDs mapped
to their actual session directories, including the reviewed pilots. For example,
the keys are `pilot_01`, `pilot_02`, `train_01` through `train_04`,
`validation_01`, `validation_02`, `test_01` and `test_02`. Then run:

```powershell
.\.venv\Scripts\python.exe pc/build_dataset.py build --plan data/m12_frozen_plan --bindings data/m12-bindings.json --output data/m12_dataset
```

All source sessions must pass both audits, match their assigned schedule exactly,
and use distinct device session IDs/directories. M11 capture/CSV hashes and
successful lifecycle/coverage are checked; M10 clock/event/delivery evidence is
recomputed. Pilots must retain exactly the evidence reviewed at freeze time.
Each split must contain both positive and negative unambiguous windows. The
dataset is emitted only after all sessions pass. Hashes trace raw inputs,
feature/label outputs, protocol, plan, schema and analysis sources.

Each split/assignment folder contains `metadata_only/windows.csv` and schema,
plus a separate `events_private/labels.json` with join keys, labels and ambiguity
flags. `events_private/dataset-manifest.json` reports per-session and per-split
prevalence, ambiguity exclusions, outside-interval event counts and lineage.
The two pilots stay in their own split and are excluded from evaluation.
Training, validation and test labels remain in their respective private folders.

The future M13 consumer must select the split explicitly, join labels by
`window_id`, exclude ambiguous rows, and call `read_features` to construct the
model matrix. Do not pass complete CSV rows, identifiers, private manifests,
ground truth or diagnostics to the learner. Test labels are for final scoring.
No model training, label-driven parameter tuning or preprocessing occurs in M12.

A build against the original provisional plan is allowed for pilot inspection,
but reports `accepted_for_training: false`. A frozen build that passes all gates
reports true. Missing classes reject the build: collect fresh schedules under
the documented extension rule, never move sessions between splits. The current
CLI creates replacement plans; to increase counts, make a revised protocol with
larger counts in the deficient split and reserve a fresh complete plan. Existing
data remain exploratory rather than being retrospectively reassigned.

For standalone unlabeled extraction from an already exported packet CSV:

```powershell
.\.venv\Scripts\python.exe pc/make_windows.py --packets data/experiments/20261224T161620_702534Z/metadata_only/packets.csv --output data/m12_new_windows/metadata_only
```

This command verifies the packet whitelist/window rules, but does not audit M10
ground truth or establish dataset acceptance. Full dataset building does both.

## Validation and limitations

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p test_m12.py -v
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

M12 tests cover exact edges, empty/singleton statistics, direction/units,
0.25 s burst boundaries, ACK/retransmission retention, unsafe feature columns,
uncertainty exclusions, mixed/duplicate events, clock interpolation, changed
artifacts, split leakage, reservations, missing classes and duplicate sessions.
The end-to-end synthetic test reuses M10's actual sensor-loop/publisher simulation,
builds ten sessions, checks repeatable hashes/reports and exercises the pilot
freeze. Synthetic packet quality reports are fixtures; they are not evidence
that a physical capture or TLS connection occurred.

On 2026-12-25, all 15 M12 tests passed. The full host suite ran 203 tests:
191 passed and 12 opt-in GUI/live/simulation checks were skipped. Syntax checks
passed for the three new PC modules and their tests. Independently summing the
accepted M11 packet CSV over `[15,615)` gives 508 packets and 64,352 IPv4 bytes,
matching the window-feature sums exactly.
The final host-suite log is saved privately in
`data/m12_acceptance_host_tests_20261225.txt`.

The complete physical dataset passed M12 acceptance. There is no measured
classifier/privacy performance or Gate 2 claim. The 15 s observer warm-up and
0.25 s burst threshold are frozen for this
plan. Device workload startup follows connection establishment, so its private
600 s schedule interval can differ from the observer's `[15,615)` interval;
actual labels use the latter, with outside onsets reported. A clock/capture
coverage failure requires a longer recording/new protocol, never an event-based
anchor. Historical M10 runs used 632 s schedules and are not fresh 600 s
reserved sessions. The accepted dataset supplies the two reviewed pilots and
eight independent sessions, with both source audits passing for every session.

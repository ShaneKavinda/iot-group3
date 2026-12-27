# Phase 2 implementation plan: capture and baseline event inference

Status: M10–M14 complete, including the accepted independent labeled dataset
and measured held-out baseline; Gate 2 [passed](phase2_validation.md). Entry gates: M05 verified TLS and
M09 stable real-sensor application are complete. This plan implements the
[Phase 2 milestones](implementation_milestones.md#phase-2-capture-and-baseline-attack)
and source-plan sections [5.2, 7–9 and 10](iot_inference_defense_implementation_plan.md).
It studies observable traffic timing and sizes; TLS verification and encryption
remain enabled throughout.

## Delivery order and scope

| Step | Dependency | Proposed deliverables |
|---|---|---|
| M10 | M09 | Schedule generator, device workload adapter, private event/alignment logs |
| M11 | M05, M09; develop alongside M10 | Capture lifecycle, whitelist exporter, capture-quality report |
| M12 | M10, M11 | Windows, separate labels, dataset/split manifest |
| M13 | M12 | Transparent detector, learned classifier, held-out metrics |
| M14 | M13 | Timing/size plots, validity review, Gate 2 decision |

Use the existing `pico/events.py`, `sensor_loop.py`, `telemetry.py`, PC subscriber,
and GUI controller. Keep the current schema, topic, QoS 0, TLS firmware and
1 s sampling / 5 s periodic publication settings. Add experiment behavior behind
an explicit mode; ordinary real-demo behavior stays available. Do not implement
D1–D3 or claim defense effectiveness in this phase.

All new filenames below are proposed deliverables, not existing runnable APIs.
Before implementation, check installed tool fields and library APIs against
local documentation and the official references already linked in the source
plan. Reuse installed dependencies; record versions and source hashes.

## M10 — Repeatable workload and private ground truth

1. Add `pc/generate_schedule.py` and a versioned schedule schema. Generate the
   complete schedule on the PC with a recorded seed, then store the realized
   schedule and its hash. Replay the stored schedule rather than relying on
   identical random generators on CPython and MicroPython.
2. Add `pico/experiment_workload.py` and a small adapter in `sensor_loop.py`.
   Continue reading and logging real BMP280 temperature (degrees C) and pressure
   (Pa) every second. In experiment mode, substitute only the alarm-processing
   input with the scheduled test value before the existing filter/hysteresis
   logic. Existing threshold transitions must drive the LED and B0 publisher;
   the workload must not send alarm messages directly.
3. Keep raw real readings, injected values and resulting processed values
   distinguishable in private diagnostics. Use `origin=simulated` for scheduled
   experimental events and `origin=real-demo` for physical demonstrations.
   Record actual threshold transitions, not only planned transitions: filtering
   can delay or prevent a scheduled change. Record failed sensor reads normally.
4. Start with 15 activation episodes per 600 s analysis interval, randomized
   spacing and hold durations, each allowing activation and clearing. Pilot the
   three-sample filter and hysteresis to choose feasible hold/cooldown durations.
   Store both transition types; report activation-only sensitivity separately
   if used. Reject impossible schedules before deployment.
5. Add application-level USB synchronization markers while the loop is running.
   Record host send/receive timestamps and device marker ticks, unwrap tick
   rollover, and fit/validate the device-to-PC clock mapping at the start and
   end of the run. Do not use `mpremote exec` during recording because it can
   interrupt the program. Preserve the fresh hardware boot used by M09.
6. Log host monotonic and UTC references together, clock offset/drift estimates,
   round-trip bounds and serial buffering uncertainty. Target onset uncertainty
   no greater than 0.5 s for 5 s windows; treat this as an acceptance target to
   measure, not an assumed property of USB or NTP. If it cannot be met, stop
   label generation and improve synchronization before training.

Private event rows should include session ID, event ID, origin, schedule hash,
seed reference, transition type, planned relative time (s), actual device ticks
(ms), mapped PC onset (UTC/epoch s), uncertainty (s), and trigger reference.
Keep subscriber arrival time separate from event onset.

Acceptance: a stored schedule replays through real threshold/LED/publication
paths; planned versus actual transitions reconcile; alignment bounds are saved.
Validate at least one physical scheduled run. Host simulation alone does not
establish hardware or clock-alignment acceptance.

## M11 — Packet capture and metadata boundary

1. Add `pc/capture_session.py` using installed Wireshark capture tools. Enumerate
   interfaces and select the interface carrying Pico traffic. Capture the Pico
   IP ↔ broker IP TCP flow on the configured TLS port in both directions. The
   IP pair must exclude the PC-local subscriber; verify that exclusion with
   mixed-flow fixtures and a live pilot.
2. Start capture after provisioning, before the fresh Pico connection; confirm
   capture readiness before boot. Keep capture alive through the receiver drain,
   then stop and wait for file closure. Do not save TLS secrets or enable any
   decryption. Retain the original PCAP privately.
3. Add `pc/extract_metadata.py` with an explicit output schema: capture-relative
   timestamp (s), opaque flow ID, direction, IP total length (bytes), TCP payload
   length (bytes), TCP flags, and retransmission indication. Select IP-layer
   length as the primary byte-count convention and document IPv4/IPv6 support.
   Omit raw addresses, ports and TCP sequence values from model inputs.
4. Export only named fields. Reject unknown schema fields; never export packet
   bytes, decoded MQTT, topic/kind/message IDs, sensor values, broker/subscriber
   output, event timestamps, seeds, or TLS secrets into attacker features.
   Keep TCP ACK-only packets and retransmissions under one declared policy;
   primary wire-volume counts should retain their actual overhead.
5. Save capture interface/filter, tool version, file hash, start/end timestamps,
   captured/filtered packet counts, drop statistics when available, truncation,
   flow endpoints and reconnects in a private quality report. Missing quality
   information is unknown, not zero. Separate network retransmission from
   capture loss; reject unexplained missing segments or incomplete captures.

Acceptance: mixed Pico/subscriber/unrelated fixtures export only the intended
flow and schema; zero-matching packets and tool failures are distinct errors.
Verify a live B0 capture has encrypted application traffic and no exported
plaintext. Reuse M05 verification concepts, but keep its private plaintext-marker
search separate from the metadata exporter.

## M12 — Window features, labels and independent splits

1. Add `pc/make_windows.py` for non-overlapping, half-open 5 s windows. Anchor
   the analysis interval to an observable connection reference plus a fixed
   warm-up, declared before collection; never anchor windows to a private event.
   Keep 600 s of analysis data after warm-up, so capture duration exceeds 600 s.
2. Generate metadata-only features per direction: packet count, IP bytes, TCP
   payload bytes, packet-length mean/standard deviation/maximum, and interarrival
   mean/standard deviation. Define a burst as successive packets separated by
   at most 0.25 s initially; freeze this threshold after the pilot. Export burst
   count/maximum size. Empty windows have count/byte zeros; undefined interval
   statistics use a documented missing-value policy fitted on training data.
3. Generate labels in a separate private step. Primary positive label: at least
   one actual activation or clearing onset in the window. An onset exactly on
   an edge belongs to the following window. If its uncertainty interval crosses
   an edge, mark the adjacent affected windows ambiguous and exclude them by
   the same predeclared rule in all splits. Report exclusion counts/prevalence;
   do not move onsets to obtain cleaner labels.
4. Add `experiments/phase2_protocol.json` and a split manifest. After two pilot
   B0 sessions, propose eight fresh accepted sessions: four training, two
   validation, two test. Each has a distinct schedule/seed; pilots are excluded
   from reported hold-out results. This is a feasibility dataset, not the final
   Phase 4 dataset or a guarantee of statistical power.
5. Assign whole sessions and schedule families to splits before collection.
   Replays, copies and paired variants of a schedule must remain in one split.
   Check IDs, seed/schedule hashes and realized schedule duplicates. Fit
   preprocessing only on training data; preserve a locked test manifest.
6. Store session/window identifiers for joins and scoring, but explicitly drop
   them and all absolute/relative clock position, mode, seed, origin and label
   fields before fitting. The model receives only the declared feature columns.

Acceptance: boundary/empty-window/uncertainty cases behave as documented; no
session or schedule group appears in multiple splits; every split contains both
classes. Save positive/negative counts, ambiguous exclusions and feature schema
hashes. If an assigned split lacks a class, collect fresh sessions under the
declared extension rule instead of moving test sessions into training.

## M13 — Baseline inference and reference models

The detailed [M13 implementation plan](M13-implementation-plan.md) specifies
the modules, bounded model search, test-isolation stages, metrics and acceptance
tests against the accepted M12 dataset. M13 is implemented and measured; use
the runnable commands in [M13 baseline](M13-baseline.md) and its
[aggregate evidence](../results/m13_summary.json). The sequence below records
the design overview.

The separate [physical alarm-delivery proof of concept](natural_alarm_delivery_poc.md)
now demonstrates eight correctly detected delivery windows on one archived
physical run. Its host receipt labels differ from the now-measured M13
device-onset protocol. M14's review is in [the validation report](phase2_validation.md).

1. Add `pc/train_attacker.py` with two candidates: a transparent rule using
   packet count, maximum packet size and/or burst size, and a logistic-regression
   pipeline using the installed scikit-learn library. Keep model families small;
   this phase does not require a large model search.
2. Fit on training sessions; choose rule thresholds, regularization and decision
   thresholds using validation sessions only. Save chosen parameters, feature
   names, preprocessing, library versions and training-session hashes. Freeze
   these before reading test labels.
3. Include majority-class and prevalence-matched random reference predictions.
   Estimate prevalence from training labels only and store random seeds. Use
   repeated random draws for a reference distribution; do not choose its best
   test-scoring seed. Add a training-label permutation sanity check.
4. Evaluate the frozen models once on locked test sessions. Report precision,
   recall, F1, false-positive rate, balanced accuracy and confusion matrices,
   together with class prevalence and raw support. Define zero-denominator
   behavior explicitly. Report each test session as well as pooled counts.
5. Save timing/count-only, size-only and combined ablations, with the feature
   groups and selection procedure declared before test evaluation. Do not select
   a final model by whichever ablation happens to score best on test labels.

Acceptance: a saved model and split manifest reproduce every reported metric.
Test labels are used only for scoring; model code cannot read private broker,
subscriber, sensor, schedule or event records as input features. With only two
test sessions, report the session results and acknowledge limited uncertainty
estimation rather than treating correlated windows as independent samples.

## M14 — Evidence review and Gate 2

1. Add `pc/plot_baseline.py` for packet IP length versus time, direction-separated
   traffic rate/volume, and event-centered aggregate plots. Join private event
   onsets only in the evaluator/plotting stage and show alignment uncertainty.
   Keep event-centered time out of the model feature table.
2. Audit data lineage from PCAP to metadata, windows, features, labels, splits
   and metrics. Check clock alignment, capture gaps, natural versus scheduled
   events, startup effects, schedule duplication and forbidden feature columns.
   Investigate whether any result is driven only by known periodic clock slots.
3. Proposed Gate 2 rule, frozen before test scoring: at least one preselected
   detector has pooled test F1 and balanced accuracy above both reference point
   estimates, shows improvement on both test sessions, and exceeds the 95th
   percentile of the random reference F1 distribution. Plots must show a
   plausible timing/size relationship under the stated metadata boundary.
   This is a project acceptance rule, not a significance or universal privacy
   claim; strengthen the independent-session evidence if results are unstable.
4. If the gate fails, retain the negative result and inspect delivery/workload
   emission, class prevalence and capture visibility. Any change to event
   density, payload detail or model protocol needs a new protocol revision and
   fresh held-out schedules. Used test sessions become exploratory data and
   cannot be reused as an untouched test set.

Deliver `results/phase2_baseline_summary.json`, reviewed plots and
`docs/phase2_validation.md` with actual run IDs, exclusions, source revisions,
metrics, limitations and the gate decision. Mark M14 complete only with measured
evidence; do not populate result values in advance.

## Collection protocol and GUI integration

Extend `pc/experiment_control.py` and `experiment_gui.py` incrementally:

- Add real-demo versus scheduled-experiment mode, schedule selection/seed,
  capture interface and analysis duration. Keep credentials in existing local
  files and keep observer confirmation explicit for physical demonstrations.
- Sequence: validate prerequisites → create folder → broker/TLS check → upload
  sources/schedule → subscriber ready → capture ready → fresh Pico boot → clock
  alignment and warm-up → analysis interval → drain → restore → close capture
  and processes → quality/reconciliation reports. Specify synchronization marker
  handling without soft resets or concurrent ownership of the serial port.
- Stop/window-close must retain partial logs and stop/reap capture and client
  processes after board cleanup. A capture-start failure prevents the run; an
  unexpected capture exit must fail the session and initiate cleanup.
- Keep capture, alignment, delivery and dataset acceptance statuses distinct.
  A successful M09-style capture is not automatically an accepted M10/M11 run.

Use the existing timestamped session root with these additional directories:

| Location | Content / allowed readers |
|---|---|
| `pcaps/` | Raw encrypted PCAP, capture quality; collector/exporter only |
| `events_private/` | Realized schedules, events, clock maps, private manifests and labels; evaluator only |
| `metadata_only/` | Whitelisted packet rows and unlabeled feature windows; model feature loader |
| Existing session root | Device, broker and subscriber logs/config backups; private diagnostics |
| `results/` | Reviewed aggregate reports/plots; no credentials or raw captures |

Store source/config hashes, hardware/firmware, tool versions, protocol revision,
analysis boundaries, schedule-group ID and exclusion reasons in the private
session manifest. Keep an immutable raw bundle and derived-file checksums.
Copy only whitelisted features and the appropriate split's labels into the
training/scoring boundary; the learner should not traverse raw session folders.

## Verification and completion checklist

- M10: deterministic schedule/replay, filter/hysteresis paths, invalid readings,
  cancellation, tick rollover and clock drift; then physical scheduled-run proof.
- M11: mixed-flow PCAP fixtures, directions/byte units, ACK/retransmission policy,
  malformed/truncated inputs, tool failure, whitelist rejection and a live capture.
- M12: edge timestamps, empty windows, uncertain onsets, duplicate schedules,
  split disjointness and preprocessing isolation.
- M13: reproducible metrics, reference models, feature-column enforcement and
  held-out-session evaluation; no test edits merely to make results pass.
- M14: regenerate plots/reports from saved manifests and independently review
  the evidence boundary before checking Gate 2.

Run relevant syntax and behavior checks after each implementation increment.
Use the two pilot runs to freeze proposed timing, schedule and dataset choices;
record changes explicitly. Owners should be assigned when each milestone starts.
M12 is complete: both pilots passed, the protocol was frozen on 2026-12-25 at
16:01:23 UTC, and all eight nonpilot sessions were collected after that freeze.
`data/m12_dataset_v1/events_private/dataset-manifest.json` reports
`accepted_for_training: true`, session/schedule disjointness and both classes in
every split. The [M12 workflow](M12-pi.md) records the source bindings and
acceptance evidence. M13 used the fixed training/validation/test splits with
pilots excluded and preprocessing fitted on training only. Its frozen primary
detector achieved F1/balanced accuracy 1.0 and zero false positives across 240
held-out windows. M14 [reviewed the signal and timelines](phase2_validation.md); Gate 2 passed.

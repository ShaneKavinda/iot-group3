# M20 plan: collect and audit the final dataset

Status: **M20 complete**, 2026-12-29. All 32 reserved final recordings passed
the independent audit ([summary](../results/m20_summary.json): `ok: true`,
`milestone_complete: true`); the private dataset is in `data/phase4_dataset_v1/`.
M21 model training and performance comparison have not started.
Follow the explicit commands in [M20-collection.md](M20-collection.md). M19 is complete. Use the
[frozen protocol](../experiments/phase4_protocol.json),
[manifest template](../experiments/phase4_manifest.example.json) and private
`data/m19_freeze_v1/reservations.json` unchanged. M20 does not train models or
compare inference performance; that remains M21 work.

1. **Implement a resumable collector: `pc/run_m20.py`.** Reuse
   `ExperimentController` and the pilot collector's checks. Verify protocol,
   reservation and schedule hashes before collecting the 32 assignments in
   their recorded block/mode order. Support one block at a time (roughly
   45 minutes) without reordering assignments.

2. **Persist progress and every attempt.** Track assignments as pending,
   running, accepted or rejected. Resume from the first unfinished assignment
   and stop on failure. An explicit retry uses the same mode, schedule and split
   with a fresh device session ID. Retain failed attempts, exclusion reasons
   and deviations. Never overwrite evidence or silently change the frozen
   protocol; firmware/settings changes require explicit protocol review.

3. **Populate the manifest template automatically.** Record artifact paths and
   hashes, deployed source hashes, configuration checksums, observed software
   versions, network settings, faults and audit results. Verify frozen firmware
   and settings before collection. Record the actual No SMPS setting rather
   than assuming it. Keep credentials and private evidence out of tracked files.

4. **Build the four-mode dataset.** Add a small phase-4 builder reusing
   `make_windows` and `label_windows`, with the frozen window and labeling rules.
   Keep the existing B0-only builder unchanged. Preserve metadata-only features
   separately from private labels and exclude all pilot recordings.

5. **Implement the final audit: `pc/check_m20.py`.** Require:

   - Exactly 32 accepted assignments with distinct device session IDs.
   - Four training, two validation and two test sessions per mode.
   - Matching frozen sources, schedules, settings and shared controls.
   - Passing capture, clock, delivery and mode-specific defense checks.
   - Traceable artifacts, exclusions and reruns, with each paired schedule block
     confined to one split and no cross-split schedule leakage.

**Validation before hardware collection:** test resume, interruption, explicit
retries, evidence tampering and split isolation using simulated runs. Confirm
that interrupted or failed attempts cannot be promoted to accepted recordings.

**Exit:** all 32 reserved assignments are collected and the resulting dataset
passes the final audit, with complete provenance and documented exclusions.
Only then close M20. M21 performs model training and performance comparisons.

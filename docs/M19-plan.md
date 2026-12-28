# M19 plan: pilot and freeze the comparison

Status: **M19 complete**, 2026-12-28. All eight pilots passed fresh review;
the settings below are frozen unchanged. See [review](../results/m19_summary.json),
[protocol](../experiments/phase4_protocol.json) and
[manifest template](../experiments/phase4_manifest.example.json).
M20 final collection and model evaluation have not started.

1. **Collect two pilot blocks: eight recordings.** In each block, replay one
   fresh schedule across B0, D1, D2 and D3 using distinct device sessions and a
   recorded randomized mode order. Use the normal `scheduled` workload; the
   M18 outage/stall profile stays separate. Exclude pilots from final evaluation.

   A block means **four new physical recordings of the same event schedule**,
   one per mode. The second block uses a different fresh schedule. Thus there
   are two schedules and eight distinct device sessions, not eight schedules.
   Matching the schedule within a block controls event timing when comparing modes.

   GUI procedure for each block:

   - Record the randomized four-mode order and choose an unused event seed.
   - Select `scheduled`, 600 s and 15 episodes, with capture enabled and replay
     empty. Run the first mode in that order; retain its saved
     `events_private/schedule.json`.
   - For the other three modes, select that file as the replay schedule and
     keep duration, thresholds and other controls unchanged. Each run creates
     its own session ID and capture/log folder automatically.
   - Start block two with a different unused seed and replay cleared, then
     repeat. Record each block/mode's run folder and schedule hash.

   Collection already works in the existing GUI; no firmware change is needed.
   `pc/run_m19_pilots.py` prepares the two-block run sheet and runs all eight
   recordings automatically, reusing existing capture, delivery and mode-contract
   checks. Window prevalence/ambiguity review remains a separate M19 step;
   the full `build_dataset.py` collection check is still B0-only.
   The M18 integration collector is not used for these normal scheduled pilots.

   Follow the [automated pilot runbook](M19-pilots.md) for bench preparation,
   plan creation/inspection, launch commands, monitoring and failure handling.
   Collection takes roughly 90 minutes plus checks and leaves pilot review and
   protocol freeze pending. Private collector test output:
   `data/m19-pilot-collector-tests.log` (379 tests, OK, 13 opt-in skips).

2. **Review feasibility and freeze settings.** Pilots confirmed these settings:

   | Setting | Frozen value |
   |---|---|
   | Duration | 600 s analysis, 15 s warm-up, 5 s tail |
   | Sampling / filter | 1000 ms / three samples |
   | Publication | 5000 ms; existing B0-D3 delivery policies |
   | Padding | 320 bytes in D1/D3; none in B0/D2 |
   | Events | 15 activation/clearing episodes: 30 actual transitions |
   | Labels / windows | Actual transition onsets; existing 5 s M12 windows, SYN anchor and uncertainty-edge exclusions |
   | Clock uncertainty | At most 0.5 s, using the existing USB clock mapping |
   | Controls | Same firmware, sensor processing, thresholds, topic, QoS 0, TLS 1.3, AP/location and recorded No SMPS setting |

   Inspect positive/negative window counts, ambiguity, captures, delivery,
   slot/padding behavior, reconnects and heap. Review the small B0/D1 heap margin
   explicitly. Any setting change is versioned and rechecked with pilots before
   freezing; model scores do not guide pilot choices.

3. **Reserve the final collection before M20.** Frozen target: eight independent
   sessions per mode, split **four training / two validation / two test**: 32 final
   recordings, plus the eight pilots. Reserve eight fresh schedule blocks and
   their split assignments. Replay each block across all four modes and keep
   the entire block in one split. Use a seeded, balanced mode order, with each
   mode appearing in each ordinal position twice across the eight final blocks.
   Reservations are saved in `data/m19_freeze_v1/reservations.json`. Changes to
   this target after freeze require an explicit protocol revision.

4. **Save the protocol and manifest template.** Produce
   `experiments/phase4_protocol.json` and `experiments/phase4_manifest.example.json`
   with settings, schedule/split assignments, order seed and run order, source
   hashes, versions, network settings, artifact paths/hashes and quality rules.
   Retain M12's metadata whitelist and private-label separation. Retain the
   majority/random and M14 schedule-only references for later evaluation.

   Exclude primary runs with failed capture/clock checks, missing evidence,
   source/config mismatches, resets, reconnects, publication failures,
   unexplained loss or queue overflow. Preserve excluded attempts and reasons;
   rerun the same mode/block with a fresh session ID without changing its split.
   Keep retransmissions under the existing M11/M12 policy. No sensitivity runs
   or optional modes are planned for M19.

**Exit:** eight reviewed pilots plus a versioned frozen protocol and manifest
template define a feasible, reproducible comparison. Record any pilot-driven
changes and their confirmation, then close M19. M20-M23 perform final collection,
evaluation and cost analysis.

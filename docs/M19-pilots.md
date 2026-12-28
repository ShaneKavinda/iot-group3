# M19 automated pilot collection

Status: **M19 complete**, 2026-12-28. The collection procedure below remains a
reference; accepted evidence and the M20 handoff are recorded at the end.

This procedure collects **eight new recordings**: two blocks, each replaying one
fresh schedule across B0, D1, D2 and D3 in a saved randomized order. It uses the
normal `scheduled` workload, with no injected outage or loop stall. All recordings
are pilots excluded from final evaluation. See the [M19 plan](M19-plan.md) for
the later review and protocol-freeze steps.

## 1. Prepare the bench

Run commands from the repository root using the existing `.venv` environment.

- Connect the provisioned Pico/BMP280 on COM8. Close serial monitors and finish
  any GUI experiment. Stop any separately running broker on the experiment port;
  the collector starts and closes its own broker.
- Keep the existing TLS credentials, broker configuration and capture tools
  provisioned as in [setup](../README.md). Use the tested **No SMPS** PC adapter
  setting from [M16](M16-pi.md); the collector does not change Windows settings.
- Choose a previous successful run whose capture interface and Pico/broker
  addresses still match the bench. The example below uses an accepted M18 run.
  A stale Pico address causes the runner to abort at boot.
- Keep firmware, thresholds, AP/location and network settings unchanged through
  both blocks. The collector deploys current application files and rejects
  firmware changes after planning.

The defaults are 600 s analysis, 15 s warm-up, 5 s tail, 15 alarm episodes,
1000 ms sampling, 5000 ms publication and a 320-byte D1/D3 target. Each episode
has activation and clearing: 30 planned transitions per recording. Real sensor
sampling continues alongside scheduled alarm inputs. No manual warming is needed.

## 2. Create and inspect the plan

```powershell
.venv\Scripts\python.exe pc/run_m19_pilots.py `
  --reference-run data/experiments/20261228T121535_588395Z --plan-only
```

This performs preparation without touching the board. It prints a plan path
under `data/m19_pilots/<UTC timestamp>/` and saves:

- `pilot-plan.json`: settings, firmware hashes, event seeds, order seed and eight
  ordered assignments, initially with `status: planned`.
- `pilot_01.json` and `pilot_02.json`: the two different block schedules. All four
  modes in a block replay the same file and hash.

Inspect the plan before starting. Seeds are chosen automatically and checked
against known experiment schedules and existing pilot plans. To choose them
explicitly when creating a plan, add `--seeds 19001 19002 --order-seed 19`; these
are examples and must be replaced if already reserved. Use `--port COM9` during
preparation only if the provisioned board uses a different port.

## 3. Start the eight-run batch

Use the exact path printed above, replacing `PLAN_ID`:

```powershell
.venv\Scripts\python.exe pc/run_m19_pilots.py `
  --plan data/m19_pilots/PLAN_ID/pilot-plan.json
```

An existing prepared plan is available at
`data/m19_pilots/20261228T124859_245302Z/pilot-plan.json`; use it only while its
status is still `planned` and the bench/firmware still match its settings.

The script runs sequentially in the saved order, creates a fresh session and
run folder each time, and restores the board configuration through the existing
runner's cleanup. Allow roughly **90 minutes plus setup and checks**. Leave the
terminal open and the board connected. Omitting `--plan-only` in step 2 prepares and starts
a new batch immediately; step 3 is unnecessary in that case.

## 4. Monitor and handle failures

Terminal messages identify block, mode and stage. The plan records each
assignment's status and `run_directory` under `data/experiments/`.

The collector checks M10 delivery/clock evidence, M11 capture quality and hashes,
recorded firmware/schedule hashes, and the existing B0/D1 or D2/D3 defense
contract. It also requires eight distinct device session IDs. It stops on the
first failure and retains the run folder and error in the plan.

Inspect that folder's `session.json`, `summary.json`, `device.log`,
`subscriber.log` and `pcaps/quality-report.json` as applicable. A completed check
is saved as `pilot-collection-check.json`; `pilot-assignment.json` identifies the
block/mode and explicitly tags the run `split: pilot`.

For a normal interruption, press Ctrl+C once and allow cleanup to finish. Started,
failed and interrupted plans cannot be resumed by this script. Preserve them,
review the cause, then prepare a new plan. Do not edit statuses or overwrite
failed evidence to make an old plan runnable.

## 5. Review before closing M19

Successful collection exits with code 0 and saves `status: collected`, all eight
assignments collected, `pilot_review_pending: true` and `protocol_frozen: false`.
This confirms collection checks, not completion of M19.

Review event/window prevalence and ambiguity, captures, delivery, latency, heap
and stability across both blocks. All-mode window/dataset review still needs the
PC-side adaptation identified in the plan; `build_dataset.py` remains B0-only.
Confirm any pilot-driven setting changes, reserve final schedules/splits and
balanced order, then write the frozen protocol and manifest template. Keep these
eight pilots out of final training, validation and test sets.

Full host suite: **379 tests, OK, 13 opt-in skips**, including
simulated sequencing and failure/interruption checks. Its prepared real plan
passed preflight; that software validation did not execute the eight recordings.

## Accepted review and freeze

Batch `20261228T133310_777377Z` completed eight physical recordings, followed by
fresh M10/M11/mode-contract checks and metadata-only window/private-label
generation in every mode. Each recording has 120 windows: 30 positive, 90
negative and zero ambiguous exclusions. Totals: **960 windows, 240 positive,
720 negative**. The feature schema hash matches M12 exactly.

No workload, timing, padding or labeling settings changed after pilot review.
No runtime exhaustion, reconnect or queue overflow was observed. Minimum sampled
heap was 128 B in B0 and 288 B in D1; this is accepted as a documented limitation,
not evidence of safe transient allocation margin. Final-run failures must be
retained and excluded under the frozen rules. Driver settings were not saved
for the pilots; no retrospective No SMPS attribution is made. Record the setting
explicitly in final manifests.

Frozen at **2026-12-28 15:27:53 UTC**:

- [Protocol](../experiments/phase4_protocol.json): unchanged settings, rules,
  source hashes, feature schema, controls, exclusions and references.
- [Manifest template](../experiments/phase4_manifest.example.json): a planning
  template for M20, not an already populated runtime manifest.
- [Review evidence](../results/m19_summary.json): per-pilot prevalence, heap,
  queue, uncertainty and artifact hashes.
- Private `data/m19_freeze_v1/reservations.json` and `schedules/`: eight new
  schedule patterns/seeds, disjoint from pilots and archived recordings; 32
  reserved assignments, four train/two validation/two test sessions per mode.
  Every paired four-mode block stays in one split. With order seed 19019, each
  mode occupies each position twice across the eight blocks.

Fresh review uses `pc/freeze_m19.py`, which imports existing M12 window/label
functions directly and leaves the B0-only dataset builder unchanged. It writes
fresh raw-capture-derived metadata, features and private labels under the private
freeze directory. It refuses to overwrite an existing protocol/template.

```powershell
# Original freeze invocation; already completed, not a command to rerun over it.
.venv\Scripts\python.exe pc/freeze_m19.py `
  --pilot-plan data/m19_pilots/20261228T133310_777377Z/pilot-plan.json `
  --output data/m19_freeze_v1 --order-seed 19019
```

Final software validation: **384 tests, OK, 13 opt-in skips**, including
disjoint reservation patterns, balanced positions, split grouping and refusal
to freeze failed reviews or overwrite prior artifacts. Private log:
`data/m19-freeze-tests.log`. Python compilation and whitespace checks pass.

M20 must consume the frozen reservations and fill the manifest template while
collecting fresh recordings after the freeze time. The pilot collector is for
pilots only and does not collect the reserved 32-run final set. No M20/M21
collection, model fitting or final scoring was performed for M19.

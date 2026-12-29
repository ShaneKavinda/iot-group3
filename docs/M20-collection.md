# M20 final collection and audit

Status: **M20 complete**, 2026-12-29. All 32 final recordings were accepted and
the independent audit passed ([summary](../results/m20_summary.json):
`ok: true`, `milestone_complete: true`); the procedure below remains the
reference. Private accepted evidence is under `data/m20_collection/` and
`data/phase4_dataset_v1/`.

The host tooling implements [M20-plan.md](M20-plan.md). Commands below run from
the repository root in PowerShell. These commands have host tests and were used
for the complete physical M20 collection.

## 1. Prepare the bench

- Keep `experiments/phase4_protocol.json`, the manifest template, frozen firmware,
  and `data/m19_freeze_v1/` unchanged. The private reservation files must exist.
- Use the same provisioned Pico, TLS certificates, broker/client configuration,
  serial port (the frozen default is COM8), AP, channel and bench location.
- Install the existing project dependencies and Wireshark/Npcap as described in
  [M19-pilots.md](M19-pilots.md). Close serial monitors and other experiment
  runners. The experiment controller manages its own broker.
- In Windows adapter properties, select **No SMPS** for MIMO Power Save Mode.
  The helper reads this setting before and after each run and refuses other
  values; it never changes the driver setting. Use an account that can read
  NetAdapter properties and capture packets.
- Confirm the reference capture's interface, Pico IP and broker IP are still
  correct. The reference supplies capture endpoints only; its recording is
  never included in the final dataset.
- Record the actual AP identifier, channel and physical location. These three
  fields are operator observations, not automatically measured Wi-Fi values.
  Keep the bench fixed and verify them before each collection invocation.

## 2. Initialize once

Replace the three angle-bracket values with actual bench observations:

```powershell
python pc/run_m20.py init --state data/m20_collection/state.json --reference-run data/experiments/20261228T121535_588395Z --adapter "Wi-Fi" --ap "<actual AP identifier>" --channel "<actual channel>" --location "<actual bench location>"
python pc/run_m20.py status --state data/m20_collection/state.json
```

Initialization checks the frozen hashes, source files and configuration, and
creates 32 pending assignments without accessing the board. It copies the
already reserved order and splits; it does not generate new schedules.
If the reference endpoints are obsolete, use a verified capture with the correct
endpoints. Do not edit the frozen protocol to bypass a mismatch.

## 3. Collect the eight blocks

```powershell
python pc/run_m20.py collect --state data/m20_collection/state.json
python pc/run_m20.py status --state data/m20_collection/state.json
```

Each invocation collects the first unfinished block in its reserved mode order,
about 45 minutes for four recordings. Repeat until status reports 32 accepted
assignments. Accepted assignments are skipped on resume. Each recording uses
the normal `scheduled` workload and a fresh device session. The M18 outage/stall
profile is separate. To collect all remaining blocks in one invocation:

```powershell
python pc/run_m20.py collect --state data/m20_collection/state.json --all
```

Allow roughly six hours plus setup and audit time for all eight blocks.
The collector stops at the first failure. Do not run multiple collectors.

## 4. Resolve failures explicitly

Inspect the first unfinished assignment in `state.json`, its attempt directory,
and its `run_directory` logs. Retain every failed or interrupted attempt. Explain
the failure and correction, then retry the same assignment:

```powershell
python pc/run_m20.py collect --state data/m20_collection/state.json --retry --reason "Explain the observed failure, review and correction"
```

The retry preserves the schedule, mode and split and creates another attempt.
It also continues the rest of that block if successful. Never mark an attempt
accepted by editing state. Firmware or frozen-setting changes require protocol
review; do not reseal files to bypass the checks.

For a normal interruption, press Ctrl+C once and allow controller cleanup to
finish. An abrupt process/host termination may leave `state.lock`. Confirm the
old collector, its serial operation and owned broker have stopped before
manually removing **only** `data/m20_collection/state.lock`. Then use an explicit
retry with an explanation. The collector does not remove stale locks itself.

## 5. Build and independently audit

Once all 32 assignments are accepted:

```powershell
python pc/build_phase4_dataset.py --state data/m20_collection/state.json --output data/phase4_dataset_v1
python pc/check_m20.py --state data/m20_collection/state.json --dataset data/phase4_dataset_v1 --output results/m20_summary.json
```

The builder creates a new directory and refuses to overwrite an existing one.
Failed builds retain partial evidence; investigate and use a new output directory
for the next build. The independent audit re-extracts all original captures and
regenerates features, labels and manifests. Allow additional processing time.
Exit code zero and `ok: true`, `milestone_complete: true` in the summary are
required to close M20. A missing recording or any changed evidence fails closed.

The audit requires exactly 32 distinct accepted sessions, four train/two
validation/two test sessions per mode, the reserved paired schedules and splits,
both classes per mode/split, frozen shared controls, and passing capture, clock,
delivery and defense checks. Pilots and pre-freeze recordings are excluded.

## Evidence and completion

`data/m20_collection/attempts/` holds observed versions, network snapshots,
per-run reviews and hashed accepted manifests. Raw sessions remain under
`data/experiments/`. Keep these private, including configuration checksums and
schedule/split information; do not commit credentials or raw captures.
Dataset `metadata_only/windows.csv` files contain the frozen feature whitelist.
Labels are under `events_private/`. The root dataset manifest is provenance,
not model input. No training or final performance comparison occurs here.

After a successful physical collection and audit, review exclusions and reruns,
record the dataset location and audit result in the milestone tracker, and then
check M20 complete. Logged LED commands are not optical measurements; sampled
heap values do not measure transient allocation peaks.

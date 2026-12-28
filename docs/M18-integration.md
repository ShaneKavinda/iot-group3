# M18 defense integration

Owner: Codex, 2026-12-28. **M18 complete; Gate 3 passed.** Fresh audits of four
physical recordings pass the source-matched integration gate. M15-M17 acceptance
records remain separate from this integration protocol.

## Shared workload and delivery policies

Select **m18-integration** in the experiment console, with **420 s** analysis,
source upload, managed local broker and packet capture enabled. Leave replay
empty. Collect one run in each of **B0, D1, D2 and D3**, using the same topic,
QoS 0, 1 s sampling, 5 s periodic publication and 320-byte D1/D3 padding target.
The saved workload adds 15 s warm-up and 5 s tail; recording covers 442 s.

The frozen `m18-integration-v1` profile uses the existing real sensor/filter/LED
and publisher paths. It generates 22 scheduled alarm transitions, including a
healthy burst with 3 s input steps. It deliberately stalls the loop for 2 s at
94 s, stops its owned broker at 115 s, restarts it from the first observed sample
at/after 305 s and allows the queue/reconnection state to recover. Offline input
steps are 20 s apart, allowing B0/D1's possible two blocking 5 s reconnect calls
between changes without silently skipping planned transitions.

| Mode | Alarm policy | Payload policy |
|---|---|---|
| B0 | Immediate extra attempt; no queue/replay if the attempt fails | Natural JSON length |
| D1 | Same immediate attempt policy as B0 | Exactly the shared padding target |
| D2 | Oldest alarm replaces telemetry in a slot; eight-event queue; drop oldest on overflow | Natural JSON length |
| D3 | Same slot/FIFO/overflow policy as D2 | Exactly the shared padding target |

B0/D1 may lose alarms during the deliberately unavailable broker interval.
Every such event must be reported as a failed immediate attempt, or as a QoS 0
loss within the bounded broker-stop detection window. Unexplained loss outside
that window fails. D2/D3 must deliver every surviving FIFO alarm and explicitly
account for overflow drops. These policies are not changed to force equal
delivery outcomes across modes.

## Checks

`pc/check_m18_run.py` validates the frozen schedule and hashes, actual threshold
transitions, continuous valid real-sensor samples, clock mapping, logged LED
commands, publication IDs, subscriber TLS/recovery, sampled heap and restoration.
It checks each successful receipt against the device's topic, session, kind,
event ID and payload byte count. Immediate-mode healthy periodic publications
must retain their 5 s cadence; healthy immediate alarms must be attempted within
0.5 s of their independently logged transition. Their receipt latency is reported
separately, without imposing a fixed-rate wire contract on B0/D1.
Fixed-rate modes retain the unchanged
0.5 s slot/packet bounds and the existing queue replay audit.

New private `M18 reconnect_start`/`M18 reconnect_finish` logs measure every
reconnect attempt on the Pico clock. They do not change the reconnect algorithm.
Timeout capture exclusions require a matched, measured 4.5-6 s failed attempt;
data-bearing connections must still complete verified TLS 1.3. Shared capture
helpers retain the private filenames `m16-host-actions.jsonl`, `m16-packets.csv`
and `m16-stress-quality.json`; these are integration diagnostics, not model input.

The aggregate `pc/check_m18.py` requires all four per-run audits to pass, four
distinct sessions, matching hashes for all nine deployed application files,
an identical frozen schedule, shared topic/QoS and the same D1/D3 padding target.
It emits `gate3_passed: false` for missing, failed, stale or mismatched evidence.
The ordinary M16 runner, profile guard and acceptance limits remain unchanged.

The LED audit pairs every interior sample with its command. It also accounts
for at most one healthy closing diagnostic after the complete scheduled span:
the recorder may stop on that diagnostic before reading its following JSON
sample. Earlier missing/mismatched samples and extra interior diagnostics fail.
Regression tests cover both the accepted closing boundary and rejected
interior extras. This adjustment does not change delivery or timing limits.

## Collect and review

Set the capture endpoints correctly; the Pico reports its actual IP on boot.
Use the tested PC Wi-Fi configuration from [M16](M16-pi.md) when appropriate,
and record driver/network settings separately. The collector does not change
Windows adapter settings or restore a setting it did not change.

To automate collection on the provisioned bench, reuse a known capture setup:

```powershell
.venv\Scripts\python.exe pc/run_m18.py `
  --reference-run data/experiments/20261228T104533_178371Z
```

The collector deploys current sources, runs the modes sequentially, stops on a
failed run and saves a collection manifest plus its combined acceptance report
under `data/m18_collections/`. Each run uses the existing configuration/broker
cleanup. `--modes D3` collects a single mode for diagnosis; it cannot pass Gate 3.
`--network-record PATH` attaches an existing adapter observation to the run logs.

For GUI recordings, audit each run and then combine the four folders:

```powershell
.venv\Scripts\python.exe pc/check_m18_run.py --run data/experiments/RUN_ID
.venv\Scripts\python.exe pc/check_m18.py `
  --b0-run data/experiments/B0_RUN --d1-run data/experiments/D1_RUN `
  --d2-run data/experiments/D2_RUN --d3-run data/experiments/D3_RUN
```

Replace the example IDs with actual private run folders. Preserve failed runs;
after changing firmware, collect a source-matched set before sign-off. Earlier
M16/M17 captures are not substitutes for this all-mode profile.

## Validation scope

### Accepted physical set

The [combined acceptance report](../results/m18_summary.json) records
`ok: true`, `milestone_complete: true` and `gate3_passed: true` for:

| Mode | Accepted run | Received messages | Alarm outcomes | Minimum sampled heap |
|---|---|---:|---|---:|
| B0 | `20261228T114425_677776Z` | 62 | 13 received; nine failed immediate attempts during outage | 544 B |
| D1 | `20261228T115928_066854Z` | 63 | 13 received; nine failed immediate attempts during outage | 192 B |
| D2 | `20261228T120731_576163Z` | 46 | 20 received; two oldest-event overflow drops | 22,320 B |
| D3 | `20261228T121535_588395Z` | 47 | 20 received; two oldest-event overflow drops | 22,448 B |

Each recording contains all 22 actual threshold transitions and matching LED
commands; all received alarm states agree with their historical event IDs.
B0/D1 each attempted 97 publications and explicitly failed 34 during the outage.
B0 additionally lost one QoS 0 telemetry message at broker stop. D2/D3 each
recorded 47 returned publish calls plus one explicit publication failure; D2
lost one of those telemetry messages at broker stop. These bounded losses are
reported by sequence ID; no unexplained loss or surviving-alarm loss is accepted.

Both fixed-rate modes reached queue depth eight and have **zero off-slot data
packets** after accounting for the planned stall/outage; the unchanged tolerance
is **0.5 s**. All D1/D3 payload attempts and valid receipts meet the shared
**320 byte** target. Captures contain respectively **340, 352, 267 and 266**
selected frames, with verified TLS 1.3, no truncation, no capture drops and no
unexplained TCP gaps. Their initial/recovered TLS flows and timed-out SYN-only
attempts are individually reviewed by the capture audit.

The four distinct device sessions use the identical frozen schedule and
matching hashes for all nine deployed files; each also matches the current
firmware worktree at acceptance. Topic `iot/group3/sensor`, QoS 0, sensor
processing, padding target and TLS configuration remain consistent. All four
restored the saved configuration and commanded the LED off. Real sensor reads
continued throughout the injected alarm workload.

The collector attached the pre-collection **No SMPS** observation from
`data/m18-network-observation.json`; it did not alter Windows adapter settings.
This is a recorded bench condition, not proof of the cause of earlier delays.
The B0/D1 heap minima are small and remain an explicit headroom limitation for
M19 pilots; no exhaustion occurred in these bounded runs, and transient
allocation peaks were not measured.

Reproduce the full gate:

```powershell
.venv\Scripts\python.exe pc/check_m18.py `
  --b0-run data/experiments/20261228T114425_677776Z `
  --d1-run data/experiments/20261228T115928_066854Z `
  --d2-run data/experiments/20261228T120731_576163Z `
  --d3-run data/experiments/20261228T121535_588395Z `
  --output data/m18-acceptance-recheck.json
```

### Retained rejected attempts and boundary review

`20261228T112343_345959Z` stopped before deployment because the sandboxed broker
could not read its password file. The outside-sandbox attempt
`20261228T112720_614061Z` contains startup Wi-Fi/publication failures and a
**1.172 s** clock uncertainty (rounded up); it remains rejected. The accepted
B0 retry initially exposed the closing-diagnostic audit boundary described
above. Regression-tested handling of that boundary accepts the complete raw
recording, with no relaxation of the timing, interior LED or delivery checks.
Its original controller summary retains the earlier checker failure; the fresh
per-run and combined audits are the acceptance authority. No Pico firmware
change was made between the accepted B0 and subsequent D1-D3 recordings.

### Host checks

Host tests execute the real loop, filter, LED calls, publisher, encoder and
profile in all four modes with immediate refusals and 5.018 s reconnect timeouts.
Negative tests reject missing/duplicate delivery, incorrect LED commands,
padding-size violations, late fixed-rate packets, incomplete reconnect probes,
missing mode/capture evidence and mismatched sources, schedules or settings.
Capture-dissection stubs in these tests are explicitly synthetic and are not
physical acceptance evidence.

Initial software validation on 2026-12-28: **368 tests, OK, 13 opt-in skips**;
private output `data/m18-host-tests.log`. After the closing-boundary and
historical-alarm-state regressions were added, final validation reports
**372 tests, OK, 13 opt-in skips**, in `data/m18-host-tests-final.log`.
Python compilation and whitespace checks pass. CLI help and bench preflight also
passed before physical collection. The initial sandboxed collection could not
open the provisioned broker password file and stopped before deployment; that
failed attempt remains separate from the outside-sandbox collection.

LED evidence here is the logged command and host-verified output call, not an
independent physical visual observation. Sampled heap does not measure transient
allocation peaks, and bounded runs do not establish long-term reliability.

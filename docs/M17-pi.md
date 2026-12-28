# M17 combined padding and constant-rate publication

Owner: Codex (implementation/review), Shane (physical run), 2026-12-28.
**M17 complete: physical combined-mode acceptance passed.**
M16's separate No SMPS bench acceptance is recorded in [M16](M16-pi.md).
D3's own accepted run is recorded below. The 0.5 s timing bound remains unchanged.

`DEFENSE_MODE="D3"` selects the existing shared encoder and slot publisher:

- Exactly one application publish per healthy `PUBLISH_MS` slot, replacing
  telemetry with the oldest queued alarm when one is available. Alarm changes
  enqueue events without an immediate extra publish.
- Every final MQTT application payload is exactly `PADDING_TARGET_BYTES`
  (default **320 bytes**), including telemetry and activation/clearing alarms.
  Overflow refuses publication without truncation or an unpadded fallback.
- The D2 bounded queue (eight alarms), oldest-event drop logs, reconnect-only
  slots, failed-alarm retention and missed-slot policy apply unchanged.
- The same topic, QoS, logical JSON schema, certificate verification, sensor
  processing and LED path apply across B0-D3. The optional encrypted `pad`
  string is accepted by the existing subscriber.

The runner and GUI offer D3, deploy the same shared modules, record mode and
target in the manifest and restore the saved board configuration. No library
APIs or TLS settings were introduced for this milestone.

## Verification

Run the host suite from the repository root:

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests
```

`tests/test_m17.py` runs the real sensor loop and publisher against simulated
clocks, including alarms, bursts, overflow, reconnect, failed reads, slow calls
and tick rollover. It also checks a simulated scheduled recording against both
contracts together. These fixtures are software evidence, not hardware or TLS
transport measurements. Shared padding tests check byte lengths and overflow;
runner tests check D3 deployment settings.

Historical validation on 2026-12-28: the full suite reported **347 tests, OK, 13 skipped**;
the final D3-specific run reported **24 tests, OK**, including the added
extra-publication rejection case. Syntax compilation and `git diff --check`
also passed. The private full-suite log is `data/m17-host-tests.log`.

After reapplying M17 on the accepted M16 baseline and removing six redundant
inherited D2 test executions, the combined suite reports **352 tests, OK,
13 skipped**. D3 runtime checks remain in place. The current private validation
log is `data/m17-stash-cleanup-tests.log`.

## Accepted physical run

Run `data/experiments/20261228T104533_178371Z/`, session `f3726d5c81145065`,
passes fresh M10/M17 checks and independent M11 extraction from the original
PCAP. See the [aggregate acceptance evidence](../results/m17_summary.json).

| Check | Observed result |
|---|---|
| Application delivery | 124/124 messages: 94 telemetry and 30 alarm transitions |
| Padding | All 124 device attempts and receipts exactly 320 bytes |
| Fixed slots | 124 successful slots; no missing, duplicate or extra publications |
| Maximum receipt offset from slot grid | 12.1391 ms, below the unchanged 500 ms bound |
| Alert delivery | All 30 alarms received; maximum onset-to-receipt delay 5.02194 s |
| Wire timing | Zero off-slot data packets and zero slots without captured data |
| Wire sizes | Both kinds: 484 TCP payload bytes in two packets per slot |
| Capture quality | 520 selected frames, zero drops/truncation/retransmissions/unexplained gaps |
| Connection | Verified TLS 1.3, unchanged topic `iot/group3/sensor`, QoS 0 |
| Minimum sampled free heap | 22,192 bytes |
| Clock uncertainty | 50.534 ms (rounded up) |
| Restoration | Configuration restored and LED commanded off |

Fresh M17 results equal the saved `m17-summary.json`. Independently re-extracted
capture and metadata hashes match the saved M11 evidence, and all nine deployed
application source hashes match the firmware files at that review. Private review
artifacts are under `data/m17_review_20261228/`; failed earlier runs stay separate.

The board, BMP280 readings and network are real; scheduled simulated temperature
inputs exercise the normal threshold/LED/publisher path. LED commands are logged
without an independent visual observation. Windows SMPS settings were not saved
for this run, so this acceptance makes no claim that a particular driver setting
caused the successful timing. Sampled heap does not measure transient allocation
peaks, and one accepted run does not establish long-term reliability.

## Reproduce the acceptance check

```powershell
.venv\Scripts\python.exe pc\check_m17.py --run data\experiments\20261228T104533_178371Z
```

## Collect another physical run

Use the provisioned board/broker and the scheduled workload/capture procedure in
[M16](M16-pi.md), selecting **D3** and a **320 byte** padding target in the GUI.
Keep the same topic, QoS, sampling interval and 5 s publication interval used by
the comparison runs. Retain the completed private run folder and restoration
evidence. Audit that folder:

```powershell
.venv\Scripts\python.exe pc\check_m17.py --run data\experiments\RUN_ID
```

The command saves `m17-summary.json` and exits nonzero on failure. It reuses
M10 alignment/delivery and M16 slot, heap and accepted-capture checks for D3,
then requires every device attempt and valid subscriber receipt to match the
manifest's padding target. An accepted run must include legitimate activation
and clearing receipts, no extra publishes, and no off-slot captured data packets.
The original **0.5 s** timing tolerance remains in force. Review M11 capture
quality and source hashes using the existing M16 procedure before sign-off.

Application padding does not guarantee identical TCP/TLS/IP packet lengths.
Report captured wire distributions separately. Sampled heap does not measure
transient allocation peaks. Physical acceptance above applies to the recorded D3
run; [M18 cross-mode integration](M18-integration.md) subsequently passed Gate 3
with its own source-matched physical recordings.

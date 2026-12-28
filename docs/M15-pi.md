# M15 — D1 payload padding

**Source:** [M15 in the milestone tracker](implementation_milestones.md) and
[implementation plan](iot_inference_defense_implementation_plan.md) (§6 D1,
padding implementation note).

**Status:** M15 complete. Software, physical heap/delivery measurements and
B0/D1 capture acceptance passed on 2026-12-27. Acceptance includes a tested
correction to the TCP-gap review, applied to the unchanged physical captures.
Host and loopback broker tests remain separate from this physical evidence.

## Physical measurements, 2026-12-27

The physical Pico W/BMP280 ran the same saved 600 s schedule in B0 and D1,
with 15 simulated alarm activation/clearing cycles, 1 s sampling, 5 s periodic
publication, MQTT QoS 0 and verified TLS 1.3. Real sensor reads continued.
The board reports MicroPython 1.29.0. All nine deployed application source
hashes match across the compared runs. Each run recorded 624 sensor samples,
including warm-up/tail, and delivered 124 telemetry plus 30 alarm messages.

| Measurement | B0 | D1 (second physical attempt) |
|---|---:|---:|
| Valid receipts / publications | 154 / 154 | 154 / 154 |
| Telemetry MQTT payload (bytes) | 175–184 | 320 |
| Alarm MQTT payload (bytes) | 241–247 | 320 |
| Sampled free heap minimum (bytes) | 64 | 400 |
| Sampled free heap maximum (bytes) | 101,456 | 101,632 |
| Device telemetry attempt interval (s) | 4.992–5.008 | 4.989–5.011 |
| Publication failures / reconnects | 0 / 0 | 0 / 0 |
| M10 application audit | Passed | Passed |
| M11 capture audit | Passed | Passed after recovered-gap review |
| Raw gap indications / unexplained gaps | 0 / 0 | 1 / 0 |
| Capture tool reported dropped packets | 0 | 0 |

Heap values are `free_heap_bytes` on sensor sample lines, not transient
allocation peaks. Both runs show garbage-collection cycles recovering to about
100 KB; the low minima do not establish a guaranteed allocation margin.
Subscriber receipt intervals showed network/host jitter (up to 9.163 s in B0
and 9.463 s in D1), while device attempt intervals remained near 5 s. These
timing layers must be kept separate.

Raw evidence is private and gitignored:

- B0: `data/experiments/20261227T162419_248272Z/`, session `b20a589a3dfa0438`.
- First D1: `data/experiments/20261227T163531_286027Z/`, session `55e16c2ac75f50de`.
- Second D1: `data/experiments/20261227T165942_252887Z/`, session `389cbea519cdd17e`.
- Pair schedule, board backups and attempt history: `data/m15_pair_20261227T162407Z/`.

Each directory contains `pcaps/traffic.pcapng`, device/receipt logs and quality
reports. Both physical D1 attempts delivered all 154 messages at 320 bytes.
Initially, M11 rejected each trace because one `tcp.analysis.lost_segment`
indication was treated as permanently missing data. A 37-byte segment appears
later as a retransmission in each trace. Neither has tool-reported drops,
truncation or fragmentation. A separate sandboxed retry stopped at broker
startup before touching the board; its setup failure remains in the history.

The corrected `wireshark-contiguity-and-unseen-ack-v1` review uses Wireshark's
existing final stream-contiguity fields rather than implementing a TCP stack.
Each direction must have contiguity count 1, with no ACKed-unseen or spurious
retransmission indications. Both D1 traces meet these requirements. Original
gap flags and retransmissions remain in the reports and packet rows; unresolved
holes, drops, truncation, fragmentation and incomplete lifecycles still fail.
Wireshark 4.6+ is required for this additional review; installed 5.0.0 was used.
See the official [TCP analysis guide](https://www.wireshark.org/docs/wsug_html_chunked/ChAdvTCPAnalysis.html)
and [field/version reference](https://www.wireshark.org/docs/dfref/t/tcp.html).

Regression tests exercise the real TShark dissector with generated recovered,
unrecovered and already-ACKed-then-retransmitted traces, alongside failure
checks for capture drops, truncation, fragmentation and missing evidence.
The full host suite passed: 277 tests, 13 skipped. No existing tests were changed.
All three physical captures passed the re-audit, and raw SHA-256 digests are
unchanged. Historical quality reports and derived files are preserved under
`data/m15_pair_20261227T162407Z/acceptance_audit_20261227T172505Z/`.
Per-run `pcaps/acceptance-reaudit.json` records old/new report hashes and outcomes;
historical `session.json` files retain the original audit result.

The [aggregate report](../results/m15_summary.json) records
`pair_capture_accepted: true` and `recorded_run_evidence.ok: true`.
Its physical section includes heap/delivery measurements and accepted D1 packet
histograms, with an approved seven-column metadata CSV now released. In the
first-to-last receipt interval expanded by 1 s at each end, common B0 data-packet
lengths were 343/407 IPv4 bytes; D1's dominant larger class was 487 bytes, with
77/171/840-byte packets also present. These are observed packet sizes, not
per-message TLS record sizes. D1 application bytes increased by 67.83%; observed
outbound IPv4 bytes increased by 30.79% in that explicitly defined window,
including retransmissions. This is one measured pair, not a general overhead
or privacy-effect claim. Complete TCP byte coverage does not reconstruct
original packets lost before they reached the capture point.

![Measured heap and accepted packet-length comparison](../results/figures/m15/heap-and-wire.png)

Configuration restoration was checked against the original board backup after
collection, and LED output read back as 0. No visual LED observation is claimed.
The corrected capture-quality review resolves the remaining M15 gate. No
additional hardware recording or firmware change was needed for acceptance.

## Behavior

| Mode | Application payload | Publication timing |
|---|---|---|
| B0 (default) | Natural JSON length | Unchanged: periodic telemetry + immediate alarm publishes |
| D1 | Exact `PADDING_TARGET_BYTES` via a trailing `pad` string field | Same B0 schedule |

Overflow policy: if the empty-pad encoding already exceeds the target, the
publish fails closed and logs the error. Raise the shared target for all padded
modes instead of truncating.

Sizes are counted after UTF-8 encoding, including escaped characters and the
pad-field overhead. An exact boundary permits an empty pad string. Logical
messages are not modified; a pre-existing `pad` field is rejected. D3 is
rejected at startup until M17 implements it; [M16](M16-pi.md) implements D2.

## Target selection

Measured B0 MQTT application payloads on the physical runs were **175–185 B**
(telemetry) and **241–247 B** (alarms). The previous example default of 160 B
was too small. M15 sets:

`PADDING_TARGET_BYTES = 320`

That fits the longest observed alarm class plus pad-field overhead and float/id
headroom. Config lives in `pico/config.example.py`; set `DEFENSE_MODE = "D1"`
on the device to enable padding.

The experiment console also offers **Defense: B0 / D1** and **D1 payload target
(bytes)**. The selected values are staged temporarily and saved in `session.json`
and `manifest.json`; cleanup restores the original board configuration. The
default is explicitly B0, including when the saved board configuration says D1.
Deployment and source-hash verification include `defense.py`.

## Deliverability and parsing

- Publisher: `pico/defense.py` + `pico/telemetry.py` encode under the selected mode.
- Subscriber: `pc/subscribe_telemetry.py` accepts an optional string `pad` field
  and keeps B0 messages without `pad` valid.
- Timing API is unchanged: `publish_telemetry` / `publish_alarm` still follow the
  existing sensor-loop schedule.

## Application size versus wire size

Equal MQTT application payloads do **not** imply equal observable IP/TCP/TLS
sizes. Published B0 evidence already separates the layers:

| Layer | Telemetry | Alarm |
|---|---:|---:|
| MQTT application payload (M07) | 178–183 B | 242–244 B |
| Observed IPv4 length (M14) | ~343 B | ~407 B |

Rough non-application overhead is about 160 B. After D1, application payloads
are fixed at 320 B; wire lengths still include MQTT/TLS/TCP framing and may
merge when an alarm coincides with telemetry.

Aggregate host and physical evidence: [results/m15_summary.json](../results/m15_summary.json).

## Heap

The final D1 payload is exactly the padding target. Serialization, UTF-8 encoding,
filler and concatenation also allocate temporary buffers. Existing
`free_heap_bytes` sample/diag lines measure sampled free heap on the device;
they do not measure transient allocation peaks. The physical sampled ranges
above do not establish a guaranteed allocation margin.

## Reproduce

```powershell
.\.venv\Scripts\python.exe pc/check_m15.py --output data/m15-host-summary.json
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
$env:MQTT_INTEGRATION_TESTS = '1'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_pc_broker_integration.py -k m15 -v
```

The opt-in integration test requires OpenSSL and Mosquitto. It creates its own
temporary loopback broker and certificates; it does not exercise Pico hardware.

## Physical capture acceptance reproduction

Use the [experiment console](experiment_gui.md), select B0 and enable the M11
packet capture. Record telemetry plus a full alarm activation/clearing cycle.
Repeat with D1 at 320 bytes, keeping the topic, QoS, source versions, sensor
settings and workload the same. CLI users can select `--defense-mode D1
--padding-target-bytes 320` on `pc/run_m09.py`, together with its existing port,
output, threshold and duration arguments; capture/export remains the M11 workflow.

The measurements and acceptance above have been executed; this procedure
describes collecting another pair. Keep original recordings and their historical
quality reports. A host-only report must use a separate output path so it does
not overwrite the reviewed physical summary.

Audit the two actual run directories (replace the example paths):

```powershell
.\.venv\Scripts\python.exe pc/check_m15.py --b0-run data/experiments/B0_RUN --d1-run data/experiments/D1_RUN --output results/m15_summary.json
```

Both run directories must have a matching mode/target manifest, complete device
log with heap samples and an alarm cycle, matching subscriber receipts, and a
passing M11 export with a matching metadata SHA-256. Missing, mismatched,
duplicate or invalid receipts, overflow/runtime failures, and stale metadata fail
the audit. The paired runs must use the same topic, QoS and deployed sources.
Use `--padding-target-bytes` if both runs used a larger shared target.

The report includes application-byte histograms, sampled heap minimum/maximum,
and observed outbound IPv4 data-packet histograms. Wire histograms cover the
whole capture, including handshake packets and retransmissions; they are not
per-message TLS record measurements. Review them for merging/segmentation and
retain the M11 quality reports before making any wire-length reduction claim.
Host-only invocation leaves `recorded_run_evidence` null. Neither synthetic audit
fixtures nor loopback TLS delivery establish the physical M15 acceptance gate.

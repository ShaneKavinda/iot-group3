# M15 — D1 payload padding

**Source:** [M15 in the milestone tracker](implementation_milestones.md) and
[implementation plan](iot_inference_defense_implementation_plan.md) (§6 D1,
padding implementation note).

**Status:** Software, physical heap sampling and delivery measurements complete;
D1 wire-capture acceptance remains blocked by the strict M11 TCP-gap check.
Physical measurements were collected on 2026-12-27. Host tests and temporary
loopback broker tests remain separate from this physical evidence.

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
| M11 capture audit | Passed | Rejected: one TCP gap flag |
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
reports. Both physical D1 attempts delivered all 154 messages at 320 bytes but
failed M11: each trace has one `tcp.analysis.lost_segment` indication followed
by a retransmitted 37-byte segment. Neither has tool-reported drops, truncation
or fragmentation. The audit was not relaxed, and no accepted D1 metadata CSV
was released. A separate sandboxed retry stopped at broker startup before
touching the board; its setup failure is also retained in the pair history.

The [aggregate report](../results/m15_summary.json) records
`pair_capture_accepted: false` and preserves `recorded_run_evidence: null`.
Its physical section includes valid heap/delivery measurements and **diagnostic
only** D1 packet histograms derived without releasing a feature CSV. In the
first-to-last receipt interval expanded by 1 s at each end, common B0 data-packet
lengths were 343/407 IPv4 bytes; D1's dominant larger class was 487 bytes, with
77/171/840-byte packets also present. These are observed packet sizes, not
per-message TLS record sizes. D1 application bytes increased by 67.83%; the
diagnostic IPv4-byte comparison is not an accepted clean-capture result.

![Measured heap and diagnostic packet-length comparison](../results/figures/m15/heap-and-wire.png)

Configuration restoration was checked against the original board backup after
collection, and LED output read back as 0. No visual LED observation is claimed.
The remaining gate is a D1 capture passing the existing M11 rules, or a separately
reviewed, tested capture-quality change that explains recovered gaps without
accepting genuinely incomplete traces. Re-running longer captures blindly did
not resolve this recurring condition.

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
messages are not modified; a pre-existing `pad` field is rejected. D2/D3 are
rejected at startup until their scheduling contracts are implemented.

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

## Remaining physical capture acceptance procedure

Use the [experiment console](experiment_gui.md), select B0 and enable the M11
packet capture. Record telemetry plus a full alarm activation/clearing cycle.
Repeat with D1 at 320 bytes, keeping the topic, QoS, source versions, sensor
settings and workload the same. CLI users can select `--defense-mode D1
--padding-target-bytes 320` on `pc/run_m09.py`, together with its existing port,
output, threshold and duration arguments; capture/export remains the M11 workflow.

The measurements above have been executed; this procedure describes a new
capture acceptance attempt. Keep the rejected recordings and their original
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

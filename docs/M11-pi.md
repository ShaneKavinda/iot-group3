# M11 — Packet capture and whitelisted metadata

Status: **Complete.** Physical Pico capture passed review on 2026-12-24.
Owner: Codex (implementation/audit), Shane (physical live demo).

## Accepted physical capture

Run `data/experiments/20261224T161620_702534Z/`, device session
`b6b534492fcc04cf`, was collected in B0 real-demo mode. The existing exporter
was rerun against the original PCAP and saved lifecycle without changing the
acceptance rules. It returned exit code 0 and `ok: true`.

| Check | Observed result |
|---|---|
| Captured / selected packets | 557 / 557 |
| Exported metadata rows | 557; exactly seven approved columns |
| TCP/TLS flows | One, both directions, TLS 1.3 |
| Encrypted-record packets | 273 |
| Off-flow / decoded MQTT packets | 0 / 0 |
| Dropped / truncated / missing-segment packets | 0 / 0 / 0 |
| Fragmentation / retransmission indicators | 0 / 0 |
| Packet timestamp span | 633.854249200 s |
| Readiness and normal closure | Recorded; no forced stop |
| Application audit | Passed; 126 telemetry and eight alarm receipts |

The selected flow is Pico `192.168.8.101` ↔ broker `192.168.8.248:8883` on the
Wi-Fi interface. No PC-local subscriber or unrelated packets entered this
capture. The raw PCAP hash and regenerated CSV hash both match the saved report;
the schema loader independently accepts all rows and both directions.
Clock-origin/endpoint details remain in private capture reports, not feature rows.
Configuration restoration is recorded. This is measured physical acceptance,
separate from the earlier isolated software tests below.

See [reviewed summary](../results/m11_summary.json) and private
[capture-quality report](../data/experiments/20261224T161620_702534Z/pcaps/quality-report.json).
M11 completes the capture/metadata boundary only; labeling, held-out inference
and Gate 2 remain M12–M14.

## Run from the GUI

1. Launch `run_experiments.cmd`. Configure the normal broker, subscriber and
   workload. Either real-demo or scheduled B0 mode works; scheduled mode can
   reuse the M10 schedule. M11 does not require another physical LED observation.
2. Select **Capture Pico/broker packets (M11)** and open **Capture setup**.
3. Use **Find interfaces** and select the interface carrying Pico traffic,
   normally Wi-Fi on this bench. The loopback adapter is for local software
   tests, not the physical Pico capture.
4. Enter the Pico's current IPv4 address, broker IPv4 address and TLS port.
   The broker address/port must match the PC client configuration. The runner
   checks the Pico's boot-reported IP against the capture selection. Wireshark
   tools are found on PATH or in `C:\Program Files\Wireshark`; override the
   installation directory if needed. Install Npcap as part of Wireshark setup.
5. Start the experiment. After provisioning and subscriber readiness, capture
   opens before the fresh Pico boot. It remains active through receiver drain
   and board configuration cleanup, then closes and exports metadata.
6. Review the separate M09/M10 application status and **M11** status. M11's
   authoritative report is `pcaps/quality-report.json`. A passing application
   audit alone does not establish capture acceptance.

Stop/window-close retains partial raw evidence and performs normal cleanup.
An incomplete recording does not release feature CSV data. Capture startup
failure prevents boot; capture exit during recording/drain interrupts the run
and restores the board configuration. Check `pcaps/dumpcap.log`, `worker.log`
and `worker-status.json` for interface/permission errors.

## Files and feature boundary

| Location | Contents |
|---|---|
| `pcaps/traffic.pcapng` | Original filtered encrypted packets |
| `pcaps/capture-lifecycle.json` | Interface/endpoints/filter, tool version, readiness, closure, counts/drop statistics |
| `pcaps/worker-status.json`, `dumpcap.log`, `worker.log` | Capture worker and dumpcap diagnostics |
| `pcaps/request.json`, `stop.request` | Private worker lifecycle control |
| `pcaps/quality-report.json` | PCAP hash, capture/selected counts, quality checks, TLS evidence and private epoch origin |
| `metadata_only/packets.csv` | Approved packet rows, only after passing checks |
| `metadata_only/schema.json` | Column names, units, clock origin and ACK/retransmission policy |
| `events_private/` | M10 schedule/events/alignment; never exporter inputs |

All run artifacts remain under gitignored `data/experiments/<timestamp>/`.
Device, subscriber and broker logs/config backups remain private in the session
root. The exporter takes only a capture, flow configuration and capture-tool
lifecycle report; it never reads private application/event/subscriber records.

The CSV columns, in exact order, are:

```text
timestamp_s,flow_id,direction,ip_length_bytes,tcp_payload_bytes,tcp_flags,retransmission
```

`timestamp_s` is seconds since the first selected packet. Absolute epoch time
stays in the private quality report for later evaluator alignment. Flow IDs are
opaque local ordinals (`flow_0001` etc.); raw addresses, ports and TCP sequence
values are not exported. Direction is `pico_to_broker` or `broker_to_pico`.
Lengths are bytes; TCP flags are an integer bitmask and retransmission is 0/1.
Keep flow identifiers for grouping, not as learned M13 feature values.

The initial implementation supports explicit **IPv4** endpoints. IP length
includes the IP/TCP headers and any TLS bytes carried inside TCP, but excludes
Ethernet/Wi-Fi framing. It retains ACK-only packets and retransmissions rather
than silently dropping their overhead. This is host-interface packet metadata,
not Wi-Fi radio metadata or a TLS-record-size reconstruction. IPv6 and fragmented
IPv4 are rejected until separately supported and tested.

`read_metadata()` rejects unknown/missing columns and malformed values. Feature
data contains no payload bytes, MQTT topic/kind/IDs, decoded sensor values,
labels, schedules/seeds, event-relative time or TLS secrets.

## Capture and quality policy

The BPF filter is `tcp and host <Pico> and host <broker> and port <TLS port>`.
The exporter independently validates the direction and broker-side port, so
the PC-local subscriber and unrelated flows cannot enter feature rows.

The hidden-console worker owns dumpcap. On Windows it sends a CTRL_BREAK event
to dumpcap's own process group and waits for closure/statistics; on POSIX it
uses SIGINT. A bounded fallback stops an unresponsive owned process tree and
marks the recording failed. The worker also has a finite maximum lifetime.
Readiness requires a live capture process and an existing pcapng header before
the Pico reset. Reusing an existing capture/lifecycle directory is rejected.

Acceptance requires all of the following:

- Requested recording completed, capture was ready, normal stop/exit succeeded,
  and no forced termination occurred.
- Drop statistics are known and zero; reported packet count matches the closed
  file. Missing statistics remain `null`, never an assumed zero.
- All raw packets belong to the selected flow; no truncation, unexplained TCP
  missing-segment indication, IPv4 fragmentation or backwards timestamps.
- Each exported TCP connection has SYN/SYN-ACK, ClientHello, a TLS 1.3
  ServerHello and encrypted record packets; decoded MQTT count is zero.
- CSV contains only the approved columns and valid numeric/direction values.

Multiple complete connections are retained and their additional flow count is
reported privately; dataset inclusion/reconnect policy belongs to M12/M19.
Retransmission indicators are reported without claiming they prove capture
loss. A failed audit removes stale `packets.csv` and leaves the quality report
and raw evidence for diagnosis.

### Recovered TCP-gap review, 2026-12-27

`tcp.analysis.lost_segment` is an observation at a point in packet order, not
proof that bytes remain absent at the end of the trace. M15 exposed this
distinction: two D1 traces each contain a later 37-byte retransmission that
fills the observed gap. Their raw loss flags remain counted in
`missing_segments`; the acceptance gate now checks `unexplained_tcp_gaps`.

When loss flags occur, the `wireshark-contiguity-and-unseen-ack-v1` policy uses
the existing two-pass dissector's `tcp.stream.client.contiguity_count` and
`tcp.stream.server.contiguity_count`. Every stream must finish with count 1 in
both directions. Any `tcp.analysis.ack_lost_segment` or
`tcp.analysis.spurious_retransmission` indication prevents explaining the gap.
Absent or unsupported fields fail closed; this review needs Wireshark 4.6+.
Installed Wireshark 5.0.0 was verified against its actual field output and the
official [analysis guide](https://www.wireshark.org/docs/wsug_html_chunked/ChAdvTCPAnalysis.html)
and [TCP field reference](https://www.wireshark.org/docs/dfref/t/tcp.html).

Other acceptance gates remain in force. Actual TShark regression traces cover
fully recovered data, a persistent hole, and bytes ACKed before a later
retransmission; incomplete traces still fail. The seven-column CSV schema is
unchanged. Coverage fields stay in private quality analysis, and retransmission
packets remain in exported metadata. Reports record the policy and analyzer
source SHA-256. Coverage establishes observed byte continuity, not capture of
every original lost transmission or identical per-message wire sizes.

The analyzer runs with an isolated Wireshark configuration and an empty TLS
keylog preference. `editcap --discard-all-secrets` creates a temporary analysis
copy, so embedded secrets cannot enable decryption. Original captures are not
modified. No TLS key logger is enabled by this implementation.

## CLI and verification

List available interfaces:

```powershell
.\.venv\Scripts\python.exe pc/capture_session.py --list-interfaces
```

Re-audit an existing GUI run using its saved interface/endpoints and lifecycle
report. Replace the illustrative paths/addresses with the actual run values:

```powershell
$m11Run = 'data/experiments/REPLACE_WITH_RUN_FOLDER'
.\.venv\Scripts\python.exe pc/extract_metadata.py --capture "$m11Run/pcaps/traffic.pcapng" --output $m11Run --pico-ip 192.0.2.1 --broker-ip 192.0.2.2 --broker-port 8883
```

Those addresses are documentation placeholders, not the lab addresses. The
extractor automatically uses `capture-lifecycle.json` next to the PCAP, or accepts
`--lifecycle <path>`. An old PCAP without successful lifecycle/drop evidence is
not accepted by silently assuming zero drops. The existing M05 capture was
checked for parsing/TLS compatibility, but does not replace a new M11 pilot.

The standalone collector is also implemented. It does not boot the Pico or
start the broker; use the GUI for the complete lifecycle. Example syntax only:

```powershell
.\.venv\Scripts\python.exe pc/capture_session.py --interface REPLACE_WITH_INTERFACE --pico-ip 192.0.2.1 --broker-ip 192.0.2.2 --duration-s 60 --output data/experiments/REPLACE_WITH_NEW_FOLDER
```

Software validation covers schema/units/directions, zero-payload ACKs,
retransmissions, invalid data, unknown/forbidden columns, stale-feature removal,
unknown/drop/forced/incomplete capture gates, IP mismatch, startup failure,
configuration restoration, process cleanup and normal lifecycle ordering.
A real TShark mixed-flow fixture selects five target packets out of 15, excludes
PC-local/unrelated flows and withholds output for the invalid plaintext capture.

Verification results: 173 host tests passed (12 opt-in skips), all six desktop
smoke tests passed, and all five live broker/TLS integration tests passed,
including the M11 capture/export test. There are 15 M11-specific host/runtime
tests. Syntax and whitespace checks passed. No physical Pico was accessed for
these implementation checks.

An isolated live TLS 1.3/MQTT test uses an ephemeral loopback broker, a client
bound to a simulated Pico address and a second PC-local client. It passed
capture readiness, graceful stop, zero drops, single-flow selection and the
complete metadata export. It does not establish physical Pico acceptance.
These checks use installed Wireshark 5.0.0/Npcap 1.89 and do not weaken broker
TLS policy or use production credentials.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_m11.py -v
$env:MQTT_INTEGRATION_TESTS = '1'
$env:IOT_CAPTURE_TESTS = '1'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_pc_broker_integration.py -k m11_live -v
```

For future physical sign-off, save a new B0 Pico run through the GUI with capture
enabled, verify correct interface/IPs, and require `pcaps/quality-report.json`
with `ok: true`, nonempty approved metadata and matching capture hash. Record
its run ID alongside the already completed M05/M09 prerequisites. M11 does not
implement labeling, classifiers or Gate 2; those remain M12–M14.

CLI options/fields were verified against installed tool help and `tshark -G fields`.
References: [dumpcap manual](https://www.wireshark.org/docs/man-pages/dumpcap.html),
[TShark manual](https://www.wireshark.org/docs/man-pages/tshark.html), installed
`editcap -h`, and Python 3.14 [subprocess process-group signaling](https://docs.python.org/3.14/library/subprocess.html#subprocess.Popen.send_signal).

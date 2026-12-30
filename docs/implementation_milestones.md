# Implementation progress tracker

Source: [IoT inference defense implementation plan](iot_inference_defense_implementation_plan.md), especially sections 10 and 14. This tracker breaks its six phases into smaller deliverables; the source plan remains the reference for technical details.

Check a milestone only after its tasks and acceptance criteria pass, then record an evidence link or run/session ID. Assign an owner when starting work. If blocked, record the blocker and next action beside the milestone. The suggested two-week schedule in the source plan is illustrative; this tracker does not assign deadlines.

## Progress overview

Update the counts as milestones are completed. Optional work does not count toward the core total.

| Phase | Milestones | Completed | Exit gate |
|---|---|---:|---|
| 0. Setup and TLS feasibility | M01-M05 | 5/5 | Real sensor readings and verified device-to-broker TLS; Gate 0 passed |
| 1. IoT application | M06-M09 | 4/4 | Stable 10-minute telemetry and alarm demonstration; Gate 1 passed |
| 2. Capture and baseline attack | M10-M14 | 5/5 | Measurable held-out baseline event inference; Gate 2 passed |
| 3. Privacy defenses | M15-M18 | 4/4 | Four-mode integration accepted; Gate 3 passed |
| 4. Controlled evaluation | M19-M23 | 5/5 | Frozen inference/cost comparisons and figures independently reproduced; Gate 4 passed |
| 5. Report and demonstration | M24-M27 | 3/4 | Architecture, report and recorded-evidence demo prepared; peer reproduction/final review pending |
| **Core total** | **M01-M27** | **26/27** | Gates 0–4 passed; Gate 5 pending |

M01 and M02 can start independently. Broker setup in M03 can proceed alongside hardware work. Subsequent dependencies identify the minimum prerequisites; capture and evaluation must retain the source plan's TLS and attack-validity gates.

## Phase 0: Setup and TLS feasibility

### M01 - Establish the repository and PC toolchain

- [x] **Milestone complete**
- [x] Create the planned `pico/`, `pc/`, `broker/`, `experiments/`, `docs/`, and `results/` structure as components are added.
- [x] Record PC tools, firmware/build, and Python dependency versions.
- [x] Add example configuration and ignore local credentials, private keys, raw captures, and private logs.

**Depends on:** None.  
**Done when:** Another team member can follow setup instructions without committed secrets.  
**Owner / evidence:** Codex, 2026-11-28: [README setup instructions](../README.md), [observed versions and validation](toolchain.md), [direct dependency pins](../requirements.txt), [resolved dependency lock](../requirements-lock.txt), and [environment checker](../pc/check_environment.py). Hardware-dependent firmware/driver versions are explicitly recorded as pending M02/M04; Mosquitto provisioning remains M03. Gate 0 is not yet passed.

### M02 - Identify hardware and read the real sensor

- [x] **Milestone complete** — defined functional acceptance passed live on COM8 on 2026-11-29.
- [x] Confirm Pico W, BMP280 ID 0x58, recorded 3V3 wiring, I2C0 SDA GPIO0/SCL GPIO1, address 0x76 and matching corrected driver. SDO resistor topology remains a documented hardware follow-up.
- [x] Verify installed MicroPython v1.26.1, full board/build output, sensor ID/calibration access, valid official UF2 and matching device program-byte hash.
- [x] Log ten fresh temperature/pressure pairs with units; deployed host/device file hashes match and on-device conversion/reference checks pass.

**Depends on:** None.  
**Done when:** A saved hardware/wiring record and real sensor log demonstrate both measurements.  
**Owner / evidence:** Shane Kavinda, validated live by Codex on 2026-11-29: [hardware/wiring and live-validation record](m02_hardware_record.md), [wiring photo](m02_wiring.jpeg), [corrected log](../data/m02_sensor_log_corrected.txt), [validation summary](../data/m02_validation_ecf5787c/summary.json) (raw evidence gitignored), [firmware record](toolchain.md), corrected [driver](../pico/bmp280.py), [logger](../pico/read_sensor.py) and [10 passing host tests](../tests/test_bmp280.py). Raw evidence includes source/device hashes, uncommitted source diff, full device outputs, conversion/reference checks and read-only flash verification. Historical log remains separate. M02 completion does not pass the M04/M05 TLS gate.

### M03 - Bring up the authenticated TLS broker

- [x] **Milestone complete**
- [x] Record the PC LAN address and confirm Pico-to-PC reachability.
- [x] Configure the lab CA, broker certificate SAN, authenticated listener on port 8883, and lab-subnet firewall access.
- [x] Verify a PC TLS client can authenticate, publish, and subscribe.

**Depends on:** M01.  
**Done when:** Broker configuration and a successful PC client exchange are recorded without exposing secrets.  
**Owner / evidence:** Codex with user-provisioned lab credentials/hardware, 2026-12-03: [M03 checklist and client results](M03-pi.md), [hardware/network record](m03_network_record.md), [PC client](../pc/check_broker.py), and [reproducible firewall policy](../broker/set_lab_firewall.ps1). Effective firewall rules were inspected and Pico TCP reachability retested after the update. External off-subnet probing was not performed. Credentials, keys and detailed local evidence remain gitignored.

### M04 - Connect the Pico with verified MQTT/TLS

- [x] **Milestone complete** — live Pico W validation recorded on 2026-12-07.
- [x] Configure Wi-Fi, trusted CA, device time, required certificate validation, and hostname verification.
- [x] Publish a Pico test message and receive it on the PC.
- [x] Record free heap before and during the live TLS connection.

**Depends on:** M02, M03.  
**Done when:** The Pico verifies the intended broker identity and delivers a message without exhausting memory. If the build cannot verify identity, select a compatible build/client or use the Pico SDK before proceeding.  
**Owner / evidence:** Pandu (client implementation); live validation recorded
2026-12-07. The [initial hardware exchange](../data/m04/positive-summary.json)
confirmed exact payload receipt; [device output](../data/m04/pico-positive.txt)
records NTP and heap measurements. The final
[TLS 1.3 hardware exchange](../data/m05/tls13/positive-summary.json) passed on
Pico W (`rp2`), MicroPython v1.29.0-dirty, `umqtt.simple` 1.7.0 and Mbed TLS
3.6.6, using a preset UTC RTC. Free heap was 176576 bytes before TLS and
142064 bytes while connected and after publishing. The verified PC subscriber
received the exact Pico payload. [Source/configuration record](../data/m05/tls13/source-record.json)
confirms deployed client/CA matches. Raw evidence is gitignored. This live
evidence supersedes the older simulation-only/pending status in `M04-pi.md`.

### M05 - Pass the TLS security gate

- [x] **Milestone complete** — live security gate passed on 2026-12-07.
- [x] Confirm rejection of an untrusted/wrong certificate and a hostname mismatch.
- [x] Capture the Pico-to-broker connection and confirm MQTT topics/payloads are not visible as plaintext.
- [x] Save positive/negative connection evidence and the chosen firmware/client configuration.

**Depends on:** M04.  
**Done when:** Real sensor readings and validated Pico-to-broker TLS are both demonstrated. **Gate 0 passed.**  
**Owner / evidence:** Owner unassigned; live acceptance evidence recorded
2026-12-07 under ignored `data/m05/tls13/`.
[Wrong-CA](../data/m05/tls13/wrong-ca-summary.json) and
[wrong-hostname](../data/m05/tls13/wrong-hostname-summary.json) cases both failed
on the Pico with `category=tls`, with no subscriber messages; the
[positive case](../data/m05/tls13/positive-summary.json) delivered successfully.
The [capture analysis](../data/m05/tls13/plaintext-search.json) passed for the
[24-frame TLS 1.3 capture](../data/m05/tls13/pico-tls.pcapng): eight application-data
records, zero decoded MQTT packets, no truncated frames/missing segments, and
zero topic/payload plaintext matches (with synthetic positive controls).
[Protocol-policy checks](../data/m05/tls13/protocol-policy.json) recorded TLS 1.3
and TLS 1.2 rejection; the [source/firmware record](../data/m05/tls13/source-record.json)
identifies the tested build and client configuration.
[Real BMP280 readings on that firmware](../data/m05/tls13/sensor-check.txt)
complete the sensor prerequisite. Gate 0 is passed by these recorded runs.

## Phase 1: IoT application

### M06 - Implement sensor processing and LED alarms

- [x] **Milestone complete**
- [x] Add configurable sampling, range checks, and optional filtering.
- [x] Implement threshold detection and the chosen hysteresis behavior.
- [x] Drive the LED from alarm state and log raw/processed readings.

**Depends on:** M02.  
**Done when:** Real readings exercise alarm activation and clearing, with matching LED state.  
**Owner / evidence:** Codex (implementation and automated checks), user (physical
LED observations). Completed 2026-12-07; see the
[M06 implementation and physical validation record](M06-pi.md). Private evidence:
`data/m06_validation_20261207/`. All 50 host tests completed (46 passed, four
opt-in skips); 240 real samples exercised alarm activation/clearing with user
confirmation of LED ON/OFF. Five deployed-source SHA-256 hashes matched.

### M07 - Implement baseline publication

- [x] **Milestone complete** — physical alarm/telemetry acceptance passed 2026-12-20.
- [x] Define the shared message schema, sequence/event IDs, topic, QoS, and serialization.
- [x] Send periodic telemetry and an additional immediate event-triggered alarm in B0.
- [x] Record sent IDs and document any intentionally longer baseline alarm payload.

**Depends on:** M05, M06.  
**Done when:** PC receiver logs distinguish periodic telemetry from an extra alarm publication using the shared schema.  
**Owner / evidence:** Codex with user-connected Pico W, 2026-12-20:
[branch review and accepted physical run](M07-pi.md), private
[summary](../data/m07_alarm_final_20261220/summary.json).
At `05a5908`, 76 host tests passed (four opt-in skips); seven deployed source
hashes matched. Real session `459109488641ded4` delivered all 13 attempts:
11 periodic telemetry messages and separate activation/clearing alarms, with
shared sequence IDs and distinct event IDs. Fixed temporary thresholds were
23.5/23.0 C; the user independently confirmed LED ON/OFF. Preliminary delivery
gaps and low sampled free heap are retained in the record and remain M08/M09
reliability follow-ups. No ten-minute stability or Gate 1 sign-off is claimed.

### M08 - Persist subscriber and device diagnostics

- [x] **Milestone complete** — physical Pico broker-outage acceptance passed 2026-12-20.
- [x] Validate subscriber messages, reject malformed input, and save receipt timestamps and IDs.
- [x] Save device heap, queue, reconnect, and LED diagnostics separately from attacker features.
- [x] Add reconnect handling and watchdog/error-state behavior; verify recovery after a controlled disconnect.

**Depends on:** M07.  
**Done when:** Logs can reconcile sent and received messages and explain a connection interruption.  
**Owner / evidence:** Codex, with user-connected Pico W, 2026-12-20:
[physical validation record](M08-pi.md), private
[summary](../data/m08_validation_20261220/summary.json) and
[reconciliation](../data/m08_validation_20261220/reconciliation.txt).
Session `ae701ea707f8bc52`: 30 attempted, 27 received, three device-reported
failures during a 20-second broker outage; successful reconnect and no unexplained
losses or duplicates. Live malformed-input rejection and final NTP boot/delivery
also passed. Follow-up [watchdog/Wi-Fi checks](M08-recovery.md) verified physical
watchdog reset and device-side association recovery with an 8000 ms watchdog;
protection remains opt-in in the persistent configuration.
M07 alarm-delivery sign-off subsequently passed in the separate
[accepted M07 run](M07-pi.md#accepted-physical-alarmtelemetry-run-2026-12-20).
M09's ten-minute stability check and Gate 1 remain pending.

### M09 - Complete a stable application run

- [x] **Milestone complete**
- [x] Run at least 10 minutes of real sensor telemetry over verified TLS.
- [x] Trigger and clear a real-demo alarm; verify LED output and subscriber receipt.
- [x] Review message delivery, heap, resets, and reconnects; resolve unexplained failures.

**Depends on:** M08.  
**Done when:** A saved run demonstrates stable telemetry, visible LED behavior, and receiver logs. **Gate 1 passed.**  
**Owner / evidence:** Codex, with Shane observing the real sensor/LED,
2026-12-24: [M09 procedure and validation record](M09-pi.md).
**Accepted:** session `5b2fc19f364e41ca`,
`data/experiments/20261224T124825_253556Z/`; the
[final audit](../data/experiments/20261224T124825_253556Z/summary.json) passes
with `ok: true`. Shane's session-specific physical LED confirmation is saved in
`led-observation.json`. **Gate 1 passed.**

**Historical rejected attempt:** audit of session `537996928c9705b1` under
`data/m09_validation_20261224/transport-verified/` **did not pass**; see the
[saved audit](../data/m09_validation_20261224/transport-verified/summary.json).
All 124 attempts were received (120 telemetry, four alarm transitions), and the
saved observer statement confirms LED ON then OFF. However, received periodic
telemetry spans only 594.987315 seconds, with 120 diagnostic records rather than
the required 121. The saved log ends at sample elapsed time 603.011 seconds,
without capture-complete or configuration-restoration evidence. Minimum sampled
free heap was 288 bytes; no runtime failure or reconnect was recorded in the
saved portion. Gate 1 remains pending. Next action: collect a complete bounded
run with at least 600 seconds of received telemetry, verify restoration, and
rerun the audit; retain this incomplete attempt separately.

**Latest GUI run reviewed:** `data/experiments/20261224T124825_253556Z/`,
session `5b2fc19f364e41ca`. This supersedes the earlier attempt for the current
assessment: 602 valid sensor samples span 601.001 s, all 130 attempts arrived
(120 telemetry, ten alarms / five activation-clearing cycles), and capture
completion plus configuration restoration are recorded. No losses, duplicates,
sensor errors, resets, or reconnects were detected in the saved run. Minimum
sampled free heap was 352 bytes and recovered. The requested 600 s capture
therefore demonstrates over ten minutes of sampling with periodic delivery;
its first-to-last telemetry receipt span is 594.99354 s because publication
starts after the first 5 s interval. The stricter current checker still rejects
that span and the count of 120 diagnostic records (it requires 121), and no
session-specific independent LED observation is saved. Gate 1 remains pending
that observation and resolution of the documented duration-audit mismatch;
these count/span failures do not indicate lost messages. This was the initial
review; the final sign-off below supersedes its pending status.

**Final sign-off:** Shane subsequently confirmed physical LED OFF/ON observation
and authorized use of this run for acceptance. The audit now measures the
required 600 s on the continuous sensor clock, accepts 120 periodic publications
at t=5,...,600 s, and requires matching healthy diagnostic counts. It retains
receipt-gap, ID reconciliation, error/reset/reconnect, TLS, alarm, observer, and
restoration checks. The expected receipt span is 595 s (minimum 592.5 s allows
2.5 s endpoint variation). The accepted run passes every check; low sampled heap
is retained as a headroom limitation, with no exhaustion observed. No additional
physical run was performed for this retrospective sign-off.

## Phase 2: Capture and baseline attack

Implementation sequence, proposed files, dataset protocol and acceptance checks:
[Phase 2 implementation plan](phase2_implementation_plan.md). M10/M11/M12 are
complete, including M12's accepted independent dataset. M13 is measured and
complete; M14's review passed Gate 2.

### M10 - Generate repeatable events and private ground truth

- [x] **Milestone complete**
- [x] Implement seeded experimental events through the same threshold, LED, and communication paths while continuing real sensor sampling.
- [x] Save session/event IDs, event origins, seeds, and trigger references privately; distinguish simulated events from real-demo events.
- [x] Align ground truth and capture clocks and measure timing uncertainty.

**Depends on:** M09.  
**Done when:** A schedule can be replayed and its event onsets aligned without treating Pico ticks as PC timestamps.  
**Owner / evidence:** Codex (implementation), 2026-12-24:
[M10 implementation and validation procedure](M10-pi.md), seeded generator,
shared-loop scheduled input, GUI replay controls and private USB clock audit.
Host runtime simulations cover full scheduled runs, actual publisher event IDs,
replays, tick rollover and failure cleanup. Physical scheduled run
`20261224T140441_870339Z` / session `516c989f898b7d55` and replay
`20261224T141929_867316Z` / session `37fd40b2a7e095fa` both pass the rerun audit.
See the [reviewed acceptance summary](../results/m10_summary.json) and
[physical validation record](M10-pi.md#accepted-physical-run-and-replay).
The exact same seed-31 schedule and deployed sources produced matching 30
transitions; all 161 attempts arrived in each run. Clock uncertainties are
38.8474 ms and 30.2552 ms, below 500 ms, with at most 5 ms difference between
corresponding device-relative onsets. Both runs restored configuration. Minimum
sampled free heap was 160 bytes in each run; no exhaustion was observed, but
memory headroom remains limited. M11 packet capture and Gate 2 remain pending.

### M11 - Extract only allowed packet metadata

- [x] **Milestone complete**
- [x] Capture only the Pico/broker flow and exclude PC-local subscriber and unrelated traffic.
- [x] Export timestamps, flow IDs, direction, lengths, and allowed TCP metadata with explicit headers/units.
- [x] Enforce a feature whitelist and separate `pcaps/`, `events_private/`, and `metadata_only/` data.

**Depends on:** M05, M09.  
**Done when:** The extractor provides no plaintext, MQTT fields, TLS secrets, subscriber data, or ground-truth fields as attacker features.  
**Owner / evidence:** Codex (implementation/tests), 2026-12-24:
[M11 capture/export procedure](M11-pi.md), GUI capture controls, graceful capture
worker and strict metadata CSV boundary. Mixed-flow TShark fixtures and an
isolated live TLS/MQTT capture verify PC-local exclusion and quality gating.
Physical live-demo run `20261224T161620_702534Z`, device session
`b6b534492fcc04cf`, passes the rerun capture/export audit: 557/557 selected
packets, one TLS 1.3 flow, zero drops/off-flow packets/truncation/missing segments,
and 557 rows with exactly the approved metadata columns. Capture and CSV hashes
match; normal readiness/closure and application restoration are recorded.
See the [physical acceptance record](M11-pi.md#accepted-physical-capture) and
[reviewed summary](../results/m11_summary.json). At M11 acceptance, M13/M14
and Gate 2 remained pending; see their current status below.

### M12 - Build labeled windows and independent splits

- [x] **Milestone complete**
- [x] Define the fixed window size, onset labeling rule/tolerance, and behavior for empty windows.
- [x] Generate timing/size features from metadata; attach labels separately for training/scoring.
- [x] Split whole sessions and event schedules, prevent overlap across splits, and report class prevalence.

**Depends on:** M10, M11.  
**Done when:** A split manifest demonstrates no shared sessions or held-out schedules across training and testing.  
**Owner / evidence:** Shane (physical collection), Codex (implementation/audit),
2026-12-25:
[M12 workflow and validation](M12-pi.md), [protocol](../experiments/phase2_protocol.json),
and [reviewed acceptance evidence](../results/m12_summary.json).
The physical dataset build passed with `accepted_for_training: true` in
`data/m12_dataset_v1/events_private/dataset-manifest.json`. Ten distinct device
sessions/schedules comprise two pilots, four training, two validation and two
test sessions. All nonpilot captures followed the 2026-12-25 16:01:23 UTC freeze
in `data/m12_frozen_plan_v1/`; pilot evidence still matches the frozen review.

Each session passed M10/M11 and M12 checks and contributes 120 windows with 20
allowed model features. Training has 480 windows (120 positive/360 negative),
validation 240 (60/180), and test 240 (60/180). The two pilots have 240 windows
(60/180) and are excluded from evaluation. All splits are session/schedule
disjoint and have 25% positive prevalence, with zero ambiguous windows.
Maximum clock uncertainty is 0.068324 s (rounded up), below 0.5 s; full observer
coverage and zero drops/missing segments/reconnects are verified. Raw and derived
hashes match, and independent window sums match 5,736 packets/758,576 IPv4 bytes.
These are real Pico/BMP280/TLS captures with scheduled simulated alarm input.

The independent acceptance report is saved privately as
`data/m12_dataset_v1/events_private/acceptance-verification.json`.
All 15 M12 tests pass; full host suite: 191 passed, 12 opt-in skips (203 run).
No model training or preprocessing was performed during M12. At that acceptance,
M13/M14 and Gate 2 remained pending; see their current status below.

### M13 - Measure the baseline attacker

- [x] **Milestone complete**
- [x] Implement a transparent count/size/burst detector and one simple learned classifier.
- [x] Evaluate on held-out B0 sessions against majority-class/random reference performance.
- [x] Save precision, recall, F1, false-positive rate, balanced accuracy, and confusion matrices.

**Depends on:** M12.  
**Done when:** Baseline performance is measured without tuning on held-out test labels.  
**Owner / evidence:** Codex, 2026-12-26:
[M13 baseline](M13-baseline.md), [aggregate evidence](../results/m13_summary.json)
and [implementation plan](M13-implementation-plan.md). Run `data/m13_v1` froze
all choices before first test-label access. The primary rule (largest IPv4
packet length >= 407 bytes) scored 240 held-out windows across two independent
sessions: TN=180, FP=0, FN=0, TP=60; precision/recall/F1/balanced accuracy=1,
FPR=0. Both references, all three logistic projections and 20 validation-only
permutation fits are saved. Reproduction and an independent 3,015-report audit
passed. All 28 M13 tests passed; host suite: 224 passed, 12 skipped (236 run).
The numerical comparison passes, and the later M14 review passed Gate 2.

A separate [physical alarm-delivery proof of concept](natural_alarm_delivery_poc.md)
has measured transfer from scheduled training to the archived physical run:
8/8 delivery windows detected with zero false positives, using only encrypted
traffic metadata. Its receipt-time target, diagrams and limits are documented
separately from the now-measured M13 onset-target protocol.

### M14 - Validate that the baseline leaks event information

- [x] **Milestone complete**
- [x] Plot packet sizes and traffic rate around independently logged events.
- [x] Check that any observed inference signal is consistent with allowed traffic metadata rather than label leakage or a split error.
- [x] If no measurable signal exists, document and revise the workload transparently, then repeat baseline collection/evaluation. _(Not needed: a signal exists.)_

**Depends on:** M13.  
**Done when:** Held-out inference results and timelines support a measurable baseline signal. **Gate 2 passed.**  
**Owner / evidence:** Claude (implementation), 2026-12-27; team review pending:
[M14 validation and Gate 2 decision](phase2_validation.md) and
[aggregate evidence](../results/phase2_baseline_summary.json). All ten sessions were
rebuilt from their PCAPs without differences. All 60 held-out alarm changes were
followed by a packet of at least 407 bytes within 0.112 s, with no unexplained large
packets. Guessing from the regular schedule alone scores F1 0.696, so later phases
must report that reference too. Based on archived recordings; no new hardware run.

## Phase 3: Privacy defenses

### M15 - Implement D1 payload padding

- [x] **Milestone complete** — software, physical heap/delivery and B0/D1 capture acceptance verified.
- [x] Select a target that fits the longest valid serialized message and define overflow handling.
- [x] Pad the final encoded MQTT payload to the exact target while retaining B0 publication timing.
- [x] Check normal/alarm payload sizes, subscriber parsing, overflow and B0 timing on the host.
- [x] Include defense deployment, mode/target selection, TLS delivery tests and a recorded-run audit.
- [x] Measure Pico heap and delivery in B0/D1 with the same scheduled workload.
- [x] Accept B0/D1 wire-length distributions with the tested M11 recovered-gap review.

**Depends on:** M14.  
**Done when:** Valid payloads meet the target and remain deliverable; evidence distinguishes application size from observed wire size.  
**Owner / evidence:** Codex, 2026-12-27:
[M15 padding](M15-pi.md) and [aggregate evidence](../results/m15_summary.json).
Shared encoder in `pico/defense.py`; `TelemetryPublisher` keeps B0 timing and
pads only when `DEFENSE_MODE=D1`. Target is **320 B** (fits measured B0 alarms
241–247 B plus pad overhead). Overflow fails closed. Subscriber accepts optional
string `pad`. UTF-8 bytes and empty-object/boundary cases are covered. Host tests
verify sensor-loop scheduling and TLS 1.3 broker delivery at QoS 0/1. Runner/GUI
deploy `defense.py`, stage explicit mode/target settings and restore configuration.
`pc/check_m15.py --b0-run ... --d1-run ...` audits delivery, sampled heap and
hash-verified M11 packet histograms. Physical B0 `20261227T162419_248272Z` and
D1 `20261227T165942_252887Z` each delivered **154/154** messages. Sampled heap
ranges were **64–101,456 B** and **400–101,632 B**, respectively. Every D1
payload was **320 B**. B0 and both existing D1 captures now pass M10/M11 after
a tested correction distinguishes recovered TCP gaps from incomplete streams.
Wireshark reports contiguity 1 in both directions, no ACKed-unseen or spurious
retransmission indications, and **zero unexplained gaps**. Raw flags and
retransmissions remain recorded; original PCAP hashes and historical reports
are preserved. The 277-test suite passed (13 skipped), including actual TShark
regressions for recovered and genuinely incomplete traces. Configuration
restoration and LED output 0 were checked. See the M15 guide and aggregate
`recorded_run_evidence.ok: true` for the acceptance record.

### M16 - Implement D2 constant-rate publication

- [x] **Milestone complete** — accepted under the tested No SMPS bench configuration.
- [x] Publish at fixed slots with exactly one application publish per slot during a healthy connection and no extra alarm publishes.
- [x] Implement and document bounded queue, coalescing, or aggregation behavior for accumulated events.
- [x] Handle clock drift, timeout, reconnect, and overload; log delayed, lost, or merged events.

**Depends on:** M14.  
**Done when:** Logs and capture confirm slot behavior and explain event delivery under bursts and recovery.  
**Final acceptance, 2026-12-28:** Codex ran a controlled physical comparison with
the broker PC's Intel AX203 temporarily set to **No SMPS**. Healthy run
`20261228T084341_786568Z` delivered 131/131 messages and all 30 alarms;
stress run `20261228T083534_165215Z` delivered 47/47 successful publishes and
all 20 surviving alarms, accounting for six overflow drops. Maximum healthy
slot-grid offset is 20.093 ms; maximum stress receipt offset is 74.699 ms.
Both captures have zero off-slot data packets, unchanged 0.5 s limits and
matching hashes for all nine deployed application files. The
[combined acceptance](../results/m16_acceptance.json) passes; the
[configuration/evidence summary](../results/m16_timing_resolution.json) records
the tested setting and verified restoration to Auto SMPS. Scheduled alarm
inputs are simulated; board, sensor reads and TLS network are real. This
supports the tested configuration without proving the earlier delays' cause.
The historical failures below remain separate and do not override this sign-off.

**Owner / evidence:** Claude (implementation), Shane (physical GUI run), Codex
(recorded-evidence audit/figures), 2026-12-27:
[M16 constant-rate sending](M16-pi.md), [aggregate report](../results/m16_summary.json).
Physical run `20261227T204927_167274Z` passes fresh M11 and M16 audits: 131
messages in 131 slots, all 30 alarms received, maximum slot-grid arrival offset
128.973 ms, maximum alarm delay 5.046 s, and zero off-slot data packets. Figures
show cadence, delivery, captured TCP bytes and sampled heap (minimum 416 B).
The physical board/network used scheduled simulated alarm inputs. Maximum queue
depth was one; physical bursts, queue overflow and recovery remain pending, so
the milestone stays open. Host tests and the earlier TLS loopback outage run
remain simulation evidence rather than physical recovery acceptance.
The GUI now offers a fixed `m16-stress` workload for automated burst, loop-stall,
broker-outage and overflow collection. Follow the M16 guide and require
`pc/check_m16_acceptance.py` to pass on the healthy and new physical stress
recordings before checking the remaining boxes.
The first physical stress run (`20261227T215802_861563Z`) failed: blocking 5 s
reconnects prevented six planned transitions and the queue did not overflow.
The corrected `m16-stress-v2` profile uses 420 s analysis and 12 s offline steps.
Its physical run `20261227T223400_253170Z` generates all 26 transitions, drops
six oldest events on overflow and delivers all 20 survivors after recovery.
Acceptance still fails: telemetry seq 3 is received 1.252 s after its slot start,
and the capture confirms two late data packets. The 0.5 s timing limits remain
unchanged. See the M16 diagnostic figure and rerun procedure; full sign-off stays open.
The repeat `20261227T225510_366969Z` also passes the functional stress checks but
has a 1.389 s late telemetry receipt at slot 76. The candidate firmware moves
collection into pre-slot idle time and adds call-duration/heap probes. The next
physical run `20261227T233034_220353Z` confirms fast calls (12-13 ms for the late
messages) and about 90 KB pre-call free heap, but receives sequences 43 and 45
1.348/1.595 s late. The delay is after the application call returns; the cause
within the remaining transport path is unresolved. The M16 guide describes a
controlled Ethernet comparison for the broker PC. Full sign-off remains open.

### M17 - Implement D3 combined mode

- [x] **Milestone complete** — physical combined-mode acceptance passed 2026-12-28.
- [x] Apply padding to the constant-rate publisher through the shared defense interface.
- [x] Keep topic, QoS, logical schema, TLS configuration, and sensor processing consistent across B0-D3.
- [x] Confirm fixed payload size, slot timing, and legitimate alert receipt together.

**Depends on:** M15, M16.  
**Done when:** D3 satisfies both defense contracts without introducing additional event-triggered publishes.  
**Owner / evidence:** Codex (implementation/review), Shane (physical run),
2026-12-28: [M17 validation](M17-pi.md) and
[aggregate evidence](../results/m17_summary.json). Run
`20261228T104533_178371Z`, session `f3726d5c81145065`, delivered **124/124**
messages in 124 slots, including all 30 alarms; every payload was **320 bytes**.
Maximum slot-grid receipt offset was **12.140 ms** (rounded up), with zero
off-slot data packets and unchanged 0.5 s limits. Fresh M10/M17 and independent
PCAP-to-M11 extraction pass; capture/metadata hashes and all nine deployed
source hashes match. Verified TLS 1.3, topic/QoS, sampled heap and configuration
restoration pass. Board, sensor reads and transport are physical; alarm inputs
are scheduled simulations. Windows SMPS setting was not recorded, so no setting
attribution is made. M18 subsequently passed its separate integration gate below.

### M18 - Pass defense integration checks

- [x] **Milestone complete** — physical four-mode integration passed 2026-12-28.
- [x] Exercise normal readings, alarms, bursts, and reconnects in B0, D1, D2, and D3.
- [x] Confirm LED state and reconcile expected event/message delivery under each mode's documented policy.
- [x] Review captures, memory, queue bounds, and failures before full data collection.

**Depends on:** M17.  
**Done when:** Core modes preserve application correctness and their documented delivery semantics. **Gate 3 passed.**  
**Owner / evidence:** Codex, 2026-12-28: [M18 integration and acceptance](M18-integration.md)
and [four-mode Gate 3 evidence](../results/m18_summary.json). Accepted B0
`20261228T114425_677776Z`, D1 `20261228T115928_066854Z`, D2
`20261228T120731_576163Z`, D3 `20261228T121535_588395Z`. All four fresh
audits pass with identical deployed source/schedule hashes and shared topic/QoS.
Each exercises 22 simulated alarm transitions through the physical board/sensor
and TLS path. B0/D1 each deliver 13 alarms and explicitly fail nine during the
outage; D2/D3 each deliver 20 alarms and account for two oldest-event drops.
LED commands and delivered historical alarm states match; D2/D3 have zero
off-slot packets, with unchanged 0.5 s limits. TLS 1.3 captures, restoration and
sampled heap pass. B0/D1 minima of 544/192 bytes remain headroom limitations;
no exhaustion was observed. No independent visual LED observation is inferred.
**Gate 3 passed.**

## Phase 4: Controlled evaluation

### M19 - Pilot and freeze the experiment protocol

- [x] **Milestone complete** — pilot review and protocol freeze passed 2026-12-28.
- [x] Run initial pilots (proposed starting point: two sessions per mode) and inspect event prevalence, capture quality, and runtime stability.
- [x] Fix run duration, sampling/publish intervals, padding target, event density, window rules, controls, and timing method.
- [x] Set the independent-session target and randomized/balanced mode order; reserve held-out sessions/schedules before final evaluation.

**Depends on:** M18.  
**Done when:** A written protocol and manifest template define a feasible comparison, required logs, exclusion rules, and any planned sensitivity runs.  
**Owner / evidence:** Codex: [M19 plan and collector instructions](M19-plan.md),
with the [automated pilot runbook](M19-pilots.md),
`pc/run_m19_pilots.py` for paired schedules and randomized eight-run collection.
Pilot batch `20261228T133310_777377Z` passes fresh collection and all-mode
window/label review: eight sessions, 960 windows, 240 positive/720 negative,
zero ambiguous exclusions. See [final review](../results/m19_summary.json),
[frozen protocol](../experiments/phase4_protocol.json) and
[manifest template](../experiments/phase4_manifest.example.json).
Private `data/m19_freeze_v1/` reserves eight fresh schedule blocks and 32 final
recordings: four train/two validation/two test sessions per mode, with balanced
seeded order and split-disjoint schedule patterns. Tested settings are unchanged.
Low sampled heap (B0 128 B; D1 288 B) remains an explicit limitation, with no
exhaustion/runtime failure observed. Final network settings must be recorded;
the pilots did not save driver settings. M20 collection has not started.

### M20 - Collect and audit the final dataset

- [x] **Milestone complete** — 32 final recordings accepted and audited, 2026-12-29.
- [x] Collect repeated B0-D3 sessions in the planned order, using comparable schedules across modes and distinct schedules across splits.
- [x] Save captures, private events, subscriber/device logs, manifests, versions, configuration checksums, and faults.
- [x] Check completeness, time alignment, reconnects, and exclusions; document reruns and deviations.

**Depends on:** M19.  
**Done when:** Every included session has traceable artifacts and sufficient independent data for the declared splits.  
**Owner / evidence:** Shane (physical collection), Claude (tooling fixes and
audit), 2026-12-29: [M20 plan](M20-plan.md),
[collection and audit instructions](M20-collection.md) and
[audit summary](../results/m20_summary.json). Private
`data/m20_collection/state.json` records 32 accepted assignments in the reserved
order; private `data/phase4_dataset_v1/dataset-manifest.json` (SHA-256
`dc294b8cb4b0e0a1888b7db950dc89de13b0ae230b56b5aeee9a4169a57cdce0`) holds 32
sessions: four train, two validation and two test sessions per mode, with 3,840
windows (960 positive, 2,880 negative). `pc/build_phase4_dataset.py` built 32
records and independent `pc/check_m20.py` passed with `ok: true`,
`milestone_complete: true`, zero errors and exit code 0. Only `block_06_D1` has
excluded attempts, both retained with sealed evidence and retry reasons:
attempts 1 and 2 failed device-version and network-interface observation checks
before recording acceptance; attempt 3 was accepted. No-SMPS adapter context was
observed before and after every run. Labels and split metadata remain private;
LED evidence is logged commands; sampled heap does not measure transient
allocation peaks. No model training or final scoring was performed.

### M21 - Evaluate a knowledgeable attacker per defense

- [x] **Milestone complete** — staged evaluation and independent audit passed, 2026-12-29.
- [x] Train and evaluate separate attackers for B0, D1, D2, and D3 using the fixed session-separated protocol.
- [x] Compare count/timing (including packet/burst counts), size and combined features using matched metrics and reference baselines.
- [x] Save held-out reports, confusion matrices, class prevalence, and session-level uncertainty where feasible.

**Depends on:** M20.  
**Done when:** Each defense is assessed against an attacker trained for that mode, with test labels used only for final scoring.  
**Owner / evidence:** Codex, 2026-12-29: [implementation plan](M21-plan.md),
[evaluation workflow and results](M21-evaluation.md),
[prospective analysis protocol](../experiments/m21_protocol.json) and
[independent audit](../results/m21_summary.json). Private `data/m21_analysis_v1/`
retains all four modes' frozen choices, committed predictions and reports.
Each mode uses four train/two validation/two test sessions; test labels were
accessed only after all predictions were committed. The audit regenerated
predictions and reproduced validation and held-out metrics with no errors.
All 407 host tests passed (13 skipped), including 11 M21 tests. Primary held-out
F1: B0 1.0000, D1 1.0000, D2 0.3295, D3 0.4000. D3's primary is always positive;
D2 and D3 primary balanced accuracy is 0.5000. Only two test sessions per mode;
no window bootstrap or population confidence interval is claimed. M22/M23 are tracked below.

### M22 - Measure bandwidth, latency, memory, and reliability

- [x] **Milestone complete** — cost analysis and independent rebuild passed, 2026-12-29.
- [x] Calculate Pico-to-broker wire bytes at one declared network layer and overhead relative to matched B0 conditions.
- [x] Calculate common-clock/calibrated event latency, median/p95, and timing uncertainty.
- [x] Summarize minimum free heap, useful readings, genuine sent/delivered messages, event losses/merges, resets, and reconnects.

**Depends on:** M20.  
**Done when:** Every reported cost traces to actual run artifacts and explicit counting rules; no energy claim is made without instrumentation.  
**Owner / evidence:** Codex: [M22 implementation plan](M22-plan.md).
[Accounting rules](../experiments/m22_protocol.json),
[commands, observations and limitations](M22-costs.md) and
[independent audit](../results/m22_summary.json) cover all 32 accepted M20 sessions
and eight matched blocks per mode. Private `data/m22_analysis_v2/` retains
per-session costs, calibrated event latencies, paired overhead and sealed
provenance; the partial failed v1 analysis is retained separately.
Mean paired IPv4 overhead versus B0: D1 +30.99%, D2 −18.83%, D3 +5.07%.
Median/p95 actual-onset latency (ms): B0 89.74/103.09, D1 85.95/101.23,
D2 3048.99/5034.62, D3 3051.41/5034.24, with clock bounds retained.
Each mode accounts for all 240 events; all logged sent messages were delivered.
Sampled heap minima (bytes): B0 64, D1 96, D2 21328, D3 21456. Distinct delivered
sample IDs and explicit merge/crash/reset-cause instrumentation are not invented;
missing counters remain null. No energy claim is made. All 423 host tests ran
successfully (13 skipped), including 16 M22 tests. Consolidated comparisons
and Gate 4 are tracked in M23 below.

### M23 - Produce reproducible comparison results

- [x] **Milestone complete** — independent comparison rebuild passed, 2026-12-30; **Gate 4 passed**.
- [x] Generate summary tables and plots for inference performance, bytes/overhead, latency distributions, heap, and reliability.
- [x] Quantify privacy gain and tradeoffs; interpret negative overhead or ineffective defenses as observed.
- [x] Re-run analysis from saved manifests and record the analysis revision; flag missing measurements rather than inventing values.

**Depends on:** M21, M22.  
**Done when:** Reproducible artifacts support the comparisons and any stated limitations. **Gate 4 passed.**  
**Owner / evidence:** Codex: [implementation plan](M23-plan.md),
[rules](../experiments/m23_protocol.json), [results and reproduction](M23-results.md),
[public tables/figures](../results/m23/comparison.json) and
[independent audit](../results/m23_summary.json). Private `data/m23_analysis_v4/`
retains keyed joins, sealed manifests and fresh M21/M22 audits for all 32 sessions.
The checker rebuilt comparisons and all 15 public artifacts, including six
PNG/SVG figure families, with identical hashes. Held-out tradeoffs use matching
test blocks; the eight-session cost view remains separate. Primary F1 reductions
versus B0 (percentage points): D1 0.00, D2 67.05, D3 60.00; balanced-accuracy
reductions: 0.00, 50.00, 50.00. Negative overhead, D3's always-positive primary,
clock uncertainty, unavailable counters and healthy-run limits remain explicit.
The host suite ran 429 tests with 13 skips and no failures, including six M23
tests. No new hardware
recordings or model selection were performed.

## Phase 5: Report and demonstration

### M24 - Document architecture and threat boundaries

- [x] **Milestone complete** — documentation/source review completed, 2026-12-30.
- [x] Create the hardware/network/data-flow diagram and component descriptions.
- [x] Explain the metadata-only attacker, forbidden inputs, private labels, and PC-capture proxy limitations.
- [x] Document real versus simulated workloads, TLS validation, and each defense's delivery policy.

**Depends on:** M18.  
**Done when:** Documentation matches the implemented system and makes the observer/evaluator boundary explicit.  
**Owner / evidence:** Codex: [architecture and threat boundaries](M24-architecture.md).
Two Mermaid diagrams, hardware/component references, the prediction-input
permission table, training/test-access boundary, TLS identity/time assumptions
and B0-D3 queue/padding/failure policies were checked against implementation.
All 28 local references resolve. Existing M18/M21-M23 and real-sensor demo
evidence are linked with their limitations; no new hardware test is claimed.
M25-M27 and Gate 5 remain open.

### M25 - Write the results and limitations

- [x] **Milestone complete** — results/report source and evidence checks completed, 2026-12-30.
- [x] Add actual settings, held-out metrics, overhead tables, and figures to the report.
- [x] Discuss residual leakage, failed defenses, latency/reliability tradeoffs, memory limits, and measurement uncertainty.
- [x] Attribute team responsibilities and distinguish measured findings from hypotheses or broader privacy claims.

**Depends on:** M23, M24.  
**Done when:** Every result is supported by evidence, with no claim of universal privacy or unmeasured battery savings.  
**Owner / evidence:** Codex: [report/evidence index](M25-results-report.md),
[updated LaTeX report](../report/final_report.tex) and
[results addendum](../report/results_addendum.tex). Final primary/feature-group
tables and six cost rows match saved M23 JSON; all 16 figure references resolve,
20 cross-references resolve, and no TBD markers remain. All five human authors'
recorded contributions cite Git history; AI assistance is disclosed separately.
Controlled evaluation and the real-sensor demo retain distinct scopes and
verification limitations. [Static checker](../pc/check_m25_report.py) passed;
no TeX compiler was available, so PDF compilation/page-layout review remains
unverified. M26, M27 and Gate 5 remain open.

### M26 - Prepare the live/recorded demonstration

- [x] **Milestone complete** — recorded-evidence demonstration prepared, 2026-12-30.
- [x] Demonstrate the real sensor, threshold processing, LED alarm, and TLS subscriber receipt.
- [x] Show baseline inference and compare the required padding/rate defenses using recorded measurements.
- [x] Save a demonstration script/video and recovery steps for connection or device failures.

**Depends on:** M23, M24.  
**Done when:** The demonstration covers the course requirements and the privacy/performance comparison.  
**Owner / evidence:** Codex: [preparation and acceptance record](M26-preparation.md),
[eight-slide local presentation](../results/m26/index.html),
[timed script](M26-demo-script.md), [recovery steps](M26-recovery.md) and
[preparation summary](../results/m26/summary.json). The accepted historical M09
physical recording passes a fresh audit: 602 valid samples over 601.001 seconds,
130/130 delivered messages and session-specific independent LED ON/OFF evidence.
Accepted M23 figures provide the B0-D3 privacy/cost comparison. The supplementary
recent demo retains its D1-D3 strict replay failures; they are not accepted or
hidden by this recorded-evidence route. The script alternative is supplied;
no new live presentation, video or physical observation is claimed. The host
suite ran 450 tests with 13 skips and no failures, including four M26 tests.
M27 peer reproduction/final review and Gate 5 remain open.

### M27 - Verify reproduction and final deliverables

- [ ] **Milestone complete**
- [x] Finish README setup, provisioning, run, capture, analysis, and figure-generation instructions with pinned dependencies/examples.
- [ ] Have another team member reproduce one run and its analysis using a manifest and locally provisioned secrets.
- [ ] Review source-plan section 14 against delivered evidence and resolve remaining required gaps.

**Depends on:** M25, M26.  
**Done when:** A peer can reproduce the workflow without committed secrets and all required deliverables are accounted for. **Gate 5 passed.**  
**Owner / evidence:** Codex (technical review), 2026-12-30:
[unified runbook/peer handoff](M27-reproduction.md),
[section 14 crosswalk and remaining gaps](M27-deliverables.md),
[fail-closed audit](../pc/check_m27.py) and [current status](../results/m27_summary.json).
Pinned environment, dependency consistency, report source, fresh M23 rebuild,
M26 bundle hashes and tracked-private-artifact path checks pass. The user
confirmed that hardware was with one member only and no independent peer
reproduction was performed; assistant checks do not meet that requirement.
The report compiles; an earlier 21-page build was visually reviewed, but the
latest render/public-copy action was declined and is not claimed complete.
M27 and Gate 5 remain pending; core completion remains 26/27.

## Optional extensions

These do not block core completion. The core tracker includes D3 because it is part of the source plan's main four-mode experiment; the source's minimum requirement remains at least two defenses.

- [ ] **O01 - D4 dummy traffic:** After M18, implement dummies with matching topic/QoS/schema, an encrypted dummy marker, and subscriber filtering. Verify no exposed dummy label; include D4 in the protocol, separate attacker training, and overhead evaluation if selected.
- [ ] **O02 - Sensitivity runs:** After M19, select a manageable subset of alternate publication intervals, event densities, and 2/10-second windows. Preserve independent evaluation and report these settings separately.
- [ ] **O03 - QoS 1 comparison:** After the primary experiment, evaluate acknowledgement-related changes with all other controls held consistent.
- [ ] **O04 - Energy measurement:** Only if a power monitor is available, define and run an instrumented energy experiment before making energy/battery claims.

## Blockers and decisions

Add entries as work progresses; do not mark blocked milestones complete.

| Milestone | Blocker or decision | Owner | Next action / evidence |
|---|---|---|---|
| M27 | Independent peer reproduction has not occurred (user-confirmed); latest PDF render/public-copy request was declined. | Team / final reviewer | Use M27 handoff with another actual member, preserve run/analysis evidence, and resolve the final PDF review gap. Do not mark Gate 5 passed from assistant checks. |
| M02 | Resolved 2026-11-29: corrected driver/logger deployed on COM8; round-trip hashes, ten live samples, three instrumented conversions and MicroPython reference compensation passed. Historical log attribution remains unverified and is not used for sign-off. | Shane Kavinda / Codex validation | Evidence: data/m02_validation_ecf5787c/ and hardware record; share private bundle separately and commit reviewed source/doc changes |
| M02 | Resolved 2026-11-29: actual build output captured; official 1750016-byte v1.26.1 UF2 validated; its 875008 program bytes match the Pico's read-only flash hash. Invalid former artifact record withdrawn. | Shane Kavinda / Codex validation | Full checksums and source URL in toolchain.md; no reflash performed |
| M02 | Non-blocking hardware documentation follow-up: SDO/SADR terminal is unconnected in the photo; address 0x76 is observed and functional, but breakout bias circuitry is not electrically verified. | Shane Kavinda | Confirm module schematic/pull resistor or establish a defined level with power disconnected; do not infer resistor topology from successful serial tests |

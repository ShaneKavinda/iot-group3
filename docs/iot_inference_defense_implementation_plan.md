# Evaluating Lightweight Traffic Obfuscation Against Event Inference Attacks in Encrypted MQTT Communication

**Project type:** IoT course project + controlled privacy/performance experiment  
**Target hardware:** 1 × Raspberry Pi **Pico W** (RP2040); temperature/pressure sensor (e.g. BMP280/BME280, confirm actual board)  
**Host:** One PC running an MQTT broker, subscriber, packet capture, attacker analysis, and plots  
**Protocol:** Wi-Fi → TCP → MQTT over **TLS**  
**Document status:** Implementation proposal and execution checklist; **no experimental results are claimed**.  
**Research question:** *How effectively do lightweight MQTT traffic-obfuscation strategies reduce an observer's ability to infer sensor/alarm events from encrypted traffic metadata, and what are their bandwidth, latency, and device-memory costs?*

> **Critical security distinction:** TLS encrypts MQTT application data, but observers on the network path can still learn *some* metadata: packet directions, wire lengths, timing, flow boundaries, and approximate traffic volume. This project tests a **specific, limited event-inference attacker**, not all possible privacy attacks. A successful demonstration of reduced attack accuracy is not proof of comprehensive privacy.

---

## 1. Scope and course requirements

| Course requirement | How the system satisfies it | Evidence to collect |
|---|---|---|
| Sensor data collection (mandatory) | Pico W reads **temperature and pressure** over I²C from the provided sensor | Raw readings, sensor ID, timestamped log |
| On-device processing (mandatory) | Range checking, optional moving-average filter, and threshold/event detection | Code and sample raw/processed output |
| Output control (mandatory) | Pico W on-board LED indicates detected alarm/event | Demonstration video or annotated log |
| Wireless connectivity (additional 1) | Pico W connects to Wi-Fi and publishes MQTT messages | Connection log and broker/subscriber trace |
| Security (additional 2) | Device-to-broker MQTT **over TLS with verified server identity**, plus privacy defenses | TLS capture, certificate verification test, defense configuration |
| Cloud/mobile/edge ML | **Not required** for the selected two options | Optional extension only |

**In scope:** one physical sensor node; verified MQTT/TLS; repeatable alarm-event workload; metadata-only passive traffic classifier; payload padding, constant-rate publication, and optionally dummy messages; privacy/performance measurements and reproducible analysis.

**Out of scope:** decryption of MQTT messages; breaking TLS; packet injection or active interception; proving universal security; battery-life claims without a current meter; implementing ML directly on the Pico W; multi-device deployment.

**Minimum viable completion (MVP):** demonstrate (1) real sensor → MQTT/TLS → PC; (2) LED event; (3) passive baseline event classifier; (4) at least two defenses; (5) privacy-versus-overhead plots. Dummy traffic is an extension after padding and constant-rate communication work.

---

## 2. System architecture and trust boundaries

```text
 [BMP280/BME280] --I²C--> [Raspberry Pi Pico W]
                            |   sampling + filter + threshold
                            |   LED = threshold status
                            |   traffic defense scheduler
                            |   MQTT publisher + TLS verification
                            v
                       2.4 GHz Wi-Fi
                            |
                 encrypted TCP/8883 flow
                .........................
                . Passive observer      .
                . PC capture (Wireshark .
                . / tcpdump); ONLY      .
                . timestamps, lengths,  .
                . directions, flow IDs  .
                .........................
                            |
                            v
              [Mosquitto MQTT Broker on PC]
                            |
                            v
                 [Python MQTT Subscriber]
                 live measurements + alerts
                            |
               [CSV logs / charts / analysis]

 [Ground-truth event logger] ------> [Evaluator ONLY]
     (serial/USB or private file)          |
                                     labels + metrics
                            [attacker never sees labels]
```

**Important distinction:** The PC also hosts the broker, so the **experimental capture can be collected at the PC network interface** even though the conceptual attacker is an outside observer. To preserve the threat model, enforce a strict software boundary: extract *only* network-layer/TCP/TLS record metadata for the attacker's features. Do **not** feed broker logs, decrypted MQTT, topic names, application message content, labels, or TLS secrets to the classifier.

- **Sensor layer:** actual pressure/temperature observations; on-device filtering and event detection; LED output.
- **Networking layer:** Pico W → Wi-Fi AP/router → PC broker. MQTT publisher is the monitored flow. Subscriber on the PC consumes the data; if possible use TLS for subscriber too, but **exclude PC-local subscriber traffic** from attacker capture.
- **Data management layer:** sensor log, event ground truth, packet metadata, experiment manifests, classification reports, timing and bandwidth measurements.
- **Attacker boundary:** passive on-path observer sees TCP/IP metadata; cannot inspect decrypted TLS data. A Wi-Fi radio eavesdropper could have additional link-layer clues; **not** modeled in the main experiment.

### Hypothesis candidates (to test, not assume)

- **H1:** Baseline event-triggered transmission patterns are more predictable than randomized labels under the metadata-only attacker.
- **H2:** Payload padding alone hides payload-length differences, but **not** extra event-triggered transmissions.
- **H3:** Constant-rate publication reduces timing leakage, but can leave size leakage unless messages are padded.
- **H4:** Combined constant-rate publishing and padding reduces test-set inference performance more than either alone, at a bandwidth/notification-delay cost.

---

## 3. Hardware, software, and prerequisites

### Hardware

- Raspberry Pi **Pico W** with USB data cable (not the non-wireless original Pico).
- Course sensor capable of temperature **and** pressure, e.g. BMP280 or BME280. **Confirm exact sensor model, I²C address, logic voltage, and driver** before wiring. A BMP280 measures pressure/temperature; a BME280 additionally supports humidity.
- PC + 2.4 GHz Wi-Fi network accessible to Pico W. Ideally use a dedicated SSID/AP and stable broker IP.
- Pico W built-in LED for alarm indicator; optional external LED/OLED only if desired.
- Optional USB serial logging and optional power monitor if energy is later evaluated.

**Hardware constraint:** Pico W/RP2040 has **264 KB SRAM**, so TLS buffering and heap fragmentation may dominate memory usage. Measure free heap during a *real* TLS connection before committing to any particular MicroPython MQTT client.

### Suggested software

| Role | Initial choice | Notes |
|---|---|---|
| Pico firmware | **MicroPython** on Pico W | Confirm `ssl` implementation and client certificate verification on the installed release |
| Sensor driver | Driver matching physical BMP280/BME280 module | Test I²C scan, calibration read, actual measured output |
| MQTT client | MicroPython MQTT library with TLS-supporting socket handling | Library choice is **conditional on verified TLS and broker interoperability**; `umqtt.simple` variants differ |
| Broker | Eclipse **Mosquitto** | Restrict listener to lab environment; port 8883 for TLS |
| Subscriber | Python `paho-mqtt` | Save validated messages and receive timestamps |
| Packet capture | Wireshark/TShark or tcpdump | Capture network interface receiving Pico W traffic |
| Analysis | Python 3, `pandas`, `numpy`, `scikit-learn`, `matplotlib`, optionally `scapy` | A simple detector before Random Forest |
| Version control | Git | Pin firmware version, requirements, code revision and broker configuration |

**TLS feasibility gate:** Some firmware/port combinations do **not** validate the server certificate unless explicitly configured. The reference MicroPython SSL documentation says `CERT_REQUIRED` must be used for validation, with correct date/time and `server_hostname`. Inspect what the *installed* Pico W firmware supports. Test rejection of a wrong/self-signed/untrusted certificate. **Do not label the experiment “secure TLS” if the Pico cannot verify its peer.** Use a compatible MicroPython build, or switch the Pico application to C/C++ Pico SDK with an appropriate TLS library. A PC-side tunnel is *not* equivalent to TLS from the Pico W to the broker.

### Networking setup

**Protocol policy (updated 2026-12-07):** require TLS 1.3 for the Pico and PC
clients. Set Mosquitto `tls_version tlsv1.3` (minimum version per the
[Mosquitto reference](https://mosquitto.org/man/mosquitto-conf-5.html)). A TLS 1.2
capture does not satisfy M05. If the installed Pico firmware cannot negotiate
TLS 1.3, the firmware/client compatibility gate remains open until replaced and
retested; retain CA, hostname and date validation throughout.

1. Assign / record the PC LAN IP. Ensure the broker is reachable from Pico W, not only bound to loopback.
2. Start Mosquitto on a TLS-enabled listener (usually 8883). Create a lab CA and broker server certificate with a **Subject Alternative Name** matching the **actual hostname/IP** used by the Pico.
3. Set up broker access control (`allow_anonymous false`, credentials or another suitable mechanism). Treat passwords and private keys as secrets; never commit them to Git.
4. Provision the CA certificate on Pico. Set trustworthy device time before TLS certificate validation, if the firmware requires it.
5. Connect Pico W and subscriber. Capture packets, then verify the MQTT topic/payload is **not visible in the encrypted capture**.
6. Run a negative certificate test and document the failure mode. If an attacker can spoof a server because identity verification was disabled, fix this before measuring privacy defenses.
7. On Windows, native Mosquitto + Npcap/Wireshark is the simplest visibility path. WSL2 NAT and some VM network modes complicate Pico-to-broker reachability; avoid them unless you explicitly configure port exposure/bridging.

Minimal Mosquitto **configuration outline**, with paths adjusted for the host OS:

```conf
listener 8883 0.0.0.0
allow_anonymous false
password_file /secure/path/passwd
cafile /secure/path/ca.crt
certfile /secure/path/broker.crt
keyfile /secure/path/broker.key
# Keep the TLS protocol/ciphers consistent across all experimental runs.
```

> **Never leave a sample lab configuration internet-accessible.** Restrict inbound port 8883 to the local lab subnet with a firewall. Do not put credential literals, private keys, or device-specific secrets in a public repo.

---

## 4. Repository layout and component responsibilities

```text
iot-inference-defense/
├── README.md
├── docs/
│   ├── proposal.tex
│   ├── architecture.svg
│   ├── threat-model.md
│   └── experiment-protocol.md
├── pico/
│   ├── main.py                 # sampling + orchestration
│   ├── sensors.py              # I2C sensor adapter
│   ├── events.py               # threshold and test event generator
│   ├── tls_mqtt.py             # verified client connection
│   ├── defense.py              # baseline / padding / rate / combined
│   └── config.example.py
├── pc/
│   ├── subscriber.py
│   ├── event_controller.py     # optional USB event trigger + logger
│   ├── extract_metadata.py    # PCAP -> timestamp,length,direction only
│   ├── make_windows.py
│   ├── train_attacker.py
│   ├── evaluate.py
│   └── plot_results.py
├── broker/
│   └── mosquitto.example.conf
├── experiments/
│   └── manifest.example.json
├── requirements.txt
├── data/                       # gitignored; raw results + pcap
└── results/                    # summarized tables and figures
```

**Suggested four-person work split:**

1. **Firmware & sensor:** I²C, filtering, LED, deterministic event generator, free-heap tracking.
2. **Networking & TLS:** broker, certificates, Pico MQTT connection, subscriber and packet capture.
3. **Attack model & dataset:** packet metadata extractor, ground-truth alignment, leakage classifier and leakage checks.
4. **Defense & evaluation:** scheduling/padding, benchmark automation, plots, write-up; all members review integration/experiment validity.

---

## 5. Device application and workload design

### 5.1 Sensor functionality

- At startup: detect I²C sensor, verify ID/driver, report calibration/measurement status.
- Sample (example) every **1 s**; store temperature in °C and pressure in Pa, reject obviously invalid readings.
- Apply optional 3–5 sample moving average, with sensor value and processed value both available for debugging.
- Set `alarm = true` when processed temperature exceeds an adjustable threshold (optional hysteresis avoids rapid toggling).
- **Output control:** LED ON when alarm active, OFF otherwise.
- Baseline publishes normal telemetry periodically (e.g. every **5 s**) and **an additional alarm message** immediately upon event. The additional transmission creates a plausible **testable** traffic signal.
- Keep telemetry fields, QoS, connection persistence, broker and TLS settings the same across modes. Define payload serialization once and add a defense layer around it.

**Example logical message (plaintext only inside the protected MQTT connection):**

```json
{
  "seq": 104,
  "temp_c": 24.7,
  "pressure_pa": 100890.0,
  "alarm": false,
  "kind": "telemetry"
}
```

An alarm message can include a longer `detail` field in the *unprotected baseline* so its packet length differs; document that this is a controlled workload assumption, not a universal property of IoT alarms. The subscriber must ignore dummy messages for alert evaluation; the attacker must never read the encrypted `kind` field.

### 5.2 Repeatable labeled event generation

A real pressure/temperature sensor may not produce enough true alarms in a short session. Use **two explicit modes**:

- **Real-demo mode:** actual sensor threshold controls alarm and LED; use controlled safe warming/cooling if suitable, without damaging equipment.
- **Experiment mode:** use a seeded schedule or injected test readings *through the same threshold/LED/communications code paths*. Still sample the real sensor and save readings; label injected events as simulated in *private ground-truth logs*.

Recommendations:

- Generate event schedules with randomized offsets and spacing, e.g. **15–25 events in 10 minutes** (adjust if overlap makes labels ambiguous).
- Prevent trivial inference from repeated deterministic clock times or a fixed sequence number visible outside TLS (it should not be).
- Save a distinct random seed per **recording session**; replay comparable event schedules for paired defense configurations.
- Use both positive and negative observation windows; avoid label imbalance dominating accuracy.
- Keep MQTT topics and QoS consistent. Changing them in defense experiments may create confounds.

### 5.3 Mode-independent architecture

```text
Sensor/Event source → preprocessing → normalized logical messages
     → DEFENSE STRATEGY → MQTT library → TLS → TCP/IP → Wi-Fi
```

The `DEFENSE STRATEGY` sees message metadata, queues events if needed, and determines whether/when a *real or dummy* publish occurs. The broker/subscriber must know how to parse the fixed message schema and ignore dummies without giving the network observer that information.

---

## 6. Defense variants

| ID | Publisher behavior | Leakage targeted | Expected cost/limitation |
|---|---|---|---|
| **B0 — baseline** | Regular telemetry + extra event-triggered publish; natural payload lengths | None | Most event-visible by design |
| **D1 — padding** | Keep the baseline schedule, pad MQTT payload to target length | Payload-size variation | Extra bytes; extra publish timing still visible |
| **D2 — constant-rate** | Publish every `Δ` seconds; insert pending event state in next slot; **no extra publishes** | Burst/timing variation | Event-notification delay; length differences may remain |
| **D3 — combined** | Constant-rate **and** fixed-length payloads | Both timing and size | Higher bytes + delay; retransmission/ACK behavior can still leak |
| **D4 — optional dummies** | Add dummy transmissions matching the real packet structure, ideally padded | Temporal sparsity | Bandwidth/energy; poorly shaped dummies might be recognizable |

**Padding implementation:** Serialize the complete logical payload, then add a controlled padding field until the final encoded **MQTT application payload** reaches the target size. Account for JSON escaping/encoding and a defined maximum; if any valid event message exceeds the target, either increase the target for *all* modes or report it. Confirm wire-length reduction experimentally; equal MQTT payload lengths do **not** guarantee identical observable IP/TCP/TLS packet sizes.

**Constant-rate implementation:** Maintain an event queue or most-recent-alarm state, and publish at fixed slots, e.g. `t0 + nΔ`. Under equal conditions, send *exactly one* application publish per slot. If events accumulate faster than the reporting rate, choose and document a policy: queue (increases latency), coalesce (may lose intermediate events), or aggregate (larger payload). Include timeout, reconnect and clock drift handling. This is a **privacy/reliability tradeoff** and cannot be ignored.

**Dummy implementation:** Produce dummy data that uses the same MQTT QoS, topic length, and schema shape as legitimate messages; mark it inside encrypted payload for subscriber filtering. Do not expose dummy-vs-real through distinct topics or network ports. If real events remain larger than dummies, dummy injection alone may not hide them.

**Research honesty:** The combined defense may make events **unobservable to the selected metadata features in the idealized single-flow workload**, but this does not prove resistance to a more capable attacker, device-specific Wi-Fi metadata, network failures, traffic bursts after reconnects, or cross-device correlation.

---

## 7. Passive metadata-only attacker

### 7.1 Threat model

- **Observation point:** PC network interface capture of Pico W ↔ broker TLS traffic, treated as a passive on-path observer.
- **Attacker features allowed:** packet capture timestamps, packet sizes, source/destination direction, counts, inter-arrival times, byte totals, observable TCP flags/flow boundaries. Optionally compare TCP/IP lengths against extracted TLS record sizes where reliably parsed.
- **Not allowed:** broker audit logs, MQTT decoded messages, TLS session keys, subscriber output, application event flags, event-seed value, secrets, sensor plaintext.
- **Target:** binary classification of **event present in a time window** vs no event.
- **Important:** traffic to/from the PC on unrelated services must be excluded, as must the locally generated subscriber connection.

### 7.2 Capture, extraction and labels

- Start with a capture filter such as `host <PICO_IP> and tcp port 8883`. Record the network interface and capture method.
- Export per-packet metadata and a connection/session identifier; Wireshark/TShark example for a visible TCP flow:

```bash
tshark -r capture.pcapng -Y 'ip.addr == <PICO_IP> && tcp.port == 8883' \
  -T fields -e frame.time_epoch -e frame.len -e ip.src \
  -e ip.dst -e tcp.len -e tcp.stream > packets.tsv
```

> Configure a suitable field separator (`-E separator=/t`) and headers (`-E header=y`) in the actual script. **Do not extract MQTT fields or use TLS key logs**. Capturing `frame.len` measures visible link frames and may include L2 details; also record `ip.len` / `tcp.len` to distinguish layers. Depending on capture interface, checksum offload and packet coalescing can affect observations.

- Ground-truth logger writes `session_id, event_id, event_time, event_type, simulation_mode` **out of band**. Do not include this file in classifier feature generation.
- Align event labels with capture timestamps through a measured synchronization procedure. For simple use, have the PC initiate test events over USB serial and log send/ack timestamps in PC monotonic time; quantify serial/jitter uncertainty. Do **not** subtract Pico `ticks_ms` from PC wall-clock time without calibration.
- Convert packets into fixed windows, e.g. **2 s / 5 s / 10 s**. Label a window positive if it contains an event onset (or defined onset tolerance), and explicitly report the chosen labeling rule. Use one windowing convention for all defenses.

### 7.3 Features and models

- Per window: packet count, outgoing bytes, incoming bytes, mean/std/max packet length, mean/std/min inter-arrival gap, counts of large packets, number of short gaps, TCP connection setup events.
- Start with a transparent **threshold/rule-based detector** (high packet count/bytes or short-gap bursts).
- Then train **Random Forest** or logistic regression using the same allowed metadata; use class-balanced metrics if event windows are rare.
- Consider a simple ablation: (a) timings only, (b) sizes only, (c) both. This reveals which leakage each defense actually reduces.
- Train a *separate knowledgeable attacker* for **each** defense mode. Testing only an attacker trained on B0 against D3 may exaggerate privacy protection.
- Split by **entire recording sessions**: no random packet/window split across train and test for the same recording. Prevent adjacent window overlap/leakage; hold out complete sessions and event schedules.
- Use repeated sessions and report a naive majority-class/random baseline; report **precision, recall, F1, false-positive rate**, balanced accuracy, and confusion matrices. Provide uncertainty intervals if feasible.

---

## 8. Experimental protocol

### 8.1 Independent variables and controls

**Defenses:** B0, D1, D2, D3; optional D4.  
**Workloads:** Low/high event density and low/high telemetry rate (be careful not to create an unmanageably large factorial design).  
**Controlled factors:** same Pico W, sensor driver, firmware revision, payload schema, MQTT QoS, TLS settings, broker/subscriber, AP/location, channel, run duration, physical placement, label generation method.  
**Blocking factors:** time of day, background Wi-Fi traffic, broker workload; randomize defense run order to avoid systematic drift.

**Practical initial defaults — adjust after pilot:**

| Parameter | Proposed initial value | Why |
|---|---|---|
| Sensor sampling | 1 reading/s | Enough for simple filter/threshold |
| Baseline telemetry | 1 publish/5 s | Observable event bursts without much traffic |
| Constant-rate interval | 5 s; sensitivity at 1 s | Low overhead first, then lower-latency option |
| Padding target | 160 B or enough for longest valid message | Must be determined from actual serialized payloads |
| Window size | 5 s (test 2 s and 10 s) | Compare short/long observation scales |
| Per-run duration | 10 min | Manageable capture, multiple events |
| Sessions | Pilot 2 per mode; target 5–10 per mode if time permits | Keep train/test sessions independent |
| MQTT QoS | 0 primary, optional QoS 1 extension | Minimize ACK-related confounding |
| TLS connections | Long-lived per session | Avoid repeated handshake noise in primary experiment |

**Check:** 15–25 events/10 min with 5-second windows may yield many event windows. Inspect event-positive prevalence and tune spacing before training; more data may be needed for stable estimates.

### 8.2 Scenario A — can the attacker infer events?

1. Run baseline B0 with seeded event schedules; capture PCAP, metadata CSV, and private ground truth.
2. Validate that a simple count/size rule recognizes at least some labeled events. If it does not, examine whether the workload emits any observable difference; **do not claim a successful attack without evidence**.
3. Repeat with D1, D2, D3, optional D4; keep workload, QoS and TLS consistent.
4. Build session-separated training/testing sets per mode; compare attack performance with matched metrics and confusion matrices.
5. Repeat with timing-only and size-only features to explain the privacy mechanisms.

**Primary outcome:** held-out, per-defense event inference F1 (plus false-positive rate, precision/recall, and class prevalence).

### 8.3 Scenario B — what does privacy cost?

1. For the same sessions, record **Pico→broker actual transmitted bytes**, including TLS/TCP overhead measured at a consistent network layer.
2. Record useful delivered sensor readings, total publishes, delivery rate, reboot/crash counts, connection loss, and Pico free-heap snapshots.
3. Measure event-notification latency using a **common-clock** method where possible: PC-trigger issuance → PC subscriber receipt (with USB trigger uncertainty documented), or an explicitly calibrated device/PC clock offset.
4. Repeat with low/high publishing intervals and two event densities. Verify the scheduled publishing rate under device load.
5. Note that buffering may increase event-notification delay, and padding/dummies may increase radio-on time (but **do not claim measured energy** without instrumentation).

**Secondary outcomes:** relative bandwidth overhead, event-delivery latency distribution (median, p95), minimum free heap, delivery success rate.

### 8.4 Formulas

```text
Bandwidth overhead (%) = 100 × (bytes_defended − bytes_baseline) / bytes_baseline
F1 = 2 × precision × recall / (precision + recall)
Delivery rate (%) = 100 × delivered genuine messages / sent genuine messages
Event latency (ms) = subscriber receipt time − event trigger reference time
Privacy gain (for selected metric) = F1_baseline − F1_defended
```

Use event-trigger timestamps aligned to the receiver clock for the latency formula and **report measurement uncertainty**. For error bars, use session-level estimates and a CI/bootstrap over **independent sessions**, not individual correlated packets. A negative bandwidth overhead is possible if constant-rate replaces a very event-heavy baseline; interpret instead of forcing the expected sign.

---

## 9. Logging schemas and reproducibility

Example `manifest.json` (replace placeholders with actual values):

```json
{
  "session_id": "B0_seed031_run01",
  "mode": "baseline",
  "seed": 31,
  "firmware": "record-version-and-git-sha",
  "device": "Pico W RP2040",
  "sensor": "confirm-model",
  "sampling_ms": 1000,
  "publish_ms": 5000,
  "padding_target_bytes": null,
  "mqtt_qos": 0,
  "tls_peer_verified": true,
  "network_capture_iface": "record-interface",
  "pcap_file": "capture.pcapng",
  "ground_truth_file": "events_private.csv",
  "metadata_file": "packets.csv"
}
```

**Private ground truth:** `session_id,event_id,pc_reference_time,event_origin,alarm_state`  
**Packet metadata:** `session_id,pc_time,flow_id,direction,frame_len,ip_len,tcp_payload_len,tcp_flags`  
**Subscriber:** `session_id,seq,kind,received_pc_time,temperature,pressure,event_id`  
**Device debug:** `session_id,pico_ticks_ms,free_heap_bytes,queued_events,reconnect_count,led_state`

Separate folders for `pcaps/`, `events_private/`, and `metadata_only/`. The attacker script reads `metadata_only/` plus **training labels for supervised training**, never broker/subscriber content as input features. Store labels with test data strictly for final scoring.

Record every run's starting/ending time, firmware/build versions, sensor ID, broker configuration checksum, network signal/placement if available, faults, and analysis commit hash.

---

## 10. Step-by-step build plan and acceptance gates

### Phase 0 — Setup and security feasibility (days 1–2)

- [x] Verify device is actually **Pico W**, not Pico.
- [x] Identify sensor model, supply requirements, wiring, I²C scan and valid reading.
- [x] Install MicroPython, PC tools, version control.
- [x] Bring up Mosquitto and an authenticated subscriber with TLS 1.3 required.
- [x] Confirm real server certificate validation; wrong-certificate and hostname-mismatch tests fail.

**Gate 0 passed, 2026-12-07:** real BMP280 readings and verified Pico-to-broker
TLS 1.3 work; [M05 evidence](M05-pi.md#5-evidence-and-firmwareclient-record).
Retain this compatibility gate after firmware/client changes; never disable
certificate or hostname verification to regain connectivity.

### Phase 1 — IoT application (days 3–4)

- [ ] Sensor polling, simple filter, threshold/hysteresis, LED output.
- [ ] Baseline MQTT periodic telemetry + event-triggered alarm.
- [ ] PC subscriber displays readings and discards malformed messages.
- [ ] Persist sent/delivered IDs; reconnect handling and watchdog/error states.

**Gate 1:** at least 10 minutes of stable telemetry with visible LED and receiver logs.

### Phase 2 — Capture and baseline attack (days 5–6)

- [ ] Confirm PCAP shows TLS but not MQTT plaintext.
- [ ] Create metadata extraction script and filter out unrelated flows.
- [ ] Generate/replay event schedules; store private labels.
- [ ] Train threshold detector + a simple ML classifier using session-separated data.
- [ ] Plot size and rate changes during baseline events.

**Gate 2:** demonstrate a *measurable* event-inference signal and quantify accuracy/F1. If no signal, revise event workload transparently before testing defenses.

### Phase 3 — Privacy defenses (days 7–9)

- [ ] D1 padding with verified serialized size target.
- [ ] D2 fixed-rate scheduler with documented queue/coalescing policy.
- [ ] D3 combined strategy, no extra event-triggered publishes.
- [ ] Validate LED and legitimate alert reception under all modes.
- [ ] Optional D4 dummy publisher only after D1–D3 pass.

**Gate 3:** protocol correctness and subscriber delivery survive each defense without leaking dummy labels to network observer.

### Phase 4 — Controlled evaluation (days 10–12)

- [ ] Pilot runs to tune event rate, durations and minimum useful dataset.
- [ ] Balanced randomized mode order; multiple independent sessions.
- [ ] Capture metadata, subscriber and device logs, manifests.
- [ ] Train separate attacks per defense; report held-out test performance.
- [ ] Compare wire bytes, latency, memory and reliability.

**Gate 4:** credible reproducible measurements with no fabricated/imputed results.

### Phase 5 — Report and demonstration (days 13–14)

- [ ] Architecture + threat model diagram and demonstration video.
- [ ] Plots: traffic timelines, F1/balanced accuracy, bytes, latency CDF/boxplot, RAM.
- [ ] Discussion: what leaked, what defense hid, failure cases, workarounds.
- [ ] Four-member responsibilities, code README, reproduction instructions.

**Gate 5:** peers can reproduce a run from repo and manifest without seeing hidden secrets.

> This is a **two-week example schedule**, not a time estimate for any particular team. Reduce variants/runs if your course duration is shorter; retain the attack validity and TLS security gates.

---

## 11. Risks, tradeoffs, and mitigations

| Risk | Why it matters | Mitigation |
|---|---|---|
| TLS verification absent on MicroPython build | Invalidates “secure MQTT/TLS” claim | Verify `CERT_REQUIRED`, CA trust, hostname, clock, and rejection of invalid server |
| Pico W memory exhausted by TLS/padding buffers | Crashes, skewed metrics | Track `gc.mem_free()`, preallocate bounded buffers, lower max payload, consider C SDK |
| No alarm-correlated baseline traffic | No meaningful inference attack | Explicit baseline event publish, controlled schedule; verify PCAP before classifier |
| Constant-rate can leak message sizes | Timing defense alone insufficient | Compare D2 and D3; pad to checked target |
| Buffering hides alerts but delays them | Operational safety tradeoff | Report event delay p95 and queue losses; avoid real emergency use |
| Packet boundaries change due to TCP/TLS | Application padding ≠ equal wire packets | Verify `frame.len`/`ip.len` distributions and fragmentation; do not overclaim |
| Attacker is accidentally given labels/plaintext | Inflated/invalid attack evidence | Independent metadata extractor and strict feature whitelist |
| Training/test overlap | Unrealistically high F1 | Split whole sessions and event seeds; document labels/windowing |
| Different background traffic or reconnects | Confounding | Same AP, randomized run order, record retransmissions and reconnections |
| Dummy messages easily identified by topic/QoS | Ineffective defense | Same topic/QoS/shape, internal encrypted dummy flag |
| External on-path attacker assumption differs from PC capture | Threat-model mismatch | State PC capture is a measurement proxy and list visibility differences |

---

## 12. Expected results *format* (do not pre-fill numbers)

| Mode | Held-out F1 ↑ | False-positive rate ↓ | PCAP bytes | Bandwidth overhead % ↓ | Event delay p95 ms ↓ | Pico min free heap KB ↑ |
|---|---:|---:|---:|---:|---:|---:|
| B0 Baseline | TBD | TBD | TBD | 0 (reference) | TBD | TBD |
| D1 Padding | TBD | TBD | TBD | TBD | TBD | TBD |
| D2 Constant-rate | TBD | TBD | TBD | TBD | TBD | TBD |
| D3 Combined | TBD | TBD | TBD | TBD | TBD | TBD |
| D4 Dummies (optional) | TBD | TBD | TBD | TBD | TBD | TBD |

**Interpretation prompts for the report:**

- Did a knowledgeable attacker still succeed after each defense? What information was left observable?
- Did a simple threshold model succeed about as well as a learned classifier?
- Which defense gave the strongest F1 reduction per extra 1 KB of network traffic?
- How much delayed alarm delivery resulted from scheduling? Was delivery still correct?
- Did memory usage or reconnection behavior invalidate any experimental runs?
- Would this defense be acceptable for environmental monitoring versus safety-critical alarms?
- How might an adversary with other vantage points, more training data, or cross-device context do better?

---

## 13. Useful reading and authoritative documentation

1. **Apthorpe, Reisman, Feamster (NDSS 2017)**, *A Smart Home is No Castle: Privacy Vulnerabilities of Encrypted IoT Traffic*. Evidence that encrypted traffic rates can reveal interactions. https://www.ndss-symposium.org/ndss2017/poster/a-smart-home-is-no-castle-privacy-vulnerabilities-of-encrypted-iot-traffic/
2. **Apthorpe et al. (PoPETs 2019)**, *Keeping the Smart Home Private with Smart(er) IoT Traffic Shaping*. Research on traffic-shaping privacy tradeoffs. https://petsymposium.org/popets/2019/popets-2019-0040.php
3. **Raspberry Pi official Pico documentation**: Pico W memory, networking and hardware. https://www.raspberrypi.com/documentation/microcontrollers/pico-series.html
4. **MicroPython SSL/TLS documentation**: verify version-specific certificate-validation capability. https://docs.micropython.org/en/latest/library/ssl.html
5. **Mosquitto TLS documentation**: configure broker certificates and secured listener. https://www.mosquitto.org/man/mosquitto-tls-7.html
6. **Mosquitto broker config**: listener, certificate and access configuration. https://mosquitto.org/man/mosquitto-conf-5.html
7. **Wireshark TShark manual**: trace filtering and allowed metadata export. https://www.wireshark.org/docs/man-pages/tshark.html
8. **scikit-learn documentation**: grouped cross-validation and classification metrics. https://scikit-learn.org/stable/modules/cross_validation.html

---

## 14. Deliverable checklist

- [x] Firmware reads a real pressure/temperature sensor and controls the Pico W LED.
- [x] Pico W publishes MQTT data with **validated TLS server identity**.
- [x] Broker/subscriber run on the PC; encrypted network PCAP exists.
- [x] Passive attacker model and metadata-only feature extraction are documented.
- [x] Ground-truth events are independently logged and aligned.
- [x] Baseline event inference score and confusion matrix are documented.
- [x] Padding and constant-rate defenses work; combined mode if practical.
- [x] Per-defense knowledgeable attacker evaluation uses held-out sessions.
- [x] Bandwidth, latency, reliability and RAM measurements are reported.
- [x] Architecture, implementation, experiment settings, figures, limits and references are in the report.

Reviewed against delivered evidence on 2026-12-30; see the
[M27 deliverable crosswalk](M27-deliverables.md). These artifact checks do not
close M27's additional independent-peer requirement. No peer reproduction has
been reported, so Gate 5 remains pending.

**Study emphasis:** An academically credible outcome can be that some defenses **do not** work well or cost too much. The value comes from a correct threat model, realistic and controlled experiments, and clear discussion of limitations—not from forcing a perfect privacy score.

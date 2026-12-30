# M24 architecture and threat boundaries

Status: architecture review completed 2026-12-30. This document describes the
implemented bench and its evidence boundaries. It does not claim new hardware
testing or close the final report/demonstration milestones.

## Hardware, network and data flow

```mermaid
flowchart LR
  subgraph Device["Pico W: local application"]
    Sensor["BMP280 temperature / pressure"]
    Processor["Validate, moving average, hysteresis"]
    LED["On-board LED"]
    Publisher["B0 / D1 / D2 / D3 publisher"]
    Sensor -->|"I2C0: SDA GPIO0, SCL GPIO1"| Processor
    Processor -->|"Local alarm state"| LED
    Processor -->|"Reading and transition"| Publisher
  end
  AP["Lab Wi-Fi access point / LAN"]
  subgraph PC["Trusted Windows PC"]
    Broker["Mosquitto: TLS listener 8883, MQTT authentication"]
    Subscriber["TLS subscriber: plaintext JSON and receipt log"]
    Capture["Npcap / dumpcap / TShark: filtered Pico-broker capture"]
    Control["Experiment console / collector and private USB logs"]
    Analysis["Whitelisted metadata extraction and analysis"]
    Broker -->|"Separate authenticated TLS connection"| Subscriber
    Capture -->|"Packet metadata only"| Analysis
  end
  Publisher <-->|"MQTT over TLS"| AP
  AP <-->|"Pico-broker encrypted TCP flow"| Broker
  AP -.->|"PC interface observation; not an RF monitor"| Capture
  Control -.->|"USB provisioning, run control, private diagnostics"| Processor
```

The recorded hardware is a Pico W with a BMP280 (`chip_id=0x58`, I2C address
`0x76`), powered from 3V3/GND. SDA uses GPIO0 (physical pin 1), SCL GPIO1
(physical pin 2), on I2C0. These are recorded bench settings, not values
established by the placeholder configuration. The on-board LED uses the board
pin name `LED`. USB supplies the programming/logging connection to the PC.
See [hardware identification and wiring](M02-pi.md) and the
[hardware validation record](m02_hardware_record.md).

The PC runs the broker, subscriber, capture tools and evaluator. The capture
selects the Pico/broker IPv4 TCP endpoints and TLS port; it does not feed the
subscriber's plaintext payloads to the model. The subscriber-broker connection
is a separate TLS connection, not an end-to-end opaque relay through the broker:
Mosquitto terminates TLS and can read the application messages. Wi-Fi addresses,
serial ports and credentials are locally provisioned, not architectural constants.

## Components and local state

| Component | Implemented responsibility and source |
|---|---|
| Firmware entry/network | [main.py](../pico/main.py) starts networking/publication and the sensor loop; local processing can continue if publisher setup fails. [mqtt_tls.py](../pico/mqtt_tls.py) constructs verified TLS clients. |
| Sensor/LED application | [sensor_loop.py](../pico/sensor_loop.py) reads the BMP280, drives the LED and invokes publication. [events.py](../pico/events.py) validates readings, filters temperature/pressure and updates hysteresis. |
| Publication and defenses | [telemetry.py](../pico/telemetry.py) owns publication IDs, reconnect state and the fixed-rate FIFO. [defense.py](../pico/defense.py) selects modes and encodes exact-length padded payloads. |
| Run lifecycle | [experiment_control.py](../pc/experiment_control.py) and [run_m09.py](../pc/run_m09.py) provision sources, stage temporary thresholds/mode, start capture/subscriber, retain logs and restore saved configuration. |
| Capture boundary | [capture_session.py](../pc/capture_session.py), [extract_metadata.py](../pc/extract_metadata.py) and [make_windows.py](../pc/make_windows.py) retain raw evidence, check capture quality and produce numeric windows. |
| Frozen evaluation | [run_m21.py](../pc/run_m21.py) fits/selects before test access and commits predictions before scoring. M22 measures costs; M23 generates consolidated comparisons. |
| Live preview | [live_alarm_capture.py](../pc/live_alarm_capture.py) exports a separate metadata stream; [live_alarm_inference.py](../pc/live_alarm_inference.py) applies locked models without retraining. Final capture and replay checks remain separate. |

Recorded experiments use one sample per 1,000 ms and a three-sample moving
average. Invalid readings are excluded from filtering/alarm evaluation; the
previous alarm state remains, and counters/logs record invalid samples/errors.
The alarm starts inactive, activates when processed temperature is **above**
ON and clears when **below** OFF; equality retains state. Controlled runs and
the recent real-sensor demo use ON 22.5 degrees Celsius / OFF 22.0 degrees
Celsius. Example-file thresholds 30/28 degrees Celsius are placeholders, not
the settings of those recordings. Pressure is measured in pascals.

LED state is computed locally, independently of subscriber delivery. Network
errors are recorded, not proof that local sensing stopped. Blocking networking
can still delay sampling/slots; watchdog/reset, queue and reconnect behavior
must be interpreted from each run's evidence. The controlled recordings disable
the optional watchdog. A startup watchdog flag alone is not a measured runtime
crash. A logged LED command does not establish a person's physical observation.

## Workloads and delivery policies

**Real sensor demo:** valid real temperature/pressure readings pass through
the filter and threshold detector. Warming/cooling produces actual local
transitions. The live launcher currently defaults to 90 seconds per mode;
predictions cover `[15,90)` seconds after the observed Pico SYN in 5-second
windows. See the [demo guide](live-alarm-demo.md).

**Controlled simulated workload:** a private stored schedule substitutes an
alarm-driving temperature when the real sensor reading is valid. The physical
sensor, pressure reading, filtering, LED, Pico firmware, MQTT/TLS and network
remain real. Outgoing processed temperature follows the simulated input;
private raw temperature remains a real sensor measurement. Labels describe
actual realized activation/clearing onsets, not merely the planned schedule or
the continuous alarm state. M18 additionally injects stalls/broker outages;
its stress records are separate from accepted healthy M20 recordings.
See [integration policies](M18-integration.md) and
[frozen collection protocol](../experiments/phase4_protocol.json).

The accepted M20 collection has eight matched schedule blocks, one run per mode
in each block, with four training, two validation and two test sessions per
mode. It uses a 15-second warmup and 600-second analysis interval. Short live
demos do not replace this held-out evaluation or the long stability checks.

| Mode | Healthy publication policy | Delivery/failure policy |
|---|---|---|
| B0 | Natural JSON; 5-second periodic telemetry plus immediate extra messages on activation/clearing. | No alarm FIFO/replay. Failed immediate alarms are not retained for later delivery. |
| D1 | Same timing and delivery as B0; JSON MQTT application payload padded to exactly 320 UTF-8 bytes. | Padding overflow refuses publication; it does not truncate readings or expand the target silently. |
| D2 | One application message per 5-second slot when connected and able to publish: oldest queued alarm replaces telemetry, otherwise latest valid telemetry. | Eight-event FIFO; overflow drops/logs the oldest alarm. Failed alarm remains queued. Reconnect-only or missing-reading slots send no application message; late slots are skipped without catch-up bursts. |
| D3 | D2 slot/FIFO policy plus the same 320-byte encoder as D1. | Same overflow, retry and missed-slot policy as D2. |

All modes use the same telemetry topic, QoS 0 and non-retained publishes in
the experiment. A returned publish call is not a QoS 0 delivery acknowledgement;
subscriber receipts establish observed delivery. A failed connection may still
lose a message after a local return. Queued alarm readings can be older than
the latest sensor sample; telemetry slots may use the last valid reading when
fresh reads fail. Fixed-rate modes provide neither immediate alarms nor an
unconditional constant packet stream under stalls, reconnects or outages.
Padding fixes application bytes, not IP/TCP/TLS record lengths or radio airtime.

## TLS and endpoint trust

The [Mosquitto template](../broker/mosquitto.example.conf) listens on TCP 8883,
disallows anonymous clients, uses a password file and server certificate/key,
and requires TLS 1.3. The [pinned Pico firmware](../firmware/tls13/README.md)
enables upstream TLS 1.3 support; it retains TLS 1.2 support, but the project's
broker and PC client policy require TLS 1.3. There is no plaintext fallback
listener in this configuration. Generic stock firmware is not interchangeable
with the tested build. Actual negotiation is checked in capture evidence, not
inferred from the legacy ServerHello version field alone.

The Pico explicitly requires CA-chain verification and connects with the
configured broker host as the TLS server name. Configuration refuses disabled
verification or a different verification hostname. The PC subscriber uses a
CA-loaded TLS client context, TLS 1.3 minimum and hostname verification with
Common Name fallback disabled. Server identity must match the certificate SAN,
including an IP SAN when connecting by IP. MQTT credentials authenticate the
client to the broker; this is not mutual TLS client-certificate authentication.
Trusting the configured lab CA is not leaf-certificate pinning.

Certificate date validation depends on a reasonable UTC clock. Pico startup
uses the configured NTP source or a deliberately preset RTC and rejects a year
earlier than 2026. A minimum-year check is not authenticated time acquisition;
the lab provisioning/time source remains a trust assumption. Failed time/TLS
setup does not authorize an insecure fallback. Local sensing can continue while
the publisher remains unavailable or retries a verified connection.

Historical [M05 evidence](M05-pi.md) records real-board valid-connection,
wrong-CA, hostname/SAN rejection and encrypted-capture checks for the custom
firmware. That evidence is not a new TLS test performed for M24. Credentials,
CA private keys, broker private keys, local configurations and private run logs
stay outside public artifacts. A CA public certificate is a trust anchor, not
a secret. A compromised trusted PC, CA or provisioned device is outside the
metadata-only adversary's assumed capabilities.

## Observer and evaluator boundary

```mermaid
flowchart LR
  Raw["Private raw capture"] --> Gate["TLS / flow / capture-quality checks"]
  Gate --> Packets["Whitelisted packet metadata"]
  Packets --> Windows["Canonical numeric feature windows"]
  Windows --> Predict["Frozen metadata attacker prediction"]
  Predict --> Commit["Commit predictions before test scoring"]
  subgraph Private["Privileged evaluator: never a prediction input"]
    Logs["USB events, clock calibration, receipts and private labels"]
    Score["Join labels to committed predictions; measure costs"]
    Logs --> Score
  end
  Commit --> Score
  Score --> Public["Aggregate results, figures and limitations"]
```

The adversary is passive and observes encrypted traffic metadata at a vantage
point capable of seeing the selected Pico-broker IP/TCP flow. It may know the
defense mode, endpoints and experiment design and may train separate attackers
per mode. It is not assumed to decrypt TLS, read sensor memory, control the
broker, inspect USB logs, inject/drop traffic or access the private realized
test schedule. Endpoint compromise and active traffic manipulation are outside
this evaluated threat model; TLS confidentiality does not imply metadata privacy.

| Data | Boundary and permitted use |
|---|---|
| Packet observations | Relative timestamp, anonymous flow ID, direction, IPv4 length, TCP payload length, flags and retransmission indicator form the extraction whitelist. Endpoints select the flow; they are not learned identity features. TCP payload length is an encrypted-traffic size observation, not decoded MQTT content. |
| Model matrix | Exactly 20 numeric columns: for each direction, packet count, IPv4 bytes, TCP payload bytes, IPv4 length mean/population standard deviation/maximum, interarrival mean/population standard deviation, burst count and maximum packets per burst. Bursts use a 0.25-second gap; ACKs and retransmissions remain included. |
| Join/control values | Window IDs, assignment/session/schedule identities, splits, absolute timestamps, defense-mode labels and lineage paths do not enter the traffic-model matrix. Mode selects a frozen per-mode model externally. |
| Forbidden prediction inputs | Plaintext temperature/pressure, alarm state/kind, event IDs, MQTT topic/payload/padding fields, device heap/LED/reconnect logs, subscriber receipt contents/timing, private schedules and ground-truth labels. Privileged cost accounting may use these separately. |
| Training labels | The supervised training path may join authorized training labels; validation labels select hyperparameters/thresholds. Imputation/scaling fit training only. This does not grant the predictor access to held-out labels or realized test schedules. |
| Evaluator-only test truth | M21 freezes choices and commits test predictions before accessing held-out labels. Its persistent access ledger blocks reselection after test-label access. Calibrated event clocks support evaluator labels/costs, never traffic features. |
| Separate controls | Majority/random references and the training-derived schedule-position control contextualize leakage. The position control uses window position explicitly and is not presented as a metadata traffic model. |

The predictor detects an activation **or clearing onset** in a traffic window,
not whether the alarm is continuously ON. This distinction applies to the
controlled classifier and the live demo. A positive D3 constant rule is not
evidence of discrimination. See [M21 model and test-access rules](M21-evaluation.md).

Raw captures, plaintext subscriber logs and private labels may coexist on the
trusted PC. Their separation is an implemented schema/workflow boundary, not
an OS sandbox against a malicious PC operator. Models receive canonical
numeric arrays, not paths into raw evidence. The offline extractor uses an
isolated Wireshark configuration, clears the keylog environment and discards
embedded capture secrets before analysis. Rejected captures are not promoted
to accepted feature datasets. Explicitly provisional live-demo diagnostics
retain failed audit status rather than rewriting the original checks.

## Measurement limits and evidence

The PC-interface capture is a proxy for an on-path observer. It sees traffic
at the broker host, after host/network buffering and the available Wi-Fi/LAN
path. It does not measure radio airtime or reproduce an arbitrary Wi-Fi sniffer's
view; link-layer protection, offload, retransmissions and capture position can
change visibility. Driver/power-saving settings affect measured timing.
Subscriber traffic and unrelated flows are excluded. Capture drops, missing
segments, fragmentation, reconnects and insufficient coverage must retain
their declared exclusions or failure status.

M22's primary bandwidth scope is outbound IPv4 total length over `[15,615)`
seconds after the selected Pico SYN, including ACKs/retransmissions. Heap and
reliability use whole-session scopes. Neither IP bytes nor sampled heap is
measured energy, Wi-Fi airtime or transient peak allocation. M10's device/PC
clock mapping supports actual-onset latency only where its calibration exists.
Subscriber receipt time alone cannot establish onset time or a classifier label.

The [completed real-sensor demo](live-demo-results-20261230.md) illustrates this
boundary: all four captures pass quality checks and all 60 feature/prediction
windows reproduce, but D1-D3 retain strict replay failures from 100 ns SYN-anchor
differences. The demo has no calibrated onset clock and does not provide onset
accuracy/latency estimates. It remains separate from the accepted M20 dataset.

Evidence sources: [M18 integration](M18-integration.md),
[M21 evaluation](M21-evaluation.md), [M22 accounting](M22-costs.md),
[M23 comparisons](M23-results.md) and their linked audit summaries.
Their physical test claims are historical evidence, not new M24 validation.

## M24 acceptance record

| Required item | Evidence in this document |
|---|---|
| Hardware/network/data-flow diagram and components | Hardware graph, wiring record, component/source table and local state behavior. |
| Metadata-only attacker and observer/evaluator split | Boundary graph, data-permission table, training/test-access rules and PC-capture limitations. |
| Workload, TLS and defense delivery details | Real/simulated distinction, B0-D3 policies, TLS identity/authentication/time assumptions and failure behavior. |

M24 is complete based on review against the linked implementation and existing
evidence. Documentation links and milestone counts are checked with this update.
No firmware, cryptographic implementation, model, data, acceptance threshold or
saved measurement was changed. M25, M26, M27 and Gate 5 remain separate work.

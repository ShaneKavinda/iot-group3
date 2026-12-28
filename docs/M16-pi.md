# M16 — D2 fixed-rate sending

Status: **complete for the tested No SMPS bench configuration, 2026-12-28.**
Fresh healthy and stress recordings pass the unchanged 0.5 s receipt/wire
timing gates and the combined source/hash audit. The original Auto SMPS setting
was restored after the trial. Earlier failed recordings remain failed; the
successful trial supports a reproducible configuration without proving that
SMPS caused the earlier transport delays. See the acceptance record below.

D2 sends exactly one MQTT message in every 5 s slot while the connection is
healthy. An alarm replaces the telemetry message of the next slot instead of
adding a message. D2 hides *when* an alarm happens. It does not hide message
size: alarm messages stay about 60 bytes longer until M17 adds padding.

## Behaviour

| Situation | What happens |
|---|---|
| Normal slot | One telemetry message with the latest valid reading (up to 1 s old) |
| Alarm raised or cleared | The LED changes at once. The message waits for the next slot, up to 5 s, and carries the reading that caused it |
| Several alarms waiting | Oldest first, one per slot. Alarms are never merged; each keeps its own `event_id` |
| More than 8 alarms waiting | The oldest is dropped and logged, so the receiver still ends with the right state |
| Sensor read fails | The slot resends the last valid reading, logged as `last_valid_telemetry`. The receiver cannot see that it is old |
| No valid reading yet | The slot stays empty, logged as `no_reading` |
| Publish fails | The alarm stays queued and is retried with the same `event_id` and a new `seq` |
| Connection lost | One reconnect attempt per slot. That slot sends no message, so sending resumes on the next slot |
| Loop more than 0.5 s late | The slot is missed and logged. Nothing is sent late or in a burst |
| Clock drift | Slots are `start + n x 5 s` on the Pico clock, so delays do not add up |

`PUBLISH_MS` must be a multiple of `SAMPLING_MS`; otherwise startup fails. The
slot is served before the sensor is read, so extra work for an alarm in that
sample cannot delay it.

Limits:

- At QoS 0 a message can be lost after the Pico has sent it. D2 cannot detect
  that, just like B0. At QoS 1 a missing acknowledgement can cause a duplicate
  with the same `event_id`.
- A reconnect is visible to an eavesdropper, and queued alarms are lost if the
  Pico restarts.

## Device log

```text
M16 event=queued session_id=... event_id=... after_slot=1 queued_events=1
M16 slot=2 session_id=... outcome=sent content=alarm event_id=... waited_slots=1 queued_events=0 pico_ticks_ms=60000
M16 slots_missed session_id=... first_slot=3 count=1 pico_ticks_ms=66000
M16 event=dropped session_id=... event_id=... reason=queue_full
```

`outcome` is `sent`, `failed`, `reconnected`, `disconnected` or `no_reading`.
`pico_ticks_ms` is the Pico clock in ms when the slot started, before sending. On a
`slots_missed` line it is when the loop noticed.

## Recorded Pico evidence, 2026-12-27

Shane supplied GUI run `data/experiments/20261227T204927_167274Z/`, session
`c88a7b9264da3e87`. A fresh audit of the original PCAP with the existing M11
exporter passed; `pc/check_m16.py --run` also returned exit code 0 and `ok: true`.
The capture and metadata hashes match their quality report, the schedule hash
matches its manifest, and all nine deployed application hashes matched the
Pico sources at that review. The later stress harness changes the workload
module and its D2 boot guard; reconnect now collects garbage before allocating
a new TLS context. Combined acceptance requires unchanged core
application hashes between runs, including the slot scheduler, Wi-Fi and TLS
code. The 2026-12-28 combiner checks all nine deployed application files;
earlier versions checked only publisher, defense and event-processing files.
Raw evidence stays in the ignored run folder; the aggregate
[reviewed report](../results/m16_summary.json) records provenance and limitations.

This is a **physical Pico W/BMP280 and TLS-network run with simulated alarm
inputs**, using seed 31, 632 s analysis and 15 s warm-up. It contains 656 valid
real sensor samples in the M10 audit and 30 scheduled alarm transitions. Logged
LED commands are evidence of software output, not independent visual observations.

| Check | Measured result |
|---|---|
| Slot/publication/receipt count | 131 / 131 / 131; 101 telemetry and 30 alarms |
| Missing, extra or missed slots | None |
| Maximum receipt offset from fitted 5 s grid | 128.973 ms; audit tolerance 500 ms |
| Alarm delivery | All 30 received; each waited one slot |
| Onset-to-receipt delay | Median 2.583 s; maximum 5.046 s, below the 5.5 s audit bound |
| Clock mapping | Uncertainty 43.802 ms; measured drift -25.824 ppm |
| Captured packets | 549; one TLS 1.3 connection, no reconnect |
| Capture drops, retransmissions, unexplained TCP gaps | 0 / 0 / 0 |
| Outbound data packets outside slots / slots without data | 0 / 0 |
| Captured outbound TCP payload per slot | Telemetry: 340 B in 99 slots, 324 B in two; alarm: 404 B in 30 slots |
| Data packets per matched slot | Two; packet count is distinct from application publish count |
| Minimum sampled free heap | 416 B; low headroom, not a transient allocation measurement |
| Cleanup | Exact configuration restoration verified; LED commanded OFF |

![One received message per 5-second slot and arrival offsets](../results/figures/m16/slot-cadence.png)

Figure 1. Alarm publications replace telemetry in the slot grid. Receipt offsets
use the audited device/host clock mapping and a fitted grid phase; they are not
absolute hardware-clock accuracy. [Vector PDF](../results/figures/m16/slot-cadence.pdf).

![Logged LED command to alarm receipt, with delays for all 30 alarms](../results/figures/m16/alarm-delivery.png)

Figure 2. The first 90 s show logged alarm/LED commands followed by PC receipts.
The lower panel covers every alarm, with clock-mapping uncertainty bars. D2
queues the message while the local LED command takes effect at the transition.
[Vector PDF](../results/figures/m16/alarm-delivery.pdf).

![Captured TCP payload per slot and sampled free heap](../results/figures/m16/wire-and-heap.png)

Figure 3. Captured outbound TCP payload bytes are summed within 0.5 s of each
matched slot, excluding setup/teardown. They are not MQTT payload sizes. Alarm
slots remain larger, so this run does not establish size secrecy. Heap values
are sensor/diagnostic snapshots; transient allocation peaks are not measured.
[Vector PDF](../results/figures/m16/wire-and-heap.pdf).

**Remaining physical checks:** maximum logged queue depth was one. This run
does not exercise event bursts, eight-event queue overflow, publish timeout,
reconnect, loop overload or tick rollover. The full milestone remains open.
Reproduce the figures and aggregate report from the saved evidence with:

```powershell
.\.venv\Scripts\python.exe pc/plot_m16.py --run data/experiments/20261227T204927_167274Z
```

## Simulation evidence (not hardware)

On 2026-12-27 the Pico modules ran on the MicroPython Unix port against a loopback
Mosquitto broker over verified TLS, with 0.2 s samples and 1 s slots:

| Run | Result |
|---|---|
| B0, 12 alarms | 31 messages; alarms visible as extra messages between the regular ones |
| D2, same input | 20 messages in 20 slots, each within 2 ms of its slot; all 12 alarms received |
| D2 with the broker stopped for 3 s | All 12 alarms received in order; sending resumed on the slot grid |

Alarm slots carried 363-366 TCP payload bytes and telemetry slots 303-304, so size
still reveals alarms. These are simulation results; the physical normal-run
measurements above are separate evidence.

## Reproduce and finish physical checks

The normal GUI run above can be reused. The new `m16-stress` profile supplies the
remaining burst/overflow/recovery evidence. **Use profile v2 with a 420 s analysis
duration.** It is host-tested against the measured blocking timeout pattern;
physical acceptance of the corrected profile is still pending. Keep M16 open
until the combined acceptance command below passes on a new recording.

### Failed v1 run and correction, 2026-12-28

Run `20261227T215802_861563Z` correctly fails acceptance. It planned 26 alarm
transitions but generated only 20: step IDs 15, 16, 20, 21, 25 and 26 never crossed
the shared filter. Eleven reconnect attempts blocked for about 5 s each, producing
roughly 6 s sampling gaps. The original 6 s offline input spacing therefore
skipped excursions. All 20 actual alarms reached the receiver, but the queue
only reached eight and never overflowed. This recording cannot prove overflow.

The PCAP contains unanswered SYN retries during the outage. After broker restart,
the device also logged one `ENOMEM` and an incomplete data-bearing TLS attempt,
followed by a successful reconnect. The new reconnect path explicitly collects
garbage before allocating each fresh TLS context. The next recording below has
no `ENOMEM`; this single observation does not establish a general allocation
margin. Incomplete data-bearing TLS flows remain failures.

Profile **`m16-stress-v2`** spaces offline steps 12 s apart, restarts the broker at
about 305 s and leaves a longer drain/stability tail. Its strict audit still
requires all 26 transitions, oldest-event overflow drops and complete recovery.
Within the deliberate outage only, each planned transition may take up to 7.5 s
(5 s connect timeout, two further 1 s filter samples and 0.5 s margin); healthy
transition timing retains its 2.5 s bound. The original v1 schedule and failed
raw evidence are preserved; an immediate-failure-only simulation is no longer
the only stress regression.

### V2 physical run: stress handling passes, timing fails

Run `20261227T223400_253170Z`, session `0af954909b9ba38e`, uses the v2 profile
with ON/OFF thresholds 22.5/21.5 degrees C. The independent audit finds:

| Check | Recorded result |
|---|---|
| Actual filter/LED transitions | All 26 generated |
| Alarm fates | 20 surviving alarms received FIFO; six oldest events explicitly dropped |
| Queue depth | Healthy burst reaches five; outage reaches the bound of eight |
| Connection recovery | 19 measured connect timeouts, then a successful TLS reconnect |
| Loop recovery | 20 missed slots explained by the deliberate stall and connect timeouts; no catch-up burst |
| Logged device slot-start offset | Maximum 1 ms from the device grid |
| Capture quality | 266 packets; zero capture drops, truncation or unexplained TCP gaps |
| Sampled heap / cleanup | Minimum 544 B; configuration restored and LED commanded OFF |
| Final result | **Failed receipt and captured-data timing** |

Telemetry sequence 3 belongs to slot 4, whose logged start is 20.019 s. The
subscriber receives it at 21.271450 s: **1.252450 s late**, exceeding 0.5 s. Its
two captured outbound TCP data packets appear at 21.214944 s and 21.270559 s
(offsets 1.195944 s and 1.251559 s). Clock-mapping uncertainty is 40.149 ms and
does not explain the delay. The Pico logged the publish call returning before
the following sample at 20.054 s; these artifacts do not isolate the later delay
to Wi-Fi, host scheduling or another transport component.

One other telemetry receipt, sequence 21, is lost at broker shutdown and is
accounted for by the existing narrow QoS 0 outage rule. No surviving alarm is
missing. That explained outage loss is independent of sequence 3's timing failure.

![Failed stress timing, showing the late receipt and two late packets](../results/figures/m16-stress-timing/20261227T223400_253170Z-timing.png)

This diagnostic is explicitly **FAILED**, not milestone-completion evidence.
[Vector PDF](../results/figures/m16-stress-timing/20261227T223400_253170Z-timing.pdf).
The audit now retains successful handling checks and detailed timing offsets
while reporting all receipt/wire timing failures. Its 0.5 s limits are unchanged.
Original reports are retained in the run's
`events_private/timing-review-originals/`; raw logs and PCAP are unchanged.

Repeat the same 420 s v2 profile for a new acceptance attempt; no v3 schedule is
needed. Keep the existing healthy run. Do not mark this stress run complete or
remove the outlier from its recording. The transport delay's cause remains
unresolved; this audit change is diagnostic and does not prevent recurrence.

### Repeated timing failure and candidate heap preparation

Run `20261227T225510_366969Z` repeats the v2 settings and also fails timing:
telemetry sequence 35, slot 76 starts at 380.016 s; receipt is at 381.405206 s,
**1.389206 s late**. Its two captured data packets arrive 1.346177 s and
1.388272 s after the slot start. The earlier failure was sequence 3 / slot 4,
so this is recurring latency rather than one consistently misplaced slot.
All 26 transitions, six overflow drops, delivery of all 20 survivors, 19 connect
timeouts, successful reconnect and configuration restoration pass again.

![Repeated stress timing failure at slot 76](../results/figures/m16-stress-timing/20261227T225510_366969Z-timing.png)

[Vector PDF](../results/figures/m16-stress-timing/20261227T225510_366969Z-timing.pdf).
The original GUI reports are retained under the run's
`events_private/repeated-timing-originals/`; raw evidence is unchanged.

The device's sampled free heap rises from 7712 B before slot 76 to 94384 B
after it, consistent with automatic garbage collection around that publication.
Other publications also show heap recovery without a late packet, so this is
**not proof that collection caused the network delay**.

The updated `sensor_loop.py` now performs collection in the preceding sample's
idle interval when 500-1000 ms remain before the next D2 slot. It logs duration,
heap bytes reclaimed and remaining deadline headroom. It retains the original
slot grid and missed-slot policy: unexpectedly slow collection cannot cause a
catch-up burst. B0/D1 collection behavior is unchanged. This is a targeted
mitigation of observed low heap headroom, **not a physically verified fix for
the late packets**. Its first physical result is recorded in the next section:
heap headroom improves, while the transport timing failures remain.

Two new private device-log records support that test:

- `M16 gc_prepare`: `before_bytes`, `after_bytes`, `duration_ms`, `headroom_ms`
  and `next_slot` describe collection before the deadline.
- `M16 timing`: `call_start_ticks_ms`, `call_end_ticks_ms`, `call_duration_ms`,
  `heap_before_bytes`, `heap_after_bytes` describe each slot service call. Calls
  may include reconnect work; the report summarizes successful publishes
  separately and joins any late receipt to its sender trace.

The audit's `runtime_diagnostics` reports those measurements when present;
older recordings explicitly report them unavailable. A write returning on time
still does not prove radio transmission time. The 0.5 s receipt/wire gates remain
unchanged, and both recorded timing failures remain failed.

The probe-enabled firmware has now been exercised as described below. Keep that
firmware and the healthy recording for the next controlled network-path test;
additional scheduler or collection changes are not supported by these results.

### Probe-enabled run: the delay is after the slot call returns

Run `20261227T233034_220353Z`, session `0418e340ab6fbdec`, has the new probes and
again passes the functional stress checks. It generates all 26 transitions,
drops six oldest events, receives all 20 surviving alarms in order, and restores
the configuration. All 47 successful publishes have receipts in this run.
Two telemetry messages fail the unchanged 0.5 s timing gate:

| Message | Receipt offset from slot | Slot-call duration | Pre-call free heap |
|---|---|---|---|
| Sequence 43 / slot 84 | 1.348355 s | 13 ms | 90464 B |
| Sequence 45 / slot 86 | 1.594594 s | 12 ms | 90432 B |

Across all successful publications, the maximum slot-call duration is 16 ms
and minimum pre-call free heap is 89072 B. All 68 preparations are recorded;
collection takes at most 8 ms and leaves at least 948 ms before the deadline.
Minimum sampled free heap is 22448 B. These measurements confirm improved heap
headroom but do not support a long publish-call or overlapping-collection pause
as the explanation for these two late messages.

![Fast sender calls alongside delayed packets and receipts](../results/figures/m16-stress-timing/20261227T233034_220353Z-timing.png)

[Vector PDF](../results/figures/m16-stress-timing/20261227T233034_220353Z-timing.pdf).
The lower panel uses milliseconds and a separate scale: the two circled calls
complete quickly despite the corresponding late receipt/packet groups above.
Packet capture quality passes, with zero dropped/truncated frames and no
unexplained TCP byte gaps. Mapping uncertainty is 46.656 ms. The delay occurs
after the application slot call returns and before the PC captures the data.
These observations cannot distinguish Pico TCP/Wi-Fi buffering, the access
point/network path, and the PC's receive path. They do not establish which
component caused the delay, or show that a successful write reached the radio.

### Next isolation test: change the broker PC's network path

Do not treat another identical wireless retry as a diagnosis. Keep the current
firmware, D2 / m16-stress / 420 s profile and timing limits, and change one
network-path variable if a cable and router port are available:

1. Connect the broker PC to the same lab router/AP using its physical Ethernet
   adapter. Adapter inspection found **Realtek PCIe GbE Family Controller**
   disconnected and **Intel Wi-Fi 6 AX203** active. **Ethernet 2** is a VirtualBox
   host-only adapter and is not the physical Ethernet path.
2. Ensure the broker endpoint on Ethernet matches the PC client configuration,
   Pico configuration and certificate SAN. Retain the provisioned broker address
   on the wired interface if possible; a different address may require the
   [M03 provisioning procedure](M03-pi.md). Keep TLS identity verification enabled.
   Avoid simultaneously assigning the same address to active Wi-Fi and Ethernet.
3. Use the wired path for the broker PC, with its Wi-Fi disconnected for this
   comparison. In the GUI's **Capture setup**, choose the physical **Ethernet**
   interface and actual endpoints. Keep the Pico on the same lab Wi-Fi/AP.
4. Collect and audit the new run using the normal combined acceptance command.
   Compare the sender call, packet and receipt offsets. Keep failed and passing
   recordings; one passing run alone does not establish a general cause or
   long-term reliability.

This changes the PC wireless receive leg while retaining the Pico-side wireless
leg. If Ethernet is unavailable, an AP-side capture or another independently
observed network endpoint is needed to isolate the remaining transport delay.
If the delayed packets persist with a wired PC, investigation must continue on
the remaining Pico/AP/path components. Full M16 sign-off remains open.

### Wireless-only isolation work (2026-12-28)

Ethernet is unavailable for the current bench. Re-reading the probe-enabled
capture splits the two late groups at the first and last observed TCP data
packet (all times in seconds relative to the logged publication slot):

| Sequence | First packet | Last packet | Group span | Receipt after last packet |
|---|---:|---:|---:|---:|
| 43 | 1.304636 | 1.347705 | 0.043070 | 0.000649 |
| 45 | 1.545586 | 1.593634 | 0.048047 | 0.000960 |

The first observed packet is already late. The roughly 40-50 ms separation
within a group and sub-millisecond subscriber processing after its last packet
do not account for the dominant delay. These are nearest-slot metadata groups,
not decrypted MQTT record boundaries; the observation does not identify which
Pico/AP/PC component held the first packet. The stress audit now emits this
breakdown as `transport_diagnostics` without changing acceptance criteria.
The original historical report remains separate; the rerun audit is private at
`data/m16_transport_diagnosis_20261228.json` and still fails the original limits.

The PC's Intel AX203 currently advertises Auto SMPS, medium roaming and enabled
packet coalescing. A controlled trial changes **only Auto SMPS to No SMPS**.
[Intel's adapter reference](https://www.intel.com/content/www/us/en/support/articles/000005585/wireless/intel-wireless-products.html)
documents that No SMPS keeps all antennas active and may work around some AP
compatibility problems. It is a hypothesis, not a proven explanation here.
Roaming, coalescing, Pico firmware behavior, topic, QoS, TLS verification and
the 0.5 s audit limits remain unchanged during this comparison.

The prepared command, run from an **administrator PowerShell**, is:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File pc/test_m16_wifi.ps1 `
  -ReferenceRun data/experiments/20261227T233034_220353Z
```

This briefly restarts Wi-Fi, saves the original setting under
`data/m16-network-trials/`, runs the existing physical stress protocol, and
restores the original setting in `finally`. If stress passes, it also collects
a healthy scheduled run with the same deployed sources before restoring.
Each new run links the trial record in `network-trial.json`. A normal unelevated
shell cannot apply this driver property, even outside the execution sandbox.
The script does not claim a timing fix based on a successful property change.
If the process or machine is forcibly terminated, use the saved property's
`original_registry_value` to restore it with administrator privileges.

PowerShell property updates and their default adapter restart follow
[Microsoft's documented API](https://learn.microsoft.com/en-us/powershell/module/netadapter/set-netadapteradvancedproperty).
Fake-adapter runtime tests cover successful restoration, failed-stress
restoration and permission-denied application without needless restore writes.
The live trial and its acceptance outcome are recorded separately below.

#### First No SMPS stress result

The physical run `20261228T083534_165215Z`, session `bd0545c484aaad63`,
passes the fresh stress audit with no errors. All **47/47** successful publishes
arrived, including all **20** surviving alarms; **six** oldest-event drops are
accounted for by queue overflow. Maximum receipt offset is **74.699 ms**, and
the capture has **zero off-slot data packets**. Minimum sampled heap is
**22,416 bytes** and clock uncertainty is **45.438 ms** (rounded up).
The full burst, queue bound, overflow, broker recovery, missed-slot recovery,
receipt/wire timing and configuration-restoration checks pass. Real sensor
readings continued during the scheduled simulated alarm workload.

This compares a single successful No SMPS recording with the earlier failed
Auto SMPS recordings; it supports the tested configuration without proving that
SMPS caused the earlier delays. The matching healthy run is collected under
the same temporary driver setting before the original Auto SMPS is restored.
The private trial record is
`data/m16-network-trials/20261228T083524_6669500Z.json`.

#### Accepted healthy/stress pair

The matching physical healthy run `20261228T084341_786568Z`, session
`f56f1ef6e6eabe12`, also passes. It delivered **131/131** messages in **131**
slots, including all **30** activation/clearing alarms, with **20.093 ms**
maximum offset from the receipt slot grid and **zero** off-slot captured data
packets. Maximum alarm onset-to-receipt latency is **5.030 s** (rounded up),
within the established 5.5 s bound; minimum sampled heap is **22,048 bytes**.
M10 and M11 pass, with verified TLS 1.3 and configuration restoration.
These are real board/sensor/network runs with scheduled simulated alarm inputs;
LED commands are logged without an independent visual LED observation.

The [combined acceptance](../results/m16_acceptance.json) passes with
`ok: true` and `milestone_complete: true`. It checks capture/metadata hashes and
matching hashes for all nine deployed application files. The
[timing-resolution summary](../results/m16_timing_resolution.json) links the
tested driver setting, measured costs and evidence hashes. The administrator
wrapper verified restoration to **Auto SMPS** at 08:55:32 UTC. This was a
temporary comparison, not a persistent change to the user's Wi-Fi settings.

Reproduce the combined check from the repository root:

```powershell
.venv\Scripts\python.exe pc/check_m16_acceptance.py `
  --healthy-run data/experiments/20261228T084341_786568Z `
  --stress-run data/experiments/20261228T083534_165215Z `
  --output data/m16-acceptance-recheck.json
```

For new physical collection, use the administrator comparison wrapper above so
the tested setting applies throughout both runs and is restored afterward.
The ordinary GUI does not change Windows adapter settings. A new GUI run under
Auto SMPS is not a reproduction of the accepted No SMPS configuration.
This acceptance does not establish a universal network-latency guarantee,
long-term reliability, or a uniquely identified transport fault.

![Accepted No SMPS stress timing with unchanged 500 ms limits](../results/figures/m16-stress-timing/20261228T083534_165215Z-timing.png)

[Vector PDF](../results/figures/m16-stress-timing/20261228T083534_165215Z-timing.pdf).
Unlike the earlier failed figures, every measured receipt and matched data
packet is within the existing timing bounds in this configuration.

Final software validation: **334 tests, OK, 13 opt-in skips**, including
transport-boundary calculations, rollback behavior, comparison-runner failure
handling and scheduler/network source-hash mismatch rejection. Private output:
`data/m16-final-host-tests.log`. Python compilation, PowerShell syntax parsing
and whitespace checks also pass. No firmware algorithm was changed for the
No SMPS trial.

### A. Collect the stress recording through the GUI

1. Connect the provisioned Pico/BMP280. Close Thonny and other serial monitors.
   Finish previous experiments and stop any separately started broker using this
   listener; the stress run must own the broker it will stop and restart.
2. Close and relaunch `run_experiments.cmd` to load the updated host code, then set:

   | GUI control | Required setting |
   |---|---|
   | Workload | `m16-stress` |
   | Defense | `D2` |
   | Duration (s) | `420` (analysis; 440 s schedule, about 442 s recording) |
   | Replay schedule | Empty |
   | Upload current Pico application sources | Checked |
   | Start a local broker | Checked |
   | Capture Pico/broker packets | Checked |
   | Alarm ON/OFF | Same valid thresholds as the healthy run; e.g. 22.5/22.0 degrees C |

   Seed and Episodes are ignored in this fixed profile. The generated inputs
   are ON + 1 C and OFF - 1 C; both must fit the provisioned sensor bounds.
3. Keep the working Mosquitto executable, broker configuration and PC client
   configuration. In **Capture setup**, select the actual network interface
   (normally Wi-Fi), current Pico/broker IPv4 addresses and configured TLS port.
4. Click **Start experiment**. No heating or manual broker intervention is needed.
   Keep the board connected and wait about eight minutes plus setup. The runner
   preserves board credentials/CA, uses a fresh hardware boot and restores the
   exact original configuration at the end. **Stop and restore** retains partial
   evidence and cleans up; a partial run cannot pass acceptance.
5. Wait for the final **M16 stress audit** result and configuration restoration.
   Click **Open log folder** and record the new run path. Require `ok: true` in
   `m16-stress-summary.json` (also shown in `summary.json`) and
   `M09 restored_config=true led_commanded=off` in `device.log`.

| Workload elapsed time | Automatic action / expected evidence |
|---|---|
| 21-54 s | Twelve alternating input steps, 3 s apart; shared filter/LED logic generates a burst faster than the 5 s publisher can drain it |
| At about 94 s | An explicitly logged 2000 ms loop stall; a due slot is missed/logged rather than sent late or caught up in a burst |
| About 115 s | The GUI terminates only its owned broker; publish failure and disconnected slots must be logged |
| 132-288 s | Fourteen further alternating input steps, 12 s apart, while offline; queue reaches eight and drops its oldest events with IDs |
| About 305 s | Broker restarted with the same configuration; PC subscriber and Pico reconnect |
| Remaining time | Surviving alarms drain FIFO, one per slot, followed by at least ten successful slots with an empty queue |

Times are planned device-relative times, not guarantees of wall-clock delivery.
The checker verifies actual filter transitions and broker actions; it rejects a
run that fails to exercise the required behavior. LED commands are logged, and
the physical LED should follow the simulated input, but no visual observation
is inferred from those logs.

### B. Audit the recording and combine the evidence

In PowerShell at the repository root, replace the stress path with the new GUI
folder (do not use the normal recording as the stress run):

```powershell
$m16Healthy = 'data/experiments/20261227T204927_167274Z'
$m16Stress = 'data/experiments/REPLACE_WITH_NEW_STRESS_RUN'
.\.venv\Scripts\python.exe pc/check_m16_stress.py --run $m16Stress
.\.venv\Scripts\python.exe pc/check_m16_acceptance.py --healthy-run $m16Healthy --stress-run $m16Stress --output results/m16_acceptance.json
$LASTEXITCODE
```

Require exit code **0**, `ok: true` and `milestone_complete: true` in the combined
report. Both audits are recomputed; a pre-existing green summary is not enough.
Review the report and retain both raw bundles before checking the remaining M16
boxes in `implementation_milestones.md` and changing this document's status.
The tools never change milestone markdown automatically.

After the stress audit passes, generate its queue/recovery proof figure:

```powershell
.\.venv\Scripts\python.exe pc/plot_m16_stress.py --run $m16Stress
```

This rechecks the recording before writing
`results/figures/m16-stress/stress-recovery.png` and its vector PDF. Keep the
normal-run figures above alongside the stress figure in the completion evidence.

For timing diagnostics even when a structurally complete stress recording fails,
run the following. The generated PNG/PDF retain the actual FAILED/PASSED status
and do not change acceptance:

```powershell
.\.venv\Scripts\python.exe pc/plot_m16_stress_timing.py --run $m16Stress
```

The stress audit requires each actual event to be delivered FIFO or dropped as
the oldest of exactly eight queued alarms. It rejects missing surviving alarms,
duplicate/reordered receipts, unlogged losses, an undrained queue, extra publishes,
off-grid data between publications, missing recovery coverage, exhausted sampled
heap, incomplete captures and configuration-restoration failure. At QoS 0,
telemetry that the Pico reported sent may be lost around broker shutdown; the
report identifies those sequences and allows them only within the narrow
broker-stop detection window. Alarm loss is not accepted.

Normal M10/M11 acceptance is unchanged and is not used to approve the fault run.
`pcaps/m16-stress-quality.json` independently audits the original PCAP. Only
payload-free SYN/RST refusals or SYN-only attempts wholly inside the confirmed
broker outage may lack a TLS handshake. Each SYN-only flow must match a unique
logged `ETIMEDOUT` slot, with a measured 4.5-6 s attempt-to-next-sample duration;
packet times must fit that attempt's clock-aligned window. No data-bearing
incomplete TLS flow is exempted. Both initial and recovered data-bearing
connections must have complete TLS 1.3 evidence. Readiness, normal capture closure, zero drops,
no truncation and explained TCP byte continuity are still required. The private
seven-column `events_private/m16-packets.csv` is not released as a B0 dataset.
Clock mapping reuses the established mapper with predetermined healthy marker
windows (before 90 s and after 360 s for v2; after 280 s for v1), reporting all excluded fault-window
markers and retaining the 0.5 s uncertainty bound.

`pc/check_m16.py --device-log` remains a limited diagnostic, not completion
acceptance. `pc/check_m09.py` expects B0 timing; `pc/build_dataset.py` rejects D2.
Tick rollover and arbitrary timeout durations remain host-test coverage; the
failed v1 run measured the configured 5 s connect timeouts specifically. Sampled heap does not
measure transient allocation peaks or long-term reliability.

## For M17

Add `D3` to `IMPLEMENTED_MODES` in `pico/defense.py` and to `DEFENSE_MODES` in
`pc/run_m09.py`. The slots already work for D3. Reject a padding target that is too
small at startup: an alarm that can never be encoded would block the queue.

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_m16*.py" -v
```

Stress fixtures run the actual loop, filter, publisher and workload with wrapping
simulated clocks and a synthetic broker outage. These are host tests, not the
physical stress acceptance recording. The v1 regression reproduces the six
missing step IDs from the failed physical run with 5018 ms reconnect blocking;
v2 retains all 26 transitions and overflow under immediate, 5000 ms and 5018 ms
failures. The full host suite ran 324 tests successfully (13 optional skips),
including a regression that retains receipt and packet timing failures while
reporting the independently successful stress handling checks. New runtime
tests cover low-heap publication with idle collection, slow-collection slot
skipping, tick-wrap/headroom guards and sender-probe reconciliation.
Subscriber reconnection uses the installed
Paho 2.2.0 `Client.reconnect_delay_set(min_delay=1, max_delay=2)` API for this
profile, checked against its installed source and the
[official Paho reference](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html#paho.mqtt.client.Client.reconnect_delay_set).
Normal subscriber backoff retains the library's 120 s maximum.

# M15 — D1 payload padding

**Source:** [M15 in the milestone tracker](implementation_milestones.md) and
[implementation plan](iot_inference_defense_implementation_plan.md) (§6 D1,
padding implementation note).

**Status:** Milestone complete on host-verified encoding and subscriber parsing.
No new Pico capture is claimed here; wire-length comparison uses published B0
measurements from M07/M14.

## Behavior

| Mode | Application payload | Publication timing |
|---|---|---|
| B0 (default) | Natural JSON length | Unchanged: periodic telemetry + immediate alarm publishes |
| D1 | Exact `PADDING_TARGET_BYTES` via a trailing `pad` string field | Same B0 schedule |

Overflow policy: if the empty-pad encoding already exceeds the target, the
publish fails closed and logs the error. Raise the shared target for all padded
modes instead of truncating.

## Target selection

Measured B0 MQTT application payloads on the physical runs were **175–185 B**
(telemetry) and **241–247 B** (alarms). The previous example default of 160 B
was too small. M15 sets:

`PADDING_TARGET_BYTES = 320`

That fits the longest observed alarm class plus pad-field overhead and float/id
headroom. Config lives in `pico/config.example.py`; set `DEFENSE_MODE = "D1"`
on the device to enable padding.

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

Aggregate host evidence: [results/m15_summary.json](../results/m15_summary.json).

## Heap

Each D1 publish allocates one UTF-8 buffer of exactly the padding target.
Existing `free_heap_bytes` sample/diag lines remain the on-device check. Host
tests verify encoding and overflow handling only; they do not claim a new
physical heap margin.

## Reproduce

```bash
python3 pc/check_m15.py
python3 -m unittest tests.test_defense tests.test_telemetry \
  tests.test_subscribe_telemetry tests.test_main -v
```

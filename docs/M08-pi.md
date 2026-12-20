# M08 - Subscriber and device diagnostics

Status: **M08 acceptance passed on a physical Pico W on 2026-12-20.**
The host tests, live subscriber checks, and controlled broker outage are recorded below.

## Physical Pico run (2026-12-20)

- Branch/revision: `feature/M08`, `801d9b9`; Pico W on COM8, MicroPython 1.29.0.
- Backed up existing board files, then deployed eight application/configuration
  files with matching host/device SHA-256 hashes. Credentials were recovered
  from the previously validated local M05 configuration and remain gitignored.
- Real BMP280 sampling: every 1000 ms; telemetry: every 5000 ms, QoS 0,
  authenticated MQTT over verified TLS. No synthetic sensor readings were used.
- Session: `ae701ea707f8bc52`. After a minute of successful receipts, stopped
  Mosquitto for 20 seconds, restarted it, and recorded another 65 seconds.
- **30 attempted, 27 received, three failed on device (`seq` 13, 14, 15).**
  Reconciliation found no silent losses, unexpected receipts, or duplicates;
  `all_messages_accounted_for=True`.
- Device logs show `connection=lost`, two failed reconnect attempts, then
  `reconnect=ok reconnect_count=1`. Subscriber disconnect/reconnect events
  match the outage. Subsequent telemetry arrived in the same device session.
- Saved 30 serial-only diagnostic lines with heap bytes, zero queued events,
  reconnect count, connection state and LED state. No sensor errors were logged.
  Minimum sampled diagnostic free heap was 8192 bytes; this short run does not
  establish the M09 long-run memory/stability gate.
- A separate live malformed-input control produced a timestamped `valid:false`
  receipt with an error and payload length, without persisting the payload.
- The outage run used a host-set UTC RTC. Afterward, verified NTP on the Pico,
  deployed `TIME_SOURCE = 'ntp'`, matched the final configuration hash, and
  verified a fresh application start synchronized via NTP and delivered telemetry.
- Host suite: 85 passed, four opt-in skips. Separately enabled the three live
  TLS/MQTT broker integration tests: all passed.

Private evidence (local and gitignored):
[summary](../data/m08_validation_20261220/summary.json),
[device serial log](../data/m08_validation_20261220/device.log),
[receipt log](../data/m08_validation_20261220/receipts.jsonl),
[reconciliation](../data/m08_validation_20261220/reconciliation.txt),
[outage timeline](../data/m08_validation_20261220/timeline.json),
[final NTP boot](../data/m08_validation_20261220/final-boot.log), and
[malformed-input/final boot receipts](../data/m08_validation_20261220/final-control-receipts.jsonl).
The same directory contains deployment hashes, the local validation scripts,
and private configuration/board backups; do not commit the raw bundle.

Firmware and provisioned configuration remain on the board. Test broker,
subscriber and device capture processes were stopped; the LED was commanded off.
Watchdog remains disabled in the persistent configuration (`WATCHDOG_MS = None`).
Subsequent checks enabled an 8000 ms watchdog temporarily and verified physical
watchdog reset and Wi-Fi association recovery; see the
[recovery procedure and evidence](M08-recovery.md). M07's separate alarm-delivery
acceptance subsequently passed; see the [accepted M07 run](M07-pi.md).
These individual checks do not complete M09 or Gate 1.

## What M08 adds (simple version)

| Part | File | What it does |
|---|---|---|
| Receipt log | `pc/subscribe_telemetry.py` | Writes one JSON line per message to `data/m08/receipts-<UTC>.jsonl` (or the path given with `--log`). Each line records the receive time, `session_id`, `seq`, `kind` and `event_id`. A malformed message is logged as `valid:false` with its error, and its payload is never stored. Subscriber connects and disconnects are logged too. Each line is flushed as soon as it is written. |
| Reconnect | `pico/telemetry.py`, `pico/main.py` | When a publish fails, the publisher closes the socket and prints `M08 connection=lost`. At the next publish slot it makes **one** reconnect attempt (`M08 reconnect=ok/failed`), with a 5 s connect timeout. If Wi-Fi is down, it starts a non-blocking rejoin instead. If the broker is down at boot, the Pico starts disconnected and keeps trying. Sequence numbers are still used up while it is offline, so the gaps show up later. To turn this on, set `RECONNECT_ENABLED = True`. |
| Device diagnostics | `pico/sensor_loop.py` | Prints `M08 diag session_id= pico_ticks_ms= free_heap_bytes= queued_events=0 reconnect_count= connected= led_state=` at each publish slot. These lines exist only on the device serial log. They are never published, so they can't leak into attacker features. `queued_events` is always 0 because nothing is queued. |
| Watchdog | `pico/sensor_loop.py` | With `WATCHDOG_MS = 8000`, the loop starts `machine.WDT` and feeds it every sample and before each publish. If the loop hangs, the board resets. Off by default (`None`). |
| Reconcile | `pc/reconcile_m08.py` | Compares the device serial log with the receipt log, per session. |

Reconcile categories:

- `received`: the message arrived.
- `failed_on_device`: the Pico knows this one wasn't sent.
- `lost_after_send`: `publish()` returned, but the message never arrived. This is a silent QoS 0 loss.
- `unexpected`: the message arrived, but there is no matching device line.
- `duplicates`: the same message arrived more than once.

The device and subscriber connection events are printed underneath, to explain the gaps.

## Simulated outage on the Mac (2026-12-17)

**Setup:**

- Practice broker: `broker/local/practice.conf`, on 127.0.0.1:8883.
- Pico side: MicroPython 1.29 Unix port running the real `pico/telemetry.py` and `pico/mqtt_tls.py`, with fake readings published every 1 s.
- Outage: the broker was stopped after about 4 s and restarted 4 s later.

**Result** (`data/m08/sim-device.log`, `data/m08/sim-receipts.jsonl`):

```
session=... attempted=14 received=7 failed_on_device=[6, 7, 8] lost_after_send=[5, 9, 10, 11] ...
device_event: M08 connection=lost
device_event: M08 reconnect=failed error=[Errno 61] ECONNREFUSED   (x2)
device_event: M08 reconnect=ok reconnect_count=1
subscriber_event: subscriber_disconnect / subscriber_connect (about 7 s apart)
```

**How to read it:**

- **seq 5:** `publish()` returned, but the broker was already gone. TCP accepts the write and only fails on the next one, so this is the silent loss.
- **seq 6 to 8:** failed on the device; the reconnect was refused while the broker was down.
- **seq 9 to 11:** the Pico had already reconnected, but the PC subscriber had not. Paho reconnects with a back-off, so the broker had nobody to deliver to.
- **seq 12 and 13:** delivered normally again.

So every missing message is explained by a logged connection event. This is the M08 "done when" condition, met **in simulation only**.

## Reproduce the hardware run

1. Add `RECONNECT_ENABLED = True` to the Pico `config.py`. Optionally add `WATCHDOG_MS = 8000`.
2. Copy `main.py`, `telemetry.py` and `sensor_loop.py` to the board.
3. On the PC, start the subscriber: `python -u pc/subscribe_telemetry.py`. Note the `M08 receipt_log=` path it prints.
4. Start the Pico and save its serial output to `data/m08/device.log`, for example from the Thonny shell or with `mpremote`.
5. After about 1 minute, stop Mosquitto on the broker PC for about 20 s, then start it again.
6. Let it run another minute, then stop both.
7. Run `python pc/reconcile_m08.py --device data/m08/device.log --receipts <receipt log>`.
8. Check that every missing `seq` is explained by a `connection=lost` / `reconnect=` line or a subscriber disconnect.

**Additional recovery checks:** the [watchdog and Wi-Fi procedure](M08-recovery.md)
provides runnable physical checks, cleanup instructions, and the 2026-12-20
results. Association recovery passed with the 8000 ms watchdog active, and
deliberate starvation produced a confirmed RP2040 watchdog reset followed by
fresh-session delivery. Router power loss, extended outages, and worst-case
TLS/rejoin timing margins are not established by these short checks.

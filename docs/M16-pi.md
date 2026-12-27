# M16 — D2 fixed-rate sending

Status: **in progress.** The code, host tests and a loopback simulation are done.
No Pico run in D2 exists yet, so the milestone is not signed off.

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

## Simulation evidence (not hardware)

On 2026-12-27 the Pico modules ran on the MicroPython Unix port against a loopback
Mosquitto broker over verified TLS, with 0.2 s samples and 1 s slots:

| Run | Result |
|---|---|
| B0, 12 alarms | 31 messages; alarms visible as extra messages between the regular ones |
| D2, same input | 20 messages in 20 slots, each within 2 ms of its slot; all 12 alarms received |
| D2 with the broker stopped for 3 s | All 12 alarms received in order; sending resumed on the slot grid |

Alarm slots carried 363-366 TCP payload bytes and telemetry slots 303-304, so size
still reveals alarms. Pico timing, memory and packets must be measured on the board.

## Pico run (pending)

1. In the experiment GUI choose workload `scheduled` and **Defense** `D2`, enable
   packet capture, and keep "Upload current Pico application sources" checked.
   The runner sets the mode for this run, records it as `defense_mode` in `manifest.json`, and
   restores the board configuration afterwards.
2. Check the run. It fails without an accepted packet capture. It exits with
   0 only if `ok` is true, and saves `m16-summary.json` in the run folder:

   ```powershell
   .venv/Scripts/python.exe pc/check_m16.py --run data/experiments/<run folder>
   ```

3. For bursts and recovery, set `DEFENSE_MODE = "D2"` on the board, save its serial
   output and a packet capture while you toggle the alarm quickly and stop and restart
   the broker. Keep both as evidence, then check the log. This command cannot check
   the capture, so compare the two by hand. The M10 audit does not accept runs with a reconnect.

   ```powershell
   .venv/Scripts/python.exe pc/check_m16.py --device-log <saved log>
   ```

`pc/check_m09.py` expects B0 timing, so do not use it for D2 runs. `pc/build_dataset.py`
rejects D1 and D2 runs, because its datasets are the B0 baseline.

## For M17

Add `D3` to `IMPLEMENTED_MODES` in `pico/defense.py` and to `DEFENSE_MODES` in
`pc/run_m09.py`. The slots already work for D3. Reject a padding target that is too
small at startup: an alarm that can never be encoded would block the queue.

## Tests

`python -m unittest discover -s tests -p "test_m16.py" -v`

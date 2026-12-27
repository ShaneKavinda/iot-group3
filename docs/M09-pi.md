# M09 - Stable application run

Status: **Complete; Gate 1 passed.** Owner: Codex, with Shane observing the
physical sensor and LED. Accepted session: `5b2fc19f364e41ca`.

## Accepted GUI run

Evidence: `data/experiments/20261224T124825_253556Z/` and its
[passing audit](../data/experiments/20261224T124825_253556Z/summary.json).
The saved real BMP280 run has 602 valid samples spanning 601.001 s and all
130 attempted messages received: 120 telemetry and ten alarms covering five
activation/clearing cycles. Subscriber states and event IDs match device
transitions. Shane subsequently confirmed the physical LED observation in chat;
the statement is saved against this session in `led-observation.json`.
Completion and hash-verified configuration restoration are recorded. No message
loss, duplicates, sensor errors, reset, or reconnect was detected. Minimum sampled
free heap was 352 bytes and recovered; this remains a headroom limitation.

The audit's earlier 121-message / 600 s receipt-span requirement counted an extra
publication interval. A 600 s run publishes at t=5,...,600 s: 120 receipts spanning
595 s. The corrected audit requires at least 600 s of continuous sensor samples,
120 telemetry receipts, matching healthy diagnostics, and at least 592.5 s of
receipt span (2.5 s endpoint tolerance), while retaining independent receipt-gap
and complete ID reconciliation checks. This run's receipt span is 594.99354 s.
The new boundary regression and existing M09 tests pass. Prior captures below
remain historical rejected attempts; no new physical capture was needed.

## Reproduce the capture

Use the provisioned Pico W/BMP280, MicroPython 1.29.0 TLS 1.3 build, trusted CA,
Wi-Fi/MQTT credentials, and authenticated broker from M05/M08. Deploy the current
seven application sources in `pico/` first. The runner verifies their hashes
against the board before changing thresholds. Require 1000 ms sampling,
5000 ms publication, QoS 0, publication/reconnect enabled,
`WIFI_POWER_SAVE = False` (the default), and persistent `WATCHDOG_MS = None`.
M08's independent watchdog/recovery checks remain separate.

Start the provisioned broker from the repository root:

```powershell
& 'C:\Program Files\mosquitto\mosquitto.exe' -c broker/mosquitto.local.conf
```

For a long bench run, set `log_dest file` in the ignored broker configuration
to an absolute path under `data/`, rather than retaining verbose output in a
tool terminal. For example, on this workstation:

```text
log_dest file C:/Users/shane/Documents/IoT/group_project/iot-group3/data/m09-broker.log
```

The following runner uses the fresh-boot capture procedure exercised on this
bench. In another terminal, with COM8 available:

```powershell
$m09Output = 'data/m09-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
.\.venv\Scripts\python.exe pc/run_m09.py --port COM8 --output $m09Output --on-c 22.5 --off-c 22.0
```

Choose thresholds above the room temperature and within the provisioned sensor
bounds. After sampling starts, gently warm the real sensor until the LED turns
ON, then release it to cool until OFF. Do not change thresholds during a run.
The default sample span is 632 seconds; the receiver stays alive another
15 seconds to drain in-flight messages. The runner stops between publication
slots, restores the exact backed-up `config.py` with hash verification, and
commands the LED OFF. It does not stop the external broker. If configuration
restoration fails, retain `config.before.private.py` and restore it before
another run. Close other serial monitors before using the port.

After the physical observer confirms ON followed by OFF, save
`led-observation.json` in that run directory. Use the actual session ID from
`device.log`/`receipts.jsonl`; record who observed it and their statement:

```json
{
  "session_id": "REPLACE_WITH_ACTUAL_SESSION_ID",
  "observer": "REPLACE_WITH_OBSERVER_NAME",
  "led_on": true,
  "led_off_after_on": true,
  "statement": "REPLACE_WITH_ACTUAL_OBSERVATION"
}
```

Those booleans are evidence supplied by an observer, never inferred from the
device's LED command. Then audit the run:

```powershell
.\.venv\Scripts\python.exe pc/check_m09.py --output $m09Output
```

Exit code 0 and `summary.json` with `"ok": true` require a single continuous
device session, at least 600 seconds of continuous sensor samples with at least
120 periodic receipts spanning at least 592.5 seconds, matching publication/receipt
IDs, no losses/duplicates/errors,
healthy diagnostics, activation/clearing with matching subscriber alarm states,
and the independent LED observation. The audit rejects sample gaps above
2.5 seconds and receiver telemetry gaps above 7.5 seconds for this 1 s/5 s setup.
These are conservative stability checks, not calibrated network latency.
USB re-enumeration can lose the very first boot line; continuous sample times,
one publisher startup, and a single device/receiver session must still be present.

## Startup limitation discovered during M09

Repeated TLS sessions separated by MicroPython soft resets produced startup
failures, including `NotImplementedError: opcode` and a publisher method lookup
failure. The sensor-only control passed. These attempts are retained privately
under `data/m09_validation_20261224/` and are excluded from acceptance.
A fresh hardware boot starts the ordinary application without the intervening
soft reset; this is the procedure used for the stability capture.

The exact firmware lifecycle cause has not been established. A pre-connection
garbage-collection experiment did not fix the issue and was reverted. No TLS
verification, protocol policy, or cryptographic algorithm was changed. Do not
describe arbitrary repeated soft-reset TLS runs as validated. The runner always
uses a fresh hardware boot after setup; broader soft-reset support remains a
firmware follow-up.

## Transport changes

The installed `umqtt.simple` 1.7.0 publisher ignores the result of its socket
writes. `telemetry.CheckedWrites` now checks every frame write while preserving
the upstream MQTT implementation. A missing/short byte count raises an error,
closes that connection through M08's existing handler, and is logged as a failed
attempt; the replacement socket is checked after reconnect too. This prevents a
partial frame from being reported as a successful publication. It does not turn
QoS 0 into acknowledged delivery. The host tests exercise incomplete writes,
size-limited writes, stream delegation, and reconnect with a new socket.

The Wi-Fi helper now defaults `WIFI_POWER_SAVE = False`, selecting the supported
`WLAN.PM_NONE` setting after activation, including radio reactivation during
reconnect. Set the flag true to retain the driver's power-management setting.
The M09 bench uses disabled Wi-Fi power management; no energy claim is made.
These APIs were checked against the installed 1.29.0 firmware/source and the
official [WLAN power-management documentation](https://docs.micropython.org/en/v1.29.0/library/network.WLAN.html)
and [socket stream-write documentation](https://docs.micropython.org/en/v1.29.0/library/socket.html).
The local firmware's `py/stream.c` also confirms `None` for a would-block write.

## Physical evidence

The first normal-boot capture, session `961656bca3661746`, is rejected. It spanned
651 seconds but had only 442 samples, a 41-second maximum sampling gap, and
70 receipts for 92 attempted messages. The saved
[rejected-run audit](../data/m09_validation_20261224/normal-boot/summary.json)
retains the losses and timing gaps. No physical alarm was exercised. The broker
was stopped after the delivery stall was observed, then restarted with file
logging; this is a recorded bench change, not a proven diagnosis of the stall.

A second capture, session `1fe2739d29627c95`, also lost receipts with file logging
enabled. An independent PC TLS/MQTT exchange passed while Pico delivery stalled,
so file logging alone did not resolve the problem. That interrupted attempt is
retained under `file-logging-rejected/`; the user confirmed LED ON, but no real
clearing was accepted before cleanup commanded the LED OFF.

A fresh capture with checked writes and disabled Wi-Fi power management is saved
under `transport-verified/`, session `537996928c9705b1`. Both transport conditions
changed together; this comparison does not isolate a single root cause. Raw logs
and configuration backups remain gitignored under `data/m09_validation_20261224/`.

## Saved-evidence audit, 2026-12-24

Running `pc/check_m09.py` against `transport-verified/` returned exit code 1 and
wrote the [audit summary](../data/m09_validation_20261224/transport-verified/summary.json)
with `ok: false`. The collected evidence supports partial acceptance:

| Check | Recorded evidence | Result |
|---|---|---|
| Real sensor sampling | 604 valid BMP280 samples spanning 602.999 s; maximum gap 1.009 s | Pass |
| Periodic subscriber delivery | 120 telemetry receipts spanning 594.987315 s; maximum gap 5.025954 s | Fail: below 600 s and 121 receipts |
| Message reconciliation | All 124 attempts received: 120 telemetry and four alarms; no failed, missing, duplicate, or unexpected IDs | Pass for saved portion |
| Alarm and LED | Activation/clearing at 32.011/99.011 s and 343.011/447.011 s; matching subscriber states/event IDs; saved observer confirms ON then OFF | Pass |
| Connection diagnostics | 120 records; connected, queue empty, reconnect count zero throughout | Fail: fewer than 121 records |
| Completion and restoration | Log ends at elapsed 603.011 s; neither `M09 capture_complete=true` nor `M09 restored_config=true` is present | Fail: completion/restoration unverified |

The saved environment records required certificate verification, matching broker
hostname, and NTP clock setup; the subscriber records verified TLS readiness.
One device session and one publisher startup are recorded, with no reset,
reconnect, sensor error, or runtime exception detected in the saved portion.
Sampled free heap ranges from 288 to 116320 bytes. It recovers in the log, but
the low minimum remains a memory-headroom observation, not proof of exhaustion
or a validated safety margin.

The manifest requests 632 seconds; that request does not establish that the
capture completed. The reason the saved evidence stops early is not established.
Do not infer restoration from the backup files or treat cleanup's LED OFF command
as a physical alarm-clearing observation. The separate observer record supports
the actual alarm check here.

At that historical review, M09 and Gate 1 remained incomplete. The later accepted
GUI run above supersedes this status. The recommendation then was to preserve
this attempt and collect a complete
bounded run with at least 600 seconds of received periodic telemetry, recorded
completion, and verified configuration restoration, then rerun the audit. The
current M09 audit/runner host checks pass all 16 tests; their synthetic fixtures
do not establish physical acceptance.

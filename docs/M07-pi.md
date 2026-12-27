# M07 Checklist — Baseline MQTT/TLS Publication

**Status: complete — physical alarm/telemetry acceptance passed on 2026-12-20.**

**Purpose:** Add the B0 periodic telemetry and immediate alarm-event publishes without changing M06 sampling, filtering, threshold, or LED behavior.

## Message contract

The Pico publishes UTF-8 JSON to the configured `MQTT_TOPIC` (default `iot/group3/sensor`) with QoS 0 and retain disabled. The M04 setup-test topic remains separate. `PUBLISH_MS` sets the first and subsequent periodic telemetry slots; the default is 5000 ms.

Every publication shares one increasing `seq` counter within a boot/run `session_id`:

| Field | Telemetry | Alarm event |
|---|---|---|
| `schema_version` | `1` | `1` |
| `device_id` | `MQTT_CLIENT_ID` | `MQTT_CLIENT_ID` |
| `session_id` | Random per run | Same run |
| `seq` | Increasing per attempted publish | Same sequence space |
| `kind` | `telemetry` | `alarm` |
| `temp_c`, `pressure_pa` | Latest valid processed readings | Readings at the alarm transition |
| `alarm` | Current alarm state | State after transition |
| `event_id`, `event_state` | Absent | Unique session-scoped ID; `active` or `cleared` |

Alarm messages are intentionally longer than telemetry because they include `event_id` and `event_state`. No synthetic `detail` field is added. This is the documented B0 workload shape, not a claim that real IoT alarms are inherently longer.

The device logs session/sequence/kind/event ID, topic, QoS and encoded payload length for each attempt. A returned QoS 0 `publish()` call is **not proof of broker delivery**; match received IDs in the PC subscriber output. On simultaneous alarm and periodic slots, the alarm is attempted first. Invalid readings are not published, missed periodic slots are skipped rather than replayed in a burst, and a publication error does not stop local sensor/LED processing. Reconnection and durable delivery are M08 work.

## Provision and run

1. Complete M05 device TLS provisioning. Keep the CA, credentials, and local configuration out of Git.
2. In the ignored Pico `config.py`, set the M06 sensor fields plus `PUBLISH_ENABLED = True`, `MQTT_HOST`, `MQTT_PORT`, `MQTT_CLIENT_ID`, `MQTT_USERNAME`, `MQTT_PASSWORD`, `MQTT_TOPIC`, `MQTT_QOS = 0`, `TLS_CA_FILE`, `TLS_SERVER_HOSTNAME`, `TLS_VERIFY_REQUIRED = True`, and `PUBLISH_MS`. `MQTT_HOST` must match the broker certificate SAN. Retain the M05-validated clock source and CA encoding.
3. Set the PC `mqtt` object in ignored `pc/config.local.json` to the same broker host/port, credentials, topic, QoS, and public CA file. Keep `verify_server_identity` true.
4. Install the pinned PC requirements in the selected Python environment. Start the receiver from the repository root:

   `python pc/subscribe_telemetry.py --config pc/config.local.json`

   Wait for `M07 subscriber_ready` before starting the Pico.
5. Deploy the current `pico/` firmware files and local config using the team's M02/M05 deployment procedure. Run `main.py` on the Pico W. Verify `M07 publisher=connected tls_peer_verified=true`, then compare device `publish_attempt` IDs with PC `received_at_utc` lines.
6. Demonstrate at least one real alarm activation and clearing. Confirm the PC sees a `telemetry` message on periodic slots and separate `alarm` messages with matching `active`/`cleared` state and event IDs. Confirm the LED behavior still follows M06.

The PC receiver uses CA validation and hostname checking; it prints decoded message details for the trusted local subscriber. These fields are still encrypted on the Pico-to-broker network flow. Do not feed subscriber output to the metadata-only attacker.

## Choose thresholds for the room

Run the configurable demo from the PC, with the provisioned board connected and
the broker/subscriber running as above:

```powershell
.\.venv\Scripts\python.exe pc/run_alarm_demo.py --ambient-offset-c 1.0 --hysteresis-c 0.5
```

Leave the BMP280 untouched during the five fresh calibration readings. If the
average is 21 C, this chooses **22 C ON / 21.5 C OFF**. Wait for normal sensor
samples, gently warm the sensor until LED ON, then release it to cool. Thresholds
are chosen once and stay fixed throughout the run; they do not track the warming
sensor. Let it return to room temperature before recalibrating.

For explicit thresholds instead:

```powershell
.\.venv\Scripts\python.exe pc/run_alarm_demo.py --on-c 23.5 --off-c 23.0
```

Both modes default to COM8 and 180 samples (about three minutes with 1000 ms
sampling, plus setup/calibration). Use `--port COM8` or `--samples 300` as needed.
Add `--local-only` for a sensor/LED demonstration with MQTT and the optional
broker-at-boot check disabled for that run. Without it, the normal configured
M07 publication behavior applies; this command does not verify subscriber receipt.
The PC streams the helper directly to the board using the installed `mpremote`.

These are **temporary RAM-only settings**. The runner restores the original
thresholds and LED OFF on completion and attempts a serial cleanup on Ctrl+C.
Saved `config.py` is unchanged. If cleanup cannot be confirmed, the command
reports failure; reconnect/reset the board to reload saved settings. Close Thonny
and other serial monitors before running the command.

OFF must be below ON, and both must fit the board's configured temperature range.
Ambient mode requires `ambient-offset-c > hysteresis-c > 0`, which puts the
clearing threshold above the measured room baseline so natural cooling can clear
the alarm. Invalid readings abort calibration instead of choosing thresholds.

For persistent startup defaults, edit the existing `ALARM_THRESHOLD_C` and
`ALARM_CLEAR_C` values in ignored `pico/config.py`, then deploy that private file:

```powershell
.\.venv\Scripts\mpremote.exe connect COM8 fs cp pico/config.py :config.py
```

Keep the provisioned file private. The demo command does not change those defaults.

Configuration-runner verification (2026-12-20): **88 host tests, 84 passed and four
opt-in skips**, including input validation, calibration failure, restoration after
exceptions, and interrupted-run cleanup. On the physical COM8 Pico, three-sample
`--local-only` checks applied manual 23.5/23.0 C settings and ambient-derived
22.554/22.054 C settings from an approximately 21.554 C baseline. Both restored
the saved 30/28 C defaults. Private logs and the
[hardware summary](../data/alarm_demo_20261220/summary.json) are in
`data/alarm_demo_20261220/`.
These short configuration checks did not repeat the physical alarm cycle or MQTT
delivery acceptance recorded below.

## Host tests and limits

Run `python -B -m unittest discover -s tests -v`. Host tests cover schema/ID generation, scheduling, event-before-periodic ordering, invalid readings, receiver parsing, and fail-soft startup. They do not prove Pico TLS behavior, broker delivery, heap margin, or physical LED state. The M09 ten-minute stability gate and M08 disconnect/reconnect acceptance remain separate.

## Branch review and host verification (2026-12-20)

Reviewed `feature/m07-baseline-publication` at `05a5908`, including the shared
schema/publisher, periodic and event-triggered scheduling, receiver validation,
and the added tests. The implementation uses one sequence space for telemetry
and alarms, consumes sequence numbers on failed publishes, generates distinct
session-scoped event IDs, and sends alarm changes before a coincident periodic
slot. Alarm payloads carry event fields in addition to the telemetry envelope.

The repository virtual environment ran **80 tests: 76 passed, four opt-in
simulation/live-broker tests skipped**. Syntax checks passed for the M07 entry
point, publisher, sensor loop, and subscriber. No production source changes were
needed for the review. Private host output is saved in
`data/m07_validation_20261220/host-tests.txt`.

The Pico's previously deployed M08 application was backed up before deploying
this branch's seven source files; every deployed file matched its host SHA-256
hash. The local provisioning and saved 30/28 degrees Celsius thresholds were
preserved. The physical run uses fixed RAM-only 27.5/27.0 degrees Celsius
thresholds, real BMP280 readings, and host-set trusted UTC for TLS date checks.
That preliminary run is retained under `data/m07_validation_20261220/`.
The accepted follow-up used lower fixed thresholds suited to the cold room,
as recorded below; no sensor readings were synthesized or replayed.

## Preliminary physical run: no alarm threshold crossing

Device: Pico W on COM8, MicroPython 1.29.0, real BMP280 at address `0x76`.
Session `03dc63a23bbbdd75` recorded 420 fresh samples over about seven minutes
(`elapsed_s` 0.010–419.011), with 1000 ms sampling, filter window 3, 5000 ms
periodic slots, topic `iot/group3/sensor`, QoS 0, and retain disabled.
The actual branch subscriber validated received messages over authenticated,
CA/hostname-verified TLS. A local observation wrapper saved complete validated
JSON messages without changing decoding or publication behavior.

- Logged 83 telemetry send attempts and 79 matching receipts, with no duplicates
  or unexpected sequence numbers. No device publish failure, invalid sensor
  reading, or sensor exception was logged.
- Tail sequence numbers **79–82 were not observed before capture stopped**.
  Returned QoS 0 publish calls are not delivery acknowledgments. The captured
  logs do not establish whether these were delayed or lost; this run is not
  accepted as complete delivery evidence.
- Temperature cooled from about 22.76 to 21.07 degrees Celsius. It did not
  cross the fixed 27.5-degree activation threshold, so no alarm messages or
  activation/clearing transitions were generated. No independent physical
  LED ON/OFF confirmation was obtained for this run.
- The bounded device run ended after 420 samples; broker/subscriber processes
  were stopped, the LED commanded OFF, and the saved 30/28-degree thresholds
  confirmed after clearing the RAM-only overrides. Current-branch M07 firmware
  remains deployed; the previous M08 files and private configuration are backed up.

Private evidence:
[partial summary](../data/m07_validation_20261220/partial-summary.json),
[device serial log](../data/m07_validation_20261220/device.log),
[validated receipt JSON](../data/m07_validation_20261220/receipts.jsonl),
[subscriber output](../data/m07_validation_20261220/subscriber.log),
[deployed hashes](../data/m07_validation_20261220/deployed-hashes.json), and
[host tests](../data/m07_validation_20261220/host-tests.txt).
The same ignored directory retains the bounded real-sensor runner, observation
wrapper, strict acceptance analyzer, source revision, and private board backups.
Do not commit the raw evidence or configuration files.

This preliminary capture alone did not meet M07's acceptance condition. A
60-sample delivery follow-up with a 15-second receiver drain also recorded only
five of 11 attempts; see `data/m07_periodic_20261220/summary.json`. A subsequent
startup timed out. PC TLS exchange, Pico TCP reachability and a fresh Pico
verified TLS/MQTT connection then passed. The underlying intermittent delivery
cause was not determined; these failed/incomplete runs remain preserved and must
not be described as complete delivery evidence. They reinforce the need for
M08 recovery and M09 long-run reliability checks.

## Accepted physical alarm/telemetry run (2026-12-20)

Branch/revision: `feature/m07-baseline-publication`, `05a5908`. Session:
`459109488641ded4`, Pico W/MicroPython 1.29.0 on COM8, real BMP280 readings,
1000 ms sampling, filter window 3, 5000 ms telemetry slots, authenticated verified
TLS, topic `iot/group3/sensor`, QoS 0, retain disabled.

The earlier 27.5 and 26.0-degree thresholds were not reached. The user reported
cold ambient conditions, so a **fresh run** used fixed RAM-only activation/clear
thresholds of **23.5/23.0 degrees Celsius** throughout. The user gently warmed
the physical sensor, then released it to cool. Saved defaults stayed 30/28.

- **13 attempts, 13 validated receipts:** sequence numbers 0–12, one session,
  no missing, duplicate or unexpected IDs; 11 telemetry messages plus two alarms.
- Alarm activation: `18.012 s`, processed temperature about `23.52 C`,
  `led_state=1`, sequence 3, event ID `459109488641ded4-e000001` (`active`).
- Alarm clearing: `41.012 s`, processed temperature about `22.98 C`,
  `led_state=0`, sequence 9, event ID `459109488641ded4-e000002` (`cleared`).
- Both alarm publish attempts occurred in the same logged sample as their
  threshold transition, between the ordinary periodic slots. Telemetry continued
  while the alarm was active and after clearing. Device-relative periodic slot
  lateness was at most about 11 ms; this is not calibrated end-to-end latency.
- Actual serialized payload sizes were 178–183 bytes for telemetry and 242/244
  bytes for activation/clearing alarms, consistent with the extra event fields.
- **The user independently confirmed “I observed LED ON and then OFF.”** The
  observation matches both device transition lines and received alarm states.
- Recorded 58 valid real samples over about 57 seconds, no sensor exceptions or
  reported publication failures. Minimum sampled free heap was 720 bytes before
  automatic collection recovered space; no long-run memory margin is claimed.

Accepted private evidence:
[summary](../data/m07_alarm_final_20261220/summary.json),
[device serial log](../data/m07_alarm_final_20261220/device.log),
[validated full-message receipts](../data/m07_alarm_final_20261220/receipts.jsonl),
[subscriber output](../data/m07_alarm_final_20261220/subscriber.log),
[LED observation](../data/m07_alarm_final_20261220/led-observation.json),
[deployed hashes](../data/m07_alarm_final_20261220/deployed-hashes.json), and
[host tests](../data/m07_alarm_final_20261220/host-tests.txt).
The [final manifest](../data/m07_alarm_final_20261220/manifest.json) records
post-run verification of all seven deployed source hashes, validation-script
hashes, unchanged production sources, and the saved 30/28-degree defaults.
The strict local analyzer checks IDs, schema validation, alarm states, actual
payload lengths, transition/publish sample alignment, telemetry slots, source
hashes, and the independent observation. Test runners and private configuration
backups remain ignored; share that evidence bundle separately if needed.

**M07's done condition is met by this accepted run.** Earlier delivery gaps,
short sampled heap minima and the need for a ten-minute stability demonstration
remain reliability follow-ups; this acceptance does not complete M09 or Gate 1.
That M07 hardware run predates this integration; the previously deployed M08
files were backed up to the private PC evidence directory before testing M07.
The current history integrates the M07 branch first, followed by M08 recovery.
The individual hardware evidence does not establish a combined ten-minute run.
At final cleanup the device was stopped at the REPL, its LED commanded OFF, and
the subscriber and owned diagnostic broker stopped. M07 firmware remains deployed.

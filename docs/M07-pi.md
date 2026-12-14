# M07 Checklist — Baseline MQTT/TLS Publication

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

## Host tests and limits

Run `python -B -m unittest discover -s tests -v`. Host tests cover schema/ID generation, scheduling, event-before-periodic ordering, invalid readings, receiver parsing, and fail-soft startup. They do not prove Pico TLS behavior, broker delivery, heap margin, or physical LED state. The M09 ten-minute stability gate and M08 disconnect/reconnect acceptance remain separate.

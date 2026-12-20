# M08 watchdog and Wi-Fi recovery checks

These are explicit physical fault tests for a provisioned Pico W, not boot-time
features. The test helper runs the real sensor loop, MQTT publisher, and verified
TLS client. It sets `WATCHDOG_MS = 8000` in RAM. No fault is saved to the board's
`main.py` or configuration, so a watchdog reboot starts the normal application.

## Prerequisites and deployment

Use the repository's Python environment (`pyserial` 3.5), MicroPython 1.29.0,
the recorded BMP280 wiring, and the M05-validated MQTT/TLS client and CA.
Provision matching Wi-Fi/MQTT credentials in ignored `pico/config.py` and
`pc/config.local.json`. Require `PUBLISH_ENABLED = True`,
`RECONNECT_ENABLED = True`, `SAMPLING_MS = 1000`, `PUBLISH_MS = 5000`,
and working trusted UTC setup (`TIME_SOURCE = 'ntp'` on this bench).
Keep `WATCHDOG_MS = None` in the persistent configuration while running the
checks: the helper enables it temporarily, and the reboot clears that override.
Close Thonny and other serial monitors before opening COM8.

Back up existing firmware to an ignored directory, then deploy the fixes:

```powershell
$m08Stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$m08Backup = "data/m08-recovery-backup-$m08Stamp"
New-Item -ItemType Directory -Path $m08Backup | Out-Null
.\.venv\Scripts\mpremote.exe connect COM8 fs cp :main.py "$m08Backup/main.py"
.\.venv\Scripts\mpremote.exe connect COM8 fs cp :sensor_loop.py "$m08Backup/sensor_loop.py"
.\.venv\Scripts\mpremote.exe connect COM8 fs cp :config.py "$m08Backup/config.private.py"
.\.venv\Scripts\mpremote.exe connect COM8 fs cp pico/main.py :main.py
.\.venv\Scripts\mpremote.exe connect COM8 fs cp pico/sensor_loop.py :sensor_loop.py
```

The M08 `telemetry.py`, `events.py`, sensor driver, `mqtt_tls.py`, Wi-Fi helper,
and CA must already be deployed as described in [M08-pi.md](M08-pi.md).
The host streams `pico/m08_recovery_check.py` over serial; do not make that helper
the board's boot program. Configuration backups contain secrets and stay private.

Start the provisioned broker from the repository root in another terminal:

```powershell
& 'C:\Program Files\mosquitto\mosquitto.exe' -c broker/mosquitto.local.conf
```

## Run and inspect

```powershell
.\.venv\Scripts\python.exe pc/check_m08_recovery.py --case wifi --port COM8 --output "data/m08-checks/$m08Stamp/wifi"
.\.venv\Scripts\python.exe pc/check_m08_recovery.py --case watchdog --port COM8 --output "data/m08-checks/$m08Stamp/watchdog"
```

Run the cases sequentially. Every output directory must be new; old evidence
cannot be reused to pass a new check. The default recovery deadline is 120 s
(`--timeout` accepts 30–300 s). Each case starts its own TLS subscriber and saves
`device.log`, `receipts.jsonl`, `subscriber.log`, `timeline.json` when fault
markers are observed, and `summary.json`. Exit code 0 and `"ok": true` mean the
logged acceptance checks passed. Failures return 1 and retain available evidence.

**Wi-Fi case:** after three publication slots, the helper disconnects only the
Pico's Wi-Fi association and temporarily selects an unavailable SSID. This
exercises the real `network.WLAN` rejoin path while the broker stays reachable
from the PC. After at least 20000 ms, it restores the provisioned SSID and cancels
the failed join. The production reconnect code must associate, establish fresh
verified TLS, and publish again. Pass requires continued sensor samples,
rejoin/reconnect logs, one received device session, and three healthy diagnostic
slots after restoration. Duplicates, unexpected receipts, an intervening reboot,
or losses outside the controlled outage fail the check. A QoS 0 message immediately
before disconnect may be lost from TCP; it is included in the outage boundary.
This is a device-side association outage, not a router power-loss test.

**Watchdog case:** after three publication slots, the diagnostic hook deliberately
stops returning and never feeds the 8000 ms watchdog. The RP2040 must reset,
execute the normal deployed application, and deliver telemetry in a new session.
The host handles USB re-enumeration, then queries `machine.reset_cause()` without
issuing a soft reset. Pass requires `machine.WDT_RESET`, the starvation marker,
and subscriber receipts from both sessions. Reopening a serial port alone is not
accepted as proof of a watchdog reset. Serial polling may lose early boot lines;
the post-recovery cause query is authoritative.

## Recovery behavior and cleanup

The reconnect path leaves an in-progress association alone for up to 15000 ms,
then disconnects/restarts a stalled join. It retries idle/failed joins and avoids
bringing up an already active radio. With reconnect enabled,
initial Wi-Fi or clock failures also leave a disconnected publisher that retries.
Trusted time must succeed before opening TLS; certificate checks remain enabled.
Boot logs include the hardware reset cause. The sensor loop rejects invalid
watchdog settings and feeds between alarm and telemetry publications.

The host stops its subscriber and requests a hardware reset in cleanup, restoring
the persistent configuration. The normal application may continue running after
that reset. The host does not stop or change an existing broker. Stop a broker you
started for these tests when finished. On a failed run, inspect the saved error,
confirm the board has returned on COM8, and restore the backed-up files if needed.

To enable watchdog protection for ordinary runs, set `WATCHDOG_MS = 8000` in the
ignored local configuration and deploy it. Sampling must be shorter than the
timeout; a publisher requires more than the 5000 ms reconnect timeout. The timer
starts after sensor initialization. Socket timeouts are not an end-to-end bound
for all DNS/TCP/TLS operations: a blocked operation can still trigger a reset.
The watchdog cannot be stopped once armed; use a hardware reset/power cycle to
clear it. Restore `WATCHDOG_MS = None` and deploy before repeating the fault checks.

## Hardware evidence

Verified on a physical Pico W (RP2040), MicroPython 1.29.0, COM8, on 2026-12-20,
with real BMP280 readings and the provisioned authenticated TLS broker:

- **Wi-Fi: passed.** Session `c3790644cf850136`, 13 attempts, five received,
  seven device-reported failures (`seq` 3–9), and one silent QoS 0 loss (`seq` 2)
  immediately before the forced disconnect. The driver remained pending after
  credentials were restored; the 15000 ms join deadline restarted it. Verified
  TLS and delivery resumed in the same session, with the 8000 ms watchdog active.
  No duplicates or unexpected receipts; sensor sampling continued throughout.
- **Watchdog: passed.** Three receipts in session `c1229a6f67fca1d0`, deliberate
  starvation, confirmed `WDT_RESET`, then a receipt in new session
  `0b592c167723edda`. The host queried the hardware cause before cleanup reset.
  All four attempted messages arrived. USB re-enumeration was handled by the host.
- **Host suite: 101 passed, four opt-in integration skips** (105 total). Syntax
  checks passed. The earlier three live broker integration checks are recorded
  in [M08-pi.md](M08-pi.md).

Private evidence, kept under ignored `data/m08_recovery_20261220/`:
[Wi-Fi summary](../data/m08_recovery_20261220/wifi-verified/summary.json),
[Wi-Fi serial log](../data/m08_recovery_20261220/wifi-verified/device.log),
[Wi-Fi receipts](../data/m08_recovery_20261220/wifi-verified/receipts.jsonl),
[watchdog summary](../data/m08_recovery_20261220/watchdog-verified/summary.json),
[watchdog serial log](../data/m08_recovery_20261220/watchdog-verified/device.log),
[watchdog receipts](../data/m08_recovery_20261220/watchdog-verified/receipts.jsonl),
and [host test output](../data/m08_recovery_20261220/host-tests-final.txt).
Each case also has a host-observed timeline and subscriber log.
The [final manifest](../data/m08_recovery_20261220/manifest.json) records seven
matching deployed/host source hashes and check-script hashes. After the bench
runs, the Pico was stopped at the REPL, its LED commanded off, and the test broker
and subscribers stopped. Firmware and provisioned configuration remain deployed.

Preliminary failed runs remain alongside the accepted evidence. They exposed
transient NTP failure and stalled pending joins, both addressed by production
retries. Early fixtures also used an overlong unavailable SSID; the final fixture
uses the valid 15-byte `m08-unavailable` and association loss only. Those early
radio-disable/reboot runs are not evidence of seamless radio-power-cycle recovery.
Router power loss, extended outages, and worst-case TLS/rejoin timing margins
remain outside these checks. Persistent watchdog protection remains disabled;
the accepted checks enabled it in RAM only.

## API references

Verified against the installed 1.29.0 firmware source and the official
[WDT documentation](https://docs.micropython.org/en/v1.29.0/library/machine.WDT.html),
[WLAN documentation](https://docs.micropython.org/en/v1.29.0/library/network.WLAN.html),
and [machine reset causes](https://docs.micropython.org/en/v1.29.0/library/machine.html).
The RP2040 maximum watchdog timeout is 8388 ms. `WLAN.connect()` starts a
background join on the CYW43 port; `STAT_CONNECTING` identifies a pending join.

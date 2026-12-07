# M04 Checklist — Connect the Pico with Verified MQTT/TLS

**Source:** [M04 in the milestone tracker](implementation_milestones.md) and [implementation plan](iot_inference_defense_implementation_plan.md) (sections 3 and 10, Phase 0).
**Done when:** The Pico verifies the intended broker identity and delivers a message without exhausting memory.
**Depends on:** M02, M03. **Feeds:** M05 (TLS security gate).
**Status:** Complete — verified live on the Pico W on COM8 on 2026-12-07. The historical M04 results are below. [M05](M05-pi.md#5-evidence-and-firmwareclient-record) subsequently passed the full TLS 1.3 gate using custom firmware, including hostname rejection and packet-capture checks.

## 1. Implementation

[`pico/mqtt_tls.py`](../pico/mqtt_tls.py) runs unchanged on the Pico W and the Unix port:

1. Pico only: join Wi-Fi ([`wifi.py`](../pico/wifi.py)) and set the RTC to UTC (`TIME_SOURCE = "ntp"` uses `ntptime.settime()`; `"rtc-preset"` trusts a clock already set, e.g. by `mpremote rtc --set`, which copies PC *local* time). A clock year before 2026 is refused.
2. Build `ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)`, set `verify_mode = ssl.CERT_REQUIRED` and load `certs/ca.der`. **The micropython-lib `ssl` wrapper (0.2.1) defaults new contexts to `CERT_NONE`**, which accepts any certificate, so this line is mandatory. The module refuses `TLS_VERIFY_REQUIRED = False`.
3. `umqtt.simple` 1.8.1 connects with `server_hostname = MQTT_HOST` (checked in its `connect()` source), so `MQTT_HOST` must appear in the broker certificate SAN; `192.168.8.248` does (M03).
4. Log in, publish one unique message `M04 <client_id> <random hex>` to `MQTT_SETUP_TOPIC`, disconnect.
5. Print `M04 key=value` lines: versions, UTC time, free heap (bytes) before TLS, while connected and after publishing, then `result=PASS` or `result=FAIL` with a category (`config`, `time`, `tls`, `authentication`, `mqtt`, `timeout`, `connection`).

Sources: [MicroPython `ssl`](https://docs.micropython.org/en/latest/library/ssl.html); installed micropython-lib `ssl.py` 0.2.1 and `umqtt/simple.py` 1.8.1 (read locally).

An unreadable or missing `TLS_CA_FILE` is a `config` failure detected before
connecting. A readable CA that fails certificate validation remains a `tls`
failure. NTP synchronization failures (including timeouts) are `time` failures;
TCP/TLS connection timeouts remain `timeout` failures.

## 2. Simulation (no hardware)

[`pc/sim_m04.py`](../pc/sim_m04.py) creates a throwaway CA, three broker certificates (valid SAN, wrong SAN, expired) and a loopback Mosquitto broker with one TLS listener each, then runs `pico/mqtt_tls.py` under MicroPython. A PASS also requires a separate `mosquitto_sub` to receive the exact payload.

```bash
.venv/bin/python pc/sim_m04.py --evidence data/m04_sim/sim-run.json
```

Opt-in test: `MQTT_INTEGRATION_TESTS=1 .venv/bin/python -B -m unittest tests.test_m04_sim -v`. The first run downloads `umqtt.simple` into ignored `data/sim/mplib/`.

Observed on 2026-12-05 (macOS, MicroPython v1.29.0 Unix port, Mbed TLS 3.6.6, umqtt.simple 1.8.1, Mosquitto 2.1.4):

| Case | Expected | Observed |
|---|---|---|
| valid (CA + SAN `IP:127.0.0.1` + password) | PASS, subscriber receives payload | PASS; exact payload received |
| wrong_ca | tls | `The certificate is not correctly signed by the trusted CA` |
| hostname_not_in_san | tls | `The certificate Common Name (CN) does not match with the expected CN` |
| expired_certificate | tls | `The certificate validity has expired` |
| wrong_password | authentication | `MQTTException: 5` (not authorised) |
| verification_disabled | config | refused before connecting |

Simulation shows the client logic, IP-SAN matching and date checking **in this Mbed TLS build**. It does not show Pico firmware TLS behaviour, Wi-Fi, NTP or RP2040 heap; Unix-port heap figures (~2 MB) are meaningless for the Pico.

## 3. Hardware run (Pico W, lab broker)

Run from the repository root on the broker PC (PowerShell; replace `COM8` if different). Copy only the **public** `ca.der`, never `ca.key`.

Before copying `pico/config.py`, set
`MQTT_HOST = TLS_SERVER_HOSTNAME = "192.168.8.248"`, the lab MQTT credentials,
and `MQTT_SETUP_TOPIC`/`TIME_SOURCE` from the example. Set
`TLS_CA_FILE = "certs/ca.der"` and keep `TLS_VERIFY_REQUIRED = True`.

```powershell
New-Item -ItemType Directory -Force pico/certs | Out-Null
openssl x509 -in broker/local/ca.crt -outform DER -out pico/certs/ca.der
if ($LASTEXITCODE -ne 0) { throw "Lab CA conversion to DER failed" }
.\.venv\Scripts\mpremote.exe connect COM8 mip install umqtt.simple
.\.venv\Scripts\mpremote.exe connect COM8 mkdir :certs
.\.venv\Scripts\mpremote.exe connect COM8 cp pico/certs/ca.der :certs/ca.der
.\.venv\Scripts\mpremote.exe connect COM8 cp pico/config.py :config.py + cp pico/wifi.py :wifi.py + cp pico/mqtt_tls.py :mqtt_tls.py
```

For the PC subscriber, edit `%USERPROFILE%\mosquitto_sub` in a text editor
(create it if absent) and add the lab credentials, one option per line:

```text
-u <lab MQTT username>
-P <lab MQTT password>
```

Replace the placeholders in the editor, keeping this credential file private.
The [Mosquitto subscriber reference](https://mosquitto.org/man/mosquitto_sub-1.html)
documents this default Windows config file (the explicit `-o` config option
requires 2.1). This keeps the password out of
PowerShell history and command-line arguments. Start the subscriber in one
PowerShell window and wait for its SUBACK before running the Pico client in
a second window:

```powershell
mosquitto_sub -h 192.168.8.248 -p 8883 --cafile broker/local/ca.crt -t iot/group3/setup-test -v -d
```

```powershell
.\.venv\Scripts\mpremote.exe connect COM8 run pico/mqtt_tls.py
```

- [x] Wi-Fi joined; `utc_time` correct (NTP reachable, or record the `rtc-preset` method used).
- [x] `result=PASS`, and the PC subscriber shows the same `payload`.
- [x] Record `firmware`, `umqtt_simple`, `mbedtls` and the three `heap_*_bytes` values (free heap must stay positive with margin).
- [x] Quick negative check on the board: a wrong `certs/ca.der` gives `category=tls` (formal negative evidence is M05).
- [ ] If the Pico cannot verify the broker, do not disable verification: try another firmware build/client or the Pico SDK (plan section 3).

Save the sanitized output under ignored `data/m04/` and link it here.

### Observed hardware results — 2026-12-07

Codex verified the attached Pico W on COM8 against the lab broker at
`192.168.8.248:8883`; the Pico address was `192.168.8.102`. The board already
had working private configuration and Wi-Fi credentials. Provisioned the public
CA and M04 client, retaining the existing installed MQTT library. No firmware
flash or private configuration change was made.

| Item | Observed value |
|---|---|
| Firmware | MicroPython v1.29.0, build 2026-08-24, `RPI_PICO_W` |
| TLS/client libraries | Mbed TLS 3.6.6; `umqtt.simple` 1.7.0; `ssl` wrapper 0.2.1 |
| Client API inspection | Installed `connect(timeout=None)` accepts a TLS context and passes `server_hostname=self.server`; installed wrapper supports required verification and CA loading |
| Positive clock | NTP; final run `2026-12-07T12:48:54Z` |
| Free heap before / connected / after publish | 177984 / 150944 / 150944 bytes |
| Positive delivery | `M04 result=PASS`; subscriber received `M04 pico-w-sensor-01 8e98be66` exactly |
| Wrong CA | `M04 result=FAIL`, `M04 category=tls`, `ValueError: The certificate is not correctly signed by the trusted CA` |
| Recovery | Normal NTP-based positive run passed after the wrong-CA checks |

The PC subscriber used installed Paho 2.2.0 with required CA and hostname
verification, waited for SUBACK before starting the Pico, and matched the
non-retained payload. Three positive runs passed. Free heap describes this
single-message test, not long-running telemetry or minimum heap during handshake.

The initial negative attempt timed out; its first retry failed during NTP.
Neither was accepted as certificate-rejection evidence. Two subsequent negative
runs used `rtc-preset`, setting the RTC explicitly from the PC's UTC clock via
`machine.RTC().datetime(...)` before validation. Both rejected the unrelated CA;
the final negative used the unchanged 10-second client timeout. The earlier
30-second retry is retained separately. CA and time settings were overridden
only in memory; the final board check confirmed `certs/ca.der`, NTP and required
verification remained configured.

Evidence (gitignored): [final Pico output](../data/m04/pico-positive.txt),
[subscriber receipt](../data/m04/subscriber.txt),
[positive summary](../data/m04/positive-summary.json),
[wrong-CA output](../data/m04/pico-wrong-ca.txt),
[device state](../data/m04/device-state.txt), and
[source hashes/revision](../data/m04/source-record.json).
Downloaded device copies of the client, Wi-Fi module and public CA matched
host SHA-256 hashes. Seven M04 host regression tests also passed.
At this M04 run, the stock v1.29.0 firmware's UF2 provenance/flash bytes were not
independently verified; the M02 verification applies to historical v1.26.1.
M05 later deployed a pinned custom v1.29.0 TLS 1.3 build and verified all 938604
program bytes against the built binary. The unchanged M04 client then passed
TLS 1.3 delivery, both certificate checks and recovery; final free heap was
176576 bytes before TLS and 142064 connected/after publish. See the M05 record
for firmware hashes and the exact TLS 1.3 capture.

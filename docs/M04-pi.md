# M04 Checklist — Connect the Pico with Verified MQTT/TLS

**Source:** [M04 in the milestone tracker](implementation_milestones.md) and [implementation plan](iot_inference_defense_implementation_plan.md) (sections 3 and 10, Phase 0).
**Done when:** The Pico verifies the intended broker identity and delivers a message without exhausting memory.
**Depends on:** M02, M03. **Feeds:** M05 (TLS security gate).
**Status:** In progress — client implemented and passed a MicroPython Unix-port simulation on 2026-12-05. **No Pico W hardware run yet; do not mark M04 complete until section 3 is observed on the board.**

## 1. Implementation

[`pico/mqtt_tls.py`](../pico/mqtt_tls.py) runs unchanged on the Pico W and the Unix port:

1. Pico only: join Wi-Fi ([`wifi.py`](../pico/wifi.py)) and set the RTC to UTC (`TIME_SOURCE = "ntp"` uses `ntptime.settime()`; `"rtc-preset"` trusts a clock already set, e.g. by `mpremote rtc --set`, which copies PC *local* time). A clock year before 2026 is refused.
2. Build `ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)`, set `verify_mode = ssl.CERT_REQUIRED` and load `certs/ca.der`. **The micropython-lib `ssl` wrapper (0.2.1) defaults new contexts to `CERT_NONE`**, which accepts any certificate, so this line is mandatory. The module refuses `TLS_VERIFY_REQUIRED = False`.
3. `umqtt.simple` 1.8.1 connects with `server_hostname = MQTT_HOST` (checked in its `connect()` source), so `MQTT_HOST` must appear in the broker certificate SAN; `192.168.8.248` does (M03).
4. Log in, publish one unique message `M04 <client_id> <random hex>` to `MQTT_SETUP_TOPIC`, disconnect.
5. Print `M04 key=value` lines: versions, UTC time, free heap (bytes) before TLS, while connected and after publishing, then `result=PASS` or `result=FAIL` with a category (`config`, `time`, `tls`, `authentication`, `mqtt`, `timeout`, `connection`).

Sources: [MicroPython `ssl`](https://docs.micropython.org/en/latest/library/ssl.html); installed micropython-lib `ssl.py` 0.2.1 and `umqtt/simple.py` 1.8.1 (read locally).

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

## 3. Hardware run (Pico W, lab broker) — pending

Run from the repository root on the broker PC (PowerShell; replace `COM8` if different). Copy only the **public** `ca.der`, never `ca.key`.

```powershell
.\.venv\Scripts\mpremote.exe connect COM8 mip install umqtt.simple
.\.venv\Scripts\mpremote.exe connect COM8 mkdir :certs
.\.venv\Scripts\mpremote.exe connect COM8 cp pico/certs/ca.der :certs/ca.der
.\.venv\Scripts\mpremote.exe connect COM8 cp pico/config.py :config.py + cp pico/wifi.py :wifi.py + cp pico/mqtt_tls.py :mqtt_tls.py
```

In `pico/config.py` set `MQTT_HOST = TLS_SERVER_HOSTNAME = "192.168.8.248"`, the lab MQTT credentials, and `MQTT_SETUP_TOPIC`/`TIME_SOURCE` from the example. Start a subscriber, then run the client:

```powershell
mosquitto_sub -h 192.168.8.248 -p 8883 --cafile broker/local/ca.crt -u <user> -P <password> -t iot/group3/setup-test -v
.\.venv\Scripts\mpremote.exe connect COM8 run pico/mqtt_tls.py
```

- [ ] Wi-Fi joined; `utc_time` correct (NTP reachable, or record the `rtc-preset` method used).
- [ ] `result=PASS`, and the PC subscriber shows the same `payload`.
- [ ] Record `firmware`, `umqtt_simple`, `mbedtls` and the three `heap_*_bytes` values (free heap must stay positive with margin).
- [ ] Quick negative check on the board: a wrong `certs/ca.der` gives `category=tls` (formal negative evidence is M05).
- [ ] If the Pico cannot verify the broker, do not disable verification: try another firmware build/client or the Pico SDK (plan section 3).

Save the sanitized output under ignored `data/m04/` and link it here.

# M05 Checklist — Pass the TLS Security Gate

**Source:** [M05 in the milestone tracker](implementation_milestones.md) and [implementation plan](iot_inference_defense_implementation_plan.md) (section 3 "TLS feasibility gate", networking steps 4–6, section 11 risks).
**Done when:** Real sensor readings and validated Pico-to-broker **TLS 1.3** are both demonstrated. **Gate 0 passed.**
**Depends on:** M04 (Pico W hardware run must have passed). **Feeds:** M07, M11.
**Owner:** Codex (implementation/live verification), with user-signed lab certificate.
**Status:** Complete — real Pico W TLS 1.3 publish/receipt, both certificate rejections, packet capture/search controls and cleanup passed on 2026-12-07. The stock firmware required a custom TLS 1.3 build; its deployed program bytes match the built artifact. Earlier TLS 1.2 results remain preliminary. **Gate 0 passed.**

> Check a box only after observing it on the real Pico W and lab broker. Record actual outputs, not the expected values. Keep credentials, keys, the password file and captures out of Git (`broker/local/`, `pico/certs/`, `pico/config.py` and `data/` are gitignored).

## What this milestone shows

| Requirement (tracker) | How it is shown here |
|---|---|
| Rejection of an untrusted/wrong certificate | Section 2: the Pico trusts an unrelated CA and must fail with `category=tls` |
| Rejection of a hostname mismatch | Section 3: a temporary 8884 listener whose certificate (signed by the real CA) leaves out `192.168.8.248` |
| Topics/payloads not visible as plaintext | Section 4: TShark capture of the Pico↔broker flow, searched for the topic, payload and MQTT strings |
| Positive/negative evidence and firmware/client record | Section 5 |

Both negative tests use the unchanged M04 client, [`pico/mqtt_tls.py`](../pico/mqtt_tls.py). The [hardware runner](../pc/run_m05_case.py) overrides the CA or port **in memory** through `mpremote exec`; `config.py` on the Pico is never edited. Optional `--time-source rtc-preset` sets the RTC explicitly from PC UTC and overrides the time source in memory, avoiding intermittent NTP failures. A rejection counts only with `category=tls` and the expected certificate error. `connection`, `timeout` or `time` must be fixed and repeated.

## 1. Before you start

- [x] M04 hardware run passed: matching payload and heap values are [recorded](M04-pi.md#observed-hardware-results--2026-12-07).
- [x] The Pico holds `config.py`, `wifi.py`, `mqtt_tls.py`, `certs/ca.der` and `umqtt.simple` under `lib/`.
- [x] The main broker was running during testing ([setup guide Step 4](mosquitto_setup_guide.md#step-4-start-the-broker-and-verify-it-is-listening)). Start it again before repeating tests.

Run everything from the repository root in PowerShell. Close Thonny's serial connection before using `mpremote`, and replace `COM8` if the Pico port differs.

```powershell
$env:Path += ';C:\Program Files\Mosquitto;C:\Program Files\Wireshark'
$mp = '.\.venv\Scripts\mpremote.exe'
openssl version
mosquitto -h
tshark --version
& $mp --version
New-Item -ItemType Directory -Force data/m05,data/m05/tls13 | Out-Null
git rev-parse HEAD | Set-Content data/m05/revision.txt
& $mp connect COM8 cp :config.py data/m05/device-config.private.py
```

Keep the downloaded configuration private in ignored `data/`. The runner reads
its credentials directly, waits for subscriber SUBACK, and records exact receipt
for positive cases or a three-second no-message observation after negative cases.
It never passes passwords on the command line.

Both broker configurations now set `tls_version tlsv1.3`, the minimum protocol
version per the [Mosquitto reference](https://mosquitto.org/man/mosquitto-conf-5.html).
The stock Pico firmware offered only TLS 1.2 and was rejected by this policy.
The [pinned custom firmware build](../firmware/tls13/README.md) enables the
upstream TLS 1.3/PSA/RSA-PSS features. Back up the board before deploying it;
check picotool identifies `pico_w` and the existing filesystem address range.

For any step that uses MQTT credentials, enter them as in [setup guide Step 5](mosquitto_setup_guide.md#step-5-test-a-client-connection), so the password never appears in shell history:

```powershell
$MqttUser = Read-Host 'MQTT username'
$MqttPassword = (Get-Credential -UserName $MqttUser -Message 'MQTT lab password').GetNetworkCredential().Password
```

## 2. Untrusted CA is rejected (Pico)

Create the unrelated CA only if it does not already exist from M03 ([setup guide Step 5.1](mosquitto_setup_guide.md#51-confirm-invalid-connections-are-rejected)), then convert it to DER for the Pico:

```powershell
if (-not (Test-Path broker/local/wrong-ca.crt)) {
  openssl req -x509 -newkey rsa:2048 -noenc -sha256 -days 1 `
    -keyout broker/local/wrong-ca.key -out broker/local/wrong-ca.crt `
    -subj '/CN=untrusted-test-ca' -addext 'basicConstraints=critical,CA:TRUE'
}
openssl x509 -in broker/local/wrong-ca.crt -outform DER -out pico/certs/wrong-ca.der
& $mp connect COM8 cp pico/certs/wrong-ca.der :certs/wrong-ca.der
```

The wrong CA is unrelated to the broker's signer. Run the test with a verified
subscriber; `rtc-preset` sets UTC explicitly before validation:

```powershell
.\.venv\Scripts\python.exe -B -m pc.run_m05_case --case wrong-ca `
  --device-config data/m05/device-config.private.py --time-source rtc-preset --evidence data/m05/tls13
if ($LASTEXITCODE -ne 0) { throw 'M05 wrong-CA check failed' }
```

- [x] With TLS 1.3, output has `M04 result=FAIL`, `M04 category=tls` and an error containing `not correctly signed by the trusted CA`.
- [x] The subscriber received nothing during that TLS 1.3 test.
- [x] `M04 utc_time` is the correct UTC time, so the failure is not a clock problem.

These observations were repeated successfully with TLS 1.3-capable firmware at
`2026-12-07T15:00:41Z`; preliminary TLS 1.2 evidence is retained separately.

The output lines start with `M04` because the M05 tests reuse the M04 client.

## 3. Hostname/IP mismatch is rejected (Pico, temporary 8884 listener)

The Pico connects by IP, and `umqtt.simple` always checks the certificate against the address it connects to. `mqtt_tls.py` also refuses a `TLS_SERVER_HOSTNAME` that differs from `MQTT_HOST`. So the mismatch is tested from the broker side instead: a second Mosquitto instance on **8884**, configured by [`broker/m05-wrong-san.example.conf`](../broker/m05-wrong-san.example.conf), presents a certificate signed by the **real** lab CA whose SAN is only `DNS:m05-absent-san.invalid`. The chain is valid, and only the identity is wrong.

### 3.1 Create the wrong-SAN certificate

The CA key prompts for its passphrase. Files go to gitignored `broker/local/`.
The user signed the prepared CSR locally for this run. Reuse an existing valid
test certificate or stop before regenerating existing test files:

```powershell
if (Get-ChildItem broker/local/m05-wrong-san.* -ErrorAction SilentlyContinue) {
  throw 'Existing test files found; inspect/reuse them before regenerating'
}
@"
[server_cert]
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:m05-absent-san.invalid
"@ | Set-Content -Encoding ascii broker/local/m05-wrong-san.ext

openssl req -new -newkey rsa:2048 -noenc -sha256 `
  -keyout broker/local/m05-wrong-san.key -out broker/local/m05-wrong-san.csr `
  -subj '/CN=m05-absent-san.invalid'

openssl x509 -req -in broker/local/m05-wrong-san.csr `
  -CA broker/local/ca.crt -CAkey broker/local/ca.key -CAcreateserial `
  -sha256 -days 7 -out broker/local/m05-wrong-san.crt `
  -extfile broker/local/m05-wrong-san.ext -extensions server_cert
```

Check it, and save the output as `data/m05/wrong-san-cert-check.txt`:

```powershell
openssl x509 -in broker/local/m05-wrong-san.crt -noout -subject -issuer -dates -ext subjectAltName
openssl verify -CAfile broker/local/ca.crt -purpose sslserver -verify_hostname m05-absent-san.invalid broker/local/m05-wrong-san.crt
openssl verify -CAfile broker/local/ca.crt -purpose sslserver -verify_ip 192.168.8.248 broker/local/m05-wrong-san.crt
```

- [x] Issuer is `CN=iot-group3-ca`, and the SAN is only `DNS:m05-absent-san.invalid`.
- [x] The first `verify` prints `OK`: the chain is valid.
- [x] The second `verify` prints `error 64 ... IP address mismatch`.

### 3.2 Temporarily open TCP 8884 to the lab subnet only (administrator PowerShell)

The [temporary policy script](../broker/set_m05_firewall.ps1) mirrors the 8883
policy: allow the lab subnet on the Private profile, and block other non-loopback
sources. It checks the network/profile and effective rules, records
`data/m05/firewall.json`, and rolls back newly created rules if setup fails.

```powershell
.\broker\set_m05_firewall.ps1
```

### 3.3 Start the listener and confirm the PC also rejects it

In a separate window from the repository root (leave the 8883 broker running):

```powershell
& "C:\Program Files\Mosquitto\mosquitto.exe" -c broker/m05-wrong-san.example.conf
```

Expect `Opening ipv4 listen socket on port 8884.` No MQTT credentials are needed
for this PC check: certificate validation fails before MQTT authentication.

```powershell
mosquitto_sub -d -h 192.168.8.248 -p 8884 -t 'iot/group3/setup-test' -C 1 -W 10 `
  --cafile broker/local/ca.crt
$LASTEXITCODE
```

- [x] With the TLS 1.3 listener, output contains `certificate verify failed` and the exit code is nonzero (14).

### 3.4 Run the Pico against 8884

```powershell
.\.venv\Scripts\python.exe -B -m pc.run_m05_case --case wrong-hostname `
  --device-config data/m05/device-config.private.py --time-source rtc-preset --evidence data/m05/tls13
if ($LASTEXITCODE -ne 0) { throw 'M05 hostname check failed' }
```

- [x] With TLS 1.3, output has `M04 result=FAIL`, `M04 category=tls` and an error containing `does not match with the expected CN`. Mbed TLS uses this "CN" wording for name or IP mismatch, including SAN.

The broker may log `tls alert bad certificate`; this optional log was not
collected during the Windows run and is not an acceptance requirement.

If the category is `connection` or `timeout`, check the firewall rules and the listener, then repeat. That result does **not** count as a rejection.

### 3.5 Clean up (administrator PowerShell for the rules)

Stop the 8884 broker with Ctrl+C, then:

```powershell
.\broker\set_m05_firewall.ps1 -Remove
```

- [x] `data/m05/cleanup.json` records zero remaining temporary rules and zero TCP 8884 listeners.

## 4. Capture the Pico↔broker flow and check for plaintext

This capture is the positive run: a normal, verified Pico publish over 8883. It is taken on the broker PC's Wi-Fi adapter, which receives the Pico's traffic. As in the plan, PC capture is a measurement proxy for an on-path observer.

### 4.1 Find the interface and start the capture

```powershell
tshark -D
$If = Read-Host 'Number of the Wi-Fi interface carrying 192.168.8.248'
$PicoIp = Read-Host 'Current Pico IPv4 address (read its Wi-Fi output; last observed 192.168.8.102)'
tshark -i $If -f "host $PicoIp and tcp port 8883" -a duration:120 -w data/m05/tls13/pico-tls.pcapng
if ($LASTEXITCODE -ne 0) { throw 'Capture failed; no acceptance evidence' }
```

Npcap may require an administrator window. The capture stops after 120 s.

### 4.2 Run the normal Pico publish during the capture

While the capture is running, run the publisher with its verified subscriber in
another window (the runner starts and checks the subscriber automatically):

```powershell
.\.venv\Scripts\python.exe -B -m pc.run_m05_case --case positive `
  --device-config data/m05/device-config.private.py --time-source rtc-preset --evidence data/m05/tls13
if ($LASTEXITCODE -ne 0) { throw 'Positive publish/receipt failed' }
```

- [x] `M04 result=PASS`, and `subscriber-positive.txt` contains the exact payload. `positive-summary.json` reports `pass: true`.
- [x] Note the `payload=` value. Its last word is the random nonce searched for below.

### 4.3 Check the capture

```powershell
.\.venv\Scripts\python.exe -B -m pc.verify_tls_capture `
  --capture data/m05/tls13/pico-tls.pcapng --pico-ip $PicoIp --broker-ip 192.168.8.248 `
  --config pc/config.local.json --payload-log data/m05/tls13/pico-positive.txt `
  --output data/m05/tls13/plaintext-search.json
if ($LASTEXITCODE -ne 0) { throw 'M05 capture verification failed' }
```

The [offline verifier](../pc/verify_tls_capture.py) requires exactly one flow
between the given Pico and broker on 8883, ClientHello/ServerHello and encrypted
records, no decoded MQTT, no truncated frames or detected missing TCP segments,
and **TLS 1.3** in the ServerHello supported-version extension (`0x0304`). The
legacy ServerHello version `0x0303` alone is not TLS 1.3 evidence.

It reads the actual topic/client ID/nonce from the successful Pico log and the
username from the private PC config; confirm that username matches the Pico's.
It rejects empty markers and tool errors, searches individual frames and both
reassembled TCP directions separately, and writes a failing report on error.
It does not decrypt TLS or produce attacker features.

Before testing the real capture it creates a temporary **offline** pcap containing
every marker and a separate marker split across two TCP segments. All markers
must be found in reassembled bytes, and the split marker must be absent from
individual frames. This positive control is mandatory for TLS 1.3 too; no
plaintext broker is opened. TLS 1.3 encrypts the certificate, so the recorded
CA-name search is informational, not the positive control.

References: [TShark fields and raw TCP follow](https://www.wireshark.org/docs/man-pages/tshark.html),
[Wireshark byte-string filters](https://www.wireshark.org/docs/man-pages/wireshark-filter.html).

- [x] One TCP conversation using the actual Pico IP and broker `192.168.8.248:8883`.
- [x] Negotiated TLS 1.3; ClientHello, ServerHello and encrypted records present; `mqtt` = 0; capture-integrity checks pass.
- [x] Topic, `MQTT`, `M04 `, nonce, client ID and username have **0** frame and stream occurrences.
- [x] Mandatory synthetic positive control finds every marker, including the marker spanning two TCP segments.

Do not commit the `.pcapng`. It stays in ignored `data/`.

## 5. Evidence and firmware/client record

Observed on the real Pico W on COM8 on 2026-12-07. Raw logs, captures, backups
and configuration are private under ignored `data/m05/`; remove passwords
before sharing any file. The firmware's `-dirty` suffix reflects the recorded
CMake source-list addition, not an unidentified firmware download.

| Item | Observed value |
|---|---|
| Firmware (`M04 firmware=`) | Custom MicroPython v1.29.0-dirty, 2026-12-07, `RPI_PICO_W`; source commit `0fd6c573ea815774668bbb16b8e197c8822368b2`, SDK 2.3.0, GCC 13.2.1 |
| Mbed TLS (`M04 mbedtls=`) | Mbed TLS 3.6.6; upstream TLS 1.3/PSA/RSA-PSS enabled |
| `umqtt.simple` (`M04 umqtt_simple=`) | 1.7.0; installed `ssl` wrapper 0.2.1 |
| TLS client settings | `ssl.SSLContext(PROTOCOL_TLS_CLIENT)`, `verify_mode = CERT_REQUIRED`, CA `certs/ca.der`, `server_hostname = MQTT_HOST` (`192.168.8.248`); `rtc-preset` from explicit PC UTC for all final tests |
| Negotiated TLS version (4.3) | **TLS 1.3**, ServerHello supported version `0x0304`, `TLS_AES_256_GCM_SHA384` (`0x1302`) |
| TShark / Npcap | 5.0.0 / 1.89 (libpcap 1.10.7) |
| Git revision / source hashes | `data/m05/revision.txt` and `tls13/source-record.json`; the latter hashes the working files as tested |
| UF2 SHA-256 | `8a915c77ac0a8a8b98b7feb663b3e41998a57ef2ef588e5147e10d3670f1c194` |
| Flashed program verification | All 938604 program bytes match the built binary, SHA-256 `31bd3e190d53e5df7676a953bfd211f019f38fdf292fc9d37f799a06ef013ebd` |

| Case | Expected | Observed | Evidence (ignored `data/m05/tls13/` unless stated) |
|---|---|---|---|
| Positive publish + subscriber receipt | TLS 1.3; `result=PASS`, same payload | PASS at `15:01:18Z`, exact non-retained payload received after both negative cases | `pico-positive.txt`, `subscriber-positive.txt`, `positive-summary.json` |
| Untrusted CA | TLS 1.3; `category=tls`, "not correctly signed" | PASS at `15:00:41Z`; expected certificate error, no subscriber message | `pico-wrong-ca.txt`, `wrong-ca-summary.json` |
| Wrong-SAN cert, PC check | TLS 1.3; `certificate verify failed` | PASS, exit 14 | `pc-wrong-hostname.txt` |
| Wrong-SAN cert, Pico | TLS 1.3; `category=tls`, "does not match" | PASS at `15:01:01Z`; expected identity error, no subscriber message; chain accepted for the certificate's actual DNS name | `pico-wrong-hostname.txt`, `wrong-hostname-summary.json`; parent `wrong-san-cert-check.txt` |
| Plaintext search | TLS 1.3; all 0; synthetic control passes | PASS: 24 frames, one ClientHello/ServerHello, 8 frames with encrypted outer records; no decoded MQTT, truncation or detected missing segments; all markers 0 in frames/streams; synthetic split-marker control found | `plaintext-search.json`, `pico-tls.pcapng` |
| Protocol enforcement | TLS 1.3 works; TLS 1.2 rejected | PASS: PC TLS 1.3 connection succeeded; TLS 1.2-only handshake received protocol-version alert; verifier rejects the preliminary TLS 1.2 capture | `protocol-policy.json`, `rejected-tls12-evidence.json` |
| Real sensor on new firmware | Fresh temperature and pressure readings | PASS: BMP280 ID `0x58`, address `0x76`, three samples, 21.34–21.35 °C and 99792.83–99801.53 Pa | `sensor-check.txt` |

The final captured payload was `M04 pico-w-sensor-01 6ea14637`; the verified
subscriber received it exactly. Free heap was **176576 bytes before TLS** and
**142064 bytes while connected/after publication**. This is a one-message
feasibility test, not a long-duration stability or minimum-handshake-heap result.

The original firmware exposed no TLS 1.3 suites and was rejected by the upgraded
broker. The custom build now offers TLS 1.3 and preserves the existing 848 KiB
filesystem. A complete 2097152-byte pre-change flash backup and separate file
backup are retained privately. Post-flash checks compare every program byte
against `tls13-build/firmware.bin`; [verification](../data/m05/tls13-build/flash-verification.json)
and [build instructions](../firmware/tls13/README.md) identify the exact artifact.
Private configuration and deployed client/CA hashes were checked after flashing.

Preliminary TLS 1.2 results at the parent `data/m05/` level do not count toward
the final gate. Earlier NTP, timeout and firmware-compatibility failures remain
recorded; final tests used explicit PC UTC and all passed. A post-negative TLS
1.3 publish demonstrates recovery. The synthetic pcap is an offline search
control only and supplies no hardware evidence.

The temporary TCP 8884 listener was stopped and administrator cleanup verified
zero temporary rules/listeners in `cleanup.json`. No off-subnet probing was
performed. Preliminary evidence stays private under ignored `data/m05/`.

## 6. Milestone acceptance

- [x] With TLS 1.3, untrusted CA and hostname/IP mismatch were both rejected on the Pico with `category=tls` (sections 2 and 3).
- [x] The capture proves negotiated TLS 1.3 on 8883, with no topic, payload or MQTT strings (section 4).
- [x] Positive and negative evidence and the firmware/client record are saved (section 5), and the temporary 8884 rules are removed (3.5).
- [x] Update the [milestone tracker](implementation_milestones.md) M05 entry and the Phase 0 count only after all boxes above are observed.

**Not covered by M05:** expired-certificate rejection on the Pico. It was shown only in the [M04 simulation](M04-pi.md#2-simulation-no-hardware). Run it on the Pico only if the team wants it.

## Preparation check (simulation only, 2026-12-05)

Not hardware evidence. On macOS, with throwaway files on loopback and the unchanged M04 client `pico/mqtt_tls.py` under the MicroPython Unix port (v1.29.0, Mbed TLS 3.6.6, umqtt.simple 1.8.1, Mosquitto 2.1.4, OpenSSL 3.6.3):

- The section 3.1 commands produced a certificate that `openssl verify` accepts for `m05-absent-san.invalid` and rejects for `192.168.8.248` (error 64).
- `broker/m05-wrong-san.example.conf`, with only its listen address changed to `127.0.0.1`, started on 8884. The client got `category=tls` ("does not match with the expected CN"). `mosquitto_sub -d` reported `certificate verify failed`, and the broker logged `tls alert bad certificate`.
- The in-memory `TLS_CA_FILE` override from section 2 gave `category=tls` ("not correctly signed by the trusted CA").
- Normal runs before and after the negative cases returned `result=PASS`.

Not tested: `mpremote exec` on the Pico, the Pico firmware (v1.26.1, Mbed TLS 3.6.2), Windows firewall commands, and TShark capture and search.

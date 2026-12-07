# M05 Checklist — Pass the TLS Security Gate

**Source:** [M05 in the milestone tracker](implementation_milestones.md) and [implementation plan](iot_inference_defense_implementation_plan.md) (section 3 "TLS feasibility gate", networking steps 4–6, section 11 risks).
**Done when:** Real sensor readings and validated Pico-to-broker TLS are both demonstrated. **Gate 0 passed.**
**Depends on:** M04 (Pico W hardware run must have passed). **Feeds:** M07, M11.
**Owner:** _Unassigned._
**Status:** Formal M05 run pending. The prerequisite [M04 hardware run](M04-pi.md#observed-hardware-results--2026-12-07) passed on 2026-12-07, including a quick wrong-CA check. The formal M05 evidence and remaining hostname-mismatch/capture checks below have not been completed.

> Check a box only after observing it on the real Pico W and lab broker. Record actual outputs, not the expected values. Keep credentials, keys, the password file and captures out of Git (`broker/local/`, `pico/certs/`, `pico/config.py` and `data/` are gitignored).

## What this milestone shows

| Requirement (tracker) | How it is shown here |
|---|---|
| Rejection of an untrusted/wrong certificate | Section 2: the Pico trusts an unrelated CA and must fail with `category=tls` |
| Rejection of a hostname mismatch | Section 3: a temporary 8884 listener whose certificate (signed by the real CA) leaves out `192.168.8.248` |
| Topics/payloads not visible as plaintext | Section 4: TShark capture of the Pico↔broker flow, searched for the topic, payload and MQTT strings |
| Positive/negative evidence and firmware/client record | Section 5 |

Both negative tests use the unchanged M04 client, [`pico/mqtt_tls.py`](../pico/mqtt_tls.py). They override one setting **in memory** through `mpremote exec`, so `config.py` on the Pico is never edited. A rejection counts only with `category=tls`. `connection`, `timeout` or `time` mean the test did not reach the certificate check and must be fixed and repeated.

## 1. Before you start

- [ ] M04 hardware run passed: the Pico printed `M04 result=PASS`, the PC subscriber showed the same `payload`, and the heap values are recorded. Link: ______
- [ ] The Pico still holds the M04 files: `config.py`, `wifi.py`, `mqtt_tls.py`, `certs/ca.der` and `umqtt.simple` under `lib/`.
- [ ] The main broker is running from the repository root ([setup guide Step 4](mosquitto_setup_guide.md#step-4-start-the-broker-and-verify-it-is-listening)).

Run everything from the repository root in PowerShell. Close Thonny's serial connection before using `mpremote`, and replace `COM8` if the Pico port differs.

```powershell
$env:Path += ';C:\Program Files\Mosquitto;C:\Program Files\Wireshark'
$mp = '.\.venv\Scripts\mpremote.exe'
openssl version
mosquitto -h
tshark --version
& $mp --version
New-Item -ItemType Directory -Force data/m05 | Out-Null
git rev-parse HEAD | Set-Content data/m05/revision.txt
```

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

The 1-day validity does not matter here: the Pico never trusts this CA. In a second window, start a subscriber on the setup topic (guide Step 5 command, topic `iot/group3/setup-test`). Then run the client with only `TLS_CA_FILE` changed:

```powershell
& $mp connect COM8 exec "import config; config.TLS_CA_FILE='certs/wrong-ca.der'; import mqtt_tls; mqtt_tls.main()" 2>&1 |
  Out-File -Encoding utf8 data/m05/pico-wrong-ca.txt
Get-Content data/m05/pico-wrong-ca.txt
```

- [ ] Output has `M04 result=FAIL`, `M04 category=tls` and an error containing `not correctly signed by the trusted CA`.
- [ ] The subscriber received nothing.
- [ ] `M04 utc_time` is the correct UTC time, so the failure is not a clock problem.

The output lines start with `M04` because the M05 tests reuse the M04 client.

## 3. Hostname/IP mismatch is rejected (Pico, temporary 8884 listener)

The Pico connects by IP, and `umqtt.simple` always checks the certificate against the address it connects to. `mqtt_tls.py` also refuses a `TLS_SERVER_HOSTNAME` that differs from `MQTT_HOST`. So the mismatch is tested from the broker side instead: a second Mosquitto instance on **8884**, configured by [`broker/m05-wrong-san.example.conf`](../broker/m05-wrong-san.example.conf), presents a certificate signed by the **real** lab CA whose SAN is only `DNS:m05-absent-san.invalid`. The chain is valid, and only the identity is wrong.

### 3.1 Create the wrong-SAN certificate

The CA key prompts for its passphrase. Files go to gitignored `broker/local/`. Nothing existing is overwritten.

```powershell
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

- [ ] Issuer is `CN=iot-group3-ca`, and the SAN is only `DNS:m05-absent-san.invalid`.
- [ ] The first `verify` prints `OK`: the chain is valid.
- [ ] The second `verify` prints `error 64 ... IP address mismatch`.

### 3.2 Temporarily open TCP 8884 to the lab subnet only (administrator PowerShell)

These rules mirror the 8883 policy in [`set_lab_firewall.ps1`](../broker/set_lab_firewall.ps1): allow the lab subnet on the Private profile, and explicitly block every other source, in case a broad Mosquitto program rule exists.

```powershell
New-NetFirewallRule -Name 'iot-group3-m05-temp-allow-8884' -DisplayName 'IoT Group 3 M05 TEMP - allow TCP 8884 lab' `
  -Direction Inbound -Action Allow -Profile Private -Protocol TCP -LocalPort 8884 `
  -RemoteAddress '192.168.8.0/24' -EdgeTraversalPolicy Block
New-NetFirewallRule -Name 'iot-group3-m05-temp-block-8884' -DisplayName 'IoT Group 3 M05 TEMP - block TCP 8884 outside lab' `
  -Direction Inbound -Action Block -Profile Any -Protocol TCP -LocalPort 8884 -EdgeTraversalPolicy Block `
  -RemoteAddress '0.0.0.0-126.255.255.255','128.0.0.0-192.168.7.255','192.168.9.0-255.255.255.255','::2-ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff'
```

### 3.3 Start the listener and confirm the PC also rejects it

In a separate window from the repository root (leave the 8883 broker running):

```powershell
& "C:\Program Files\Mosquitto\mosquitto.exe" -c broker/m05-wrong-san.example.conf
```

Expect `Opening ipv4 listen socket on port 8884.` Then, from a client window with `$MqttUser` and `$MqttPassword` set:

```powershell
mosquitto_sub -d -h 192.168.8.248 -p 8884 -t 'iot/group3/setup-test' -C 1 -W 10 `
  --cafile broker/local/ca.crt -u $MqttUser -P $MqttPassword
$LASTEXITCODE
```

- [ ] The output contains `certificate verify failed`, and the exit code is nonzero. This shows the listener is reachable and the failure is about identity, not the network.

### 3.4 Run the Pico against 8884

```powershell
& $mp connect COM8 exec "import config; config.MQTT_PORT=8884; import mqtt_tls; mqtt_tls.main()" 2>&1 |
  Out-File -Encoding utf8 data/m05/pico-wrong-hostname.txt
Get-Content data/m05/pico-wrong-hostname.txt
```

- [ ] Output has `M04 result=FAIL`, `M04 category=tls` and an error containing `does not match with the expected CN`. Mbed TLS uses this "CN" wording for any name or IP mismatch, including SAN.
- [ ] The 8884 broker window may log `tls alert bad certificate`. Record it if present.

If the category is `connection` or `timeout`, check the firewall rules and the listener, then repeat. That result does **not** count as a rejection.

### 3.5 Clean up (administrator PowerShell for the rules)

Stop the 8884 broker with Ctrl+C, then:

```powershell
Remove-NetFirewallRule -Name 'iot-group3-m05-temp-allow-8884','iot-group3-m05-temp-block-8884'
Get-NetFirewallRule -Name 'iot-group3-m05-temp-*' -ErrorAction SilentlyContinue
Get-NetTCPConnection -LocalPort 8884 -State Listen -ErrorAction SilentlyContinue
```

- [ ] Both `Get-` commands print nothing: the rules are gone, and nothing is listening on 8884.

## 4. Capture the Pico↔broker flow and check for plaintext

This capture is the positive run: a normal, verified Pico publish over 8883. It is taken on the broker PC's Wi-Fi adapter, which receives the Pico's traffic. As in the plan, PC capture is a measurement proxy for an on-path observer.

### 4.1 Find the interface and start the capture

```powershell
tshark -D
$If = Read-Host 'Number of the Wi-Fi interface carrying 192.168.8.248'
tshark -i $If -f 'host 192.168.8.101 and tcp port 8883' -a duration:120 -w data/m05/pico-tls.pcapng
```

Npcap may require an administrator window. The capture stops after 120 s.

### 4.2 Run the normal Pico publish during the capture

With the subscriber running in another window, and the capture running:

```powershell
& $mp connect COM8 run pico/mqtt_tls.py 2>&1 | Out-File -Encoding utf8 data/m05/pico-positive.txt
Get-Content data/m05/pico-positive.txt
```

- [ ] `M04 result=PASS`, and the subscriber shows the same `payload` line. Save the subscriber output as `data/m05/subscriber.txt`.
- [ ] Note the `payload=` value. Its last word is the random nonce searched for below.

### 4.3 Check the capture

```powershell
$pcap = 'data/m05/pico-tls.pcapng'
tshark -r $pcap -q -z conv,tcp
(tshark -r $pcap -Y 'tls.handshake.type == 1' | Measure-Object -Line).Lines   # ClientHello: expect >= 1
(tshark -r $pcap -Y 'tls.record.content_type == 23' | Measure-Object -Line).Lines   # encrypted application data: expect >= 1
(tshark -r $pcap -Y 'mqtt' | Measure-Object -Line).Lines   # MQTT dissected in clear: expect 0
tshark -r $pcap -Y 'tls.handshake.type == 2' -T fields -e tls.handshake.version -e tls.handshake.extensions.supported_version
```

The last command shows the negotiated TLS version: `0x0303` = TLS 1.2. If the second field shows `0x0304`, it is TLS 1.3.

Then search the raw bytes of every frame for strings that would reveal MQTT content. Searching for byte strings avoids PowerShell 5.1 quoting problems with `"` inside display filters:

```powershell
function Count-Plaintext([string]$Text) {
  $hex = ([Text.Encoding]::UTF8.GetBytes($Text) | ForEach-Object { '{0:x2}' -f $_ }) -join ':'
  (tshark -r $pcap -Y "frame contains $hex" | Measure-Object -Line).Lines
}
$Nonce = Read-Host 'Payload nonce (last word of payload=)'
[ordered]@{
  'topic iot/group3'     = Count-Plaintext 'iot/group3'
  'MQTT protocol name'   = Count-Plaintext 'MQTT'
  'payload prefix M04 '  = Count-Plaintext 'M04 '
  'payload nonce'        = Count-Plaintext $Nonce
  'client id'            = Count-Plaintext 'pico-w-sensor-01'   # use your MQTT_CLIENT_ID
  'MQTT username'        = Count-Plaintext $MqttUser             # value is not printed
  'CA name (control)'    = Count-Plaintext 'iot-group3-ca'
} | Format-Table -AutoSize | Out-File -Encoding utf8 data/m05/plaintext-search.txt
Get-Content data/m05/plaintext-search.txt
```

- [ ] One TCP conversation, `192.168.8.101` ↔ `192.168.8.248:8883`.
- [ ] ClientHello ≥ 1, application data ≥ 1, `mqtt` = 0.
- [ ] Topic, `MQTT`, `M04 `, nonce, client ID and username all have count **0**.
- [ ] **Positive control:** with TLS 1.2, the broker certificate is sent unencrypted, so `CA name (control)` must be **> 0**. That proves the search would find a string that is present. With TLS 1.3 the certificate is encrypted and the control is 0: record that no in-capture positive control was available.

Do not commit the `.pcapng`. It stays in ignored `data/`.

## 5. Evidence and firmware/client record

Fill this in from the actual outputs. Remove passwords before sharing any file.

| Item | Observed value |
|---|---|
| Firmware (`M04 firmware=`) | |
| Mbed TLS (`M04 mbedtls=`) | |
| `umqtt.simple` (`M04 umqtt_simple=`) | |
| TLS client settings | `ssl.SSLContext(PROTOCOL_TLS_CLIENT)`, `verify_mode = CERT_REQUIRED`, CA `certs/ca.der`, `server_hostname = MQTT_HOST` (`192.168.8.248`), `TIME_SOURCE = ` |
| Negotiated TLS version (4.3) | |
| TShark / Npcap | |
| Git revision (`data/m05/revision.txt`) | |

| Case | Expected | Observed | Evidence (ignored `data/m05/`) |
|---|---|---|---|
| Positive publish + subscriber receipt | `result=PASS`, same payload | | `pico-positive.txt`, `subscriber.txt` |
| Untrusted CA | `category=tls`, "not correctly signed" | | `pico-wrong-ca.txt` |
| Wrong-SAN cert, PC check | `certificate verify failed` | | (console) |
| Wrong-SAN cert, Pico | `category=tls`, "does not match" | | `pico-wrong-hostname.txt`, `wrong-san-cert-check.txt` |
| Plaintext search | all 0, control as in 4.3 | | `plaintext-search.txt`, `pico-tls.pcapng` |

## 6. Milestone acceptance

- [ ] Untrusted CA and hostname/IP mismatch were both rejected on the Pico with `category=tls` (sections 2 and 3).
- [ ] The capture shows only TLS on 8883, and no topic, payload or MQTT strings (section 4).
- [ ] Positive and negative evidence and the firmware/client record are saved (section 5), and the temporary 8884 rules are removed (3.5).
- [ ] Update the [milestone tracker](implementation_milestones.md) M05 entry and the Phase 0 count only after all boxes above are observed.

**Not covered by M05:** expired-certificate rejection on the Pico. It was shown only in the [M04 simulation](M04-pi.md#2-simulation-no-hardware). Run it on the Pico only if the team wants it.

## Preparation check (simulation only, 2026-12-05)

Not hardware evidence. On macOS, with throwaway files on loopback and the unchanged M04 client `pico/mqtt_tls.py` under the MicroPython Unix port (v1.29.0, Mbed TLS 3.6.6, umqtt.simple 1.8.1, Mosquitto 2.1.4, OpenSSL 3.6.3):

- The section 3.1 commands produced a certificate that `openssl verify` accepts for `m05-absent-san.invalid` and rejects for `192.168.8.248` (error 64).
- `broker/m05-wrong-san.example.conf`, with only its listen address changed to `127.0.0.1`, started on 8884. The client got `category=tls` ("does not match with the expected CN"). `mosquitto_sub -d` reported `certificate verify failed`, and the broker logged `tls alert bad certificate`.
- The in-memory `TLS_CA_FILE` override from section 2 gave `category=tls` ("not correctly signed by the trusted CA").
- Normal runs before and after the negative cases returned `result=PASS`.

Not tested: `mpremote exec` on the Pico, the Pico firmware (v1.26.1, Mbed TLS 3.6.2), Windows firewall commands, and TShark capture and search.

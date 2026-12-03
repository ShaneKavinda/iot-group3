# M03 Checklist — Bring Up the Authenticated TLS Broker

**Source:** [M03 in the milestone tracker](implementation_milestones.md) and [implementation plan](iot_inference_defense_implementation_plan.md) (sections 3, 10 (Phase 0), and 14).
**Done when:** Broker configuration and a successful PC client exchange are recorded without exposing secrets.
**Depends on:** M01.
**Feeds:** M04 (Pico connectivity) and M05 (TLS security gate).
**Owner:** Codex with user-provisioned lab credentials and hardware.
**Status:** Complete — authenticated PC MQTT/TLS exchange and negative checks passed; effective firewall policy verified and Pico LAN reachability retested on 2026-12-03. Firewall verification is policy inspection, not an external off-subnet penetration test.

> Check each box only when the task is actually complete. Record the actual PC LAN address, certificate subject/SAN, and client output you observe (not the expected values). Keep the CA, broker certificate, private key, and password file as local secrets: they are gitignored and referenced via evidence links, never committed. Never leave the broker listener reachable outside the lab subnet.

## 1. Record PC network address and reachability

- [x] Record the PC's LAN IP and confirm the broker host is reachable from the Pico W's Wi-Fi network, not only loopback.
- [x] Record the Wi-Fi SSID and that the Pico connects to the lab AP (see M04 for device-side verification).
- [x] Record the intended broker hostname/IP that the Pico will connect to; the certificate SAN must match this value exactly.

## 2. Generate the lab CA and broker certificate

- [x] Create a lab CA (self-signed) using the available OpenSSL (v3.6.3, per the toolchain record).
- [x] Create a broker server certificate signed by the CA, with a Subject Alternative Name matching the actual PC hostname/IP the Pico uses. Common Name matching alone is not sufficient for modern TLS clients.
- [x] Store the CA certificate, broker cert, broker key, and CA key in `broker/local/` (gitignored). Record their private locations in the evidence record; do not commit them.

## 3. Configure the authenticated TLS listener

- [x] Copy `broker/mosquitto.example.conf` to `broker/mosquitto.local.conf` and replace relative paths with the actual absolute paths to the CA, cert, key, and password file.
- [x] Set `listener 8883 0.0.0.0`, `allow_anonymous false`, `password_file` (with a lab password), `cafile`, `certfile`, `keyfile`, `tls_version tlsv1.2`, `persistence false`, and `log_dest stdout`.
- [x] Start the broker and confirm it binds to 8883 and starts the TLS listener successfully (reported listening socket and verified live TLS handshake; startup log not captured).

## 4. Restrict firewall access to the lab subnet

- [x] Restrict inbound port 8883 to the local lab subnet only; the broker must not be reachable from the internet or other networks. An explicit all-profile block excludes off-subnet sources, preserving local loopback; verified in ActiveStore on 2026-12-03.
- [x] Record the firewall rules so they can be reproduced (see `broker/set_lab_firewall.ps1` and the network record).

## 5. Verify a PC TLS client can authenticate, publish, and subscribe

- [x] Run a PC-side MQTT client that connects to the broker over TLS with the lab CA as the trust anchor and the expected server hostname.
- [x] Publish a test message on a lab topic and subscribe to it from a second client; confirm the message is delivered.
- [x] Verify that a connection using the wrong CA, or a hostname that does not match the certificate SAN, is rejected.
- [x] Record the successful and failed client outputs.

### 5.1 PC client implementation checklist

**Scope:** Implement a bounded broker-validation tool in `pc/check_broker.py`
using the pinned `paho-mqtt` dependency. It must prove authenticated,
verified TLS and a real MQTT exchange against the lab broker. Continuous
telemetry validation and storage remain M08 work. The client and host tests
are implemented; observed lab results are recorded below.

**Configuration and interface**

- [x] Load the `mqtt` section of ignored `pc/config.local.json`; support an explicit config-file path without embedding credentials in command-line arguments.
- [x] Validate host, TCP port, username/password, readable CA file, and QoS. Reject unchanged example placeholders and disabled server-identity verification before connecting.
- [x] Resolve the configured CA path relative to the repository root, consistent with `broker/local/ca.crt` in the example; report missing files clearly.
- [x] Use a dedicated setup topic such as `iot/group3/setup-test`, separate from sensor telemetry. Allow a topic override and use QoS 0 by default.
- [x] Define a finite connection/exchange timeout in seconds and document the intended invocation once the script exists.

**TLS and MQTT connection lifecycle**

- [x] Verify the installed Paho 2.2.0 API against local package references and official documentation before implementing client construction, callbacks and network-loop handling.
- [x] Require TLS 1.2 or newer, trust the configured lab CA, and enforce certificate-chain and hostname/IP verification. Do not provide an insecure fallback or require broker private keys on clients.
- [x] Configure MQTT username/password authentication for two clients with distinct client IDs: one subscriber and one publisher.
- [x] Start network processing for both clients and require successful MQTT connection acknowledgements before proceeding; a TCP/TLS handshake alone is insufficient.
- [x] Subscribe first and wait for a successful subscription acknowledgement before publishing.
- [x] Publish a unique per-run test payload without retention; pass only when the subscriber receives the exact topic and payload for that run.
- [x] Bound waits for connection, subscription, publication and receipt. Treat authentication refusal, rejected subscriptions, disconnects, TLS errors and timeouts as failures.
- [x] Disconnect both clients and stop their network processing on success, failure and Ctrl+C; avoid indefinite reconnect attempts during this setup check.

**Diagnostics and evidence**

- [x] Return exit code 0 only for a complete exchange, nonzero for failure; distinguish configuration, TLS, authentication and message-exchange failures.
- [x] Print a concise sanitized summary with broker host/port, topic, QoS, UTC timestamps, certificate-verification status and exchange result. Never log passwords or private keys.
- [x] Allow evidence to be saved under ignored `data/`, recording actual Python/Paho versions and commands with secret values omitted.

**Verification and acceptance**

- [x] Add host tests for invalid configuration and meaningful lifecycle failures, including connection refusal, failed subscription, timeout and cleanup. Keep fake-client tests distinct from live broker evidence.
- [x] Run a successful exchange against the actual M03 broker using `localhost`, then its LAN IP `192.168.8.248`, with matching SAN verification enabled.
- [x] Confirm wrong-password and anonymous connections fail; use temporary test configurations without changing working credentials.
- [x] Confirm an unrelated CA and a hostname absent from the certificate SAN fail certificate validation against the live broker, rather than merely timing out or failing DNS resolution.
- [x] Confirm an unreachable broker fails within the configured timeout and a later valid run succeeds after negative tests.
- [x] Run Python syntax checks and the relevant host tests, then save sanitized success/failure outputs and update section 5 only for checks actually observed.

Run from the repository root after filling `pc/config.local.json`:

```powershell
.\.venv\Scripts\python.exe -B pc/check_broker.py --timeout 15 --evidence data/m03/pc-client.json
```

Optional arguments: `--config <private-json-path>`, `--topic <setup-topic>`,
and `--qos 0|1|2`. CA paths are repository-relative; explicit config and
evidence paths are relative to the working directory. The timeout bounds
network work, including DNS/TLS, in a spawned worker; process startup and
bounded cleanup add a small overhead. Network processing uses Paho's manual
`loop()` without background threads or automatic reconnect. Normal paths
disconnect both clients; a blocked worker is terminated at the deadline.
The installed Paho 2.2.0 signatures, callbacks, TLS and disconnect source
were checked against the [official client reference](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html).

## 6. Milestone acceptance

- [x] Record the broker configuration (with secrets redacted) and the CA/certificate fingerprints in the evidence record.
- [x] Record the actual PC LAN IP, hostname/SAN used, and the firewall rule in the [hardware/network record](m03_network_record.md).
- [x] Update the milestone tracker to mark M03 complete once the PC client exchange passes and secrets are uncommitted.
- [x] Commit reviewed source/documentation changes; keep keys, certificates, password file, and captures gitignored.

Host regression checks (no connected board needed):

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

## Evidence recorded on 2026-12-03

### Network and listener

- Lab Wi-Fi SSID: `OrangeMango` (reported PC Wi-Fi profile; Pico connected to lab Wi-Fi).
- PC/broker: `192.168.8.248`; Pico: `192.168.8.101`.
- User-reported PC listener: `0.0.0.0:8883`, state `Listen`.
- User-provided Pico output, also shown in [the Thonny screenshot](m03.png):

  ```text
  Already connected to Wi-Fi.
  Pico IP: 192.168.8.101
  Resolved 192.168.8.248 -> ['192.168.8.248']
  Reachable: 192.168.8.248:8883 (TCP connection OK)
  Result: OK
  ```

This verifies physical Pico TCP reachability only. `pico/check_broker.py` does
not perform TLS validation, MQTT authentication, or publication.

### Certificates and configuration

Local file presence and Git ignore rules were verified for
`broker/mosquitto.local.conf` and `broker/local/{ca.crt,ca.key,broker.crt,broker.key,passwd}`.
The inspected local configuration matches the example's directives, with
absolute paths to those runtime files. Sanitized configuration (`<REPO>`
means the absolute checkout path):

```text
listener 8883 0.0.0.0
allow_anonymous false
password_file <REPO>/broker/local/passwd
cafile <REPO>/broker/local/ca.crt
certfile <REPO>/broker/local/broker.crt
keyfile <REPO>/broker/local/broker.key
tls_version tlsv1.2
persistence false
log_dest stdout
```

- CA subject/issuer: `CN=iot-group3-ca`.
- Broker subject: `CN=localhost`; issuer: `CN=iot-group3-ca`.
- Broker SAN: `DNS:localhost`, `IP:127.0.0.1`, `IP:192.168.8.248`.
- Broker validity: 2026-12-03 14:16:25 UTC to 2029-03-07 14:16:25 UTC.
- CA SHA-256 fingerprint: `89:3A:CB:FD:28:3F:E5:76:46:F9:92:B3:7B:3C:C5:F1:78:B4:E2:2A:3F:6D:CE:BE:B7:EE:D5:8C:9F:21:EB:53`.
- Broker SHA-256 fingerprint: `2A:C5:AC:DA:38:65:55:E7:87:42:C7:EA:DF:66:7C:4A:30:B9:45:70:6B:3E:60:7B:93:E8:79:4E:31:E6:73:A1`.

`openssl verify -CAfile broker/local/ca.crt -purpose sslserver -verify_ip 192.168.8.248 broker/local/broker.crt`
returned `broker/local/broker.crt: OK`. A live PC TLS handshake to
`127.0.0.1:8883`, trusting this CA and verifying `localhost`, succeeded
with TLS 1.3. On Mosquitto 2.x, `tls_version tlsv1.2` sets a minimum.
The handshake did not authenticate an MQTT user or exchange messages.

### Firewall reproduction and completed verification

The initial PC Wi-Fi profile was Public. These troubleshooting commands
were provided before the successful Pico retry (administrator PowerShell):

```powershell
Set-NetConnectionProfile -InterfaceIndex 3 -NetworkCategory Private
Set-NetFirewallRule -DisplayName 'Mosquitto TLS (lab subnet)' `
  -Enabled True -Profile Private -RemoteAddress '192.168.8.0/24'
```

The [setup guide](mosquitto_setup_guide.md) defines the allow rule as inbound
TCP port 8883. Elevated inspection confirmed Wi-Fi interface 3 is Private,
with `192.168.8.248/24`. All firewall profiles are enabled and `netsh
advfirewall show allprofiles` reports `BlockInbound,AllowOutbound`.
Initial sandbox inspection failed with `Access denied`; elevated inspection
and an administrator policy update subsequently succeeded.

To resolve the reported broad-allow ambiguity without changing unrelated
application rules, [set_lab_firewall.ps1](../broker/set_lab_firewall.ps1)
installed `iot-group3-m03-block-outside-lab`: inbound TCP 8883, Block, all
profiles, with these remote source ranges:

```text
0.0.0.0-126.255.255.255
128.0.0.0-192.168.7.255
192.168.9.0-255.255.255.255
::2-ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff
```

These exclude `192.168.8.0/24` and local loopback. Non-loopback IPv6 is
blocked because this lab provisions IPv4 network access. The existing lab
allow rule remains Private, TCP 8883, remote `192.168.8.0/24`.
Explicit blocks take precedence over ordinary allow rules; no enabled
inbound authenticated bypass rules were found. See [Microsoft's rule precedence](https://learn.microsoft.com/en-us/windows/security/operating-system-security/network-security/windows-firewall/rules)
and [New-NetFirewallRule reference](https://learn.microsoft.com/en-us/powershell/module/netsecurity/new-netfirewallrule).

Reproduce on this lab PC from administrator PowerShell:

```powershell
.\broker\set_lab_firewall.ps1
```

The script checks this PC's lab address/profile and saves the observed
ActiveStore rules to [firewall-verified.json](../data/m03/firewall-verified.json).
Profile and candidate-rule snapshots are also under ignored `data/m03/`.
After the update, physical Pico `192.168.8.101` reached the broker on TCP
8883 successfully via COM8: [live output](../data/m03/pico-after-firewall.txt).
PC localhost/LAN MQTT exchanges and all negative cases below passed again.
No independent external/off-subnet probe was performed. A listening address
such as `0.0.0.0:8883` does not display firewall remote-address restrictions.

### PC client verification on 2026-12-03

Verified with CPython **3.14.3**, Paho MQTT **2.2.0**, topic
`iot/group3/setup-test`, QoS **0**, and a **5-second** network timeout:

| Actual lab check | Observed result | Ignored evidence |
| --- | --- | --- |
| `localhost:8883` | Authenticated exchange passed; peer verified; exact message received | [localhost](../data/m03/lab-localhost.json) |
| `192.168.8.248:8883` | Authenticated exchange passed; peer verified; exact message received | [LAN](../data/m03/lab-lan.json) |
| Wrong password | MQTT authentication refused | [password](../data/m03/lab-wrong-password.json) |
| Anonymous Mosquitto client | Authentication refused | [anonymous](../data/m03/lab-anonymous.json) |
| Unrelated CA | TLS certificate validation failed | [CA](../data/m03/lab-wrong-ca.json) |
| Absent SAN name | Certificate hostname mismatch, OpenSSL verification code **62** | [hostname](../data/m03/lab-wrong-hostname.json) |
| Unreachable local TCP port | Connection failed within the timeout | [unreachable](../data/m03/lab-unreachable.json) |
| Valid LAN exchange after negative checks | Passed | [recovery](../data/m03/lab-recovery.json) |

The wrong-hostname check used Python TLS directly, connecting to the actual
LAN IP while supplying `server_hostname="m03-absent-san.invalid"`. It failed
certificate validation, without DNS lookup for that name. Anonymous testing
used Mosquitto with an empty client configuration. Other cases ran
`pc/check_broker.py` using temporary ignored JSON configurations. Working
credentials and broker settings were not changed by these tests.

All **35 host tests passed**, including the three opt-in integration tests
with an isolated temporary TLS broker. These cover QoS 0/1/2, authentication
and certificate rejection, an unresponsive TLS peer, timeout recovery, plus
simulated configuration, subscription, disconnect and cleanup failures.
Python syntax checks passed for the client and both PC test modules.
See [local test output](../data/m03/pc-client-tests-verified.txt).
To include the temporary broker tests, set `$env:MQTT_INTEGRATION_TESTS='1'`
before the host regression command; OpenSSL and Mosquitto tools are required.

Evidence files are intentionally ignored and available only in this checkout.
The guide's earlier temporary loopback tests are separate from this lab
deployment. M03 acceptance is complete; see the network record and milestone
tracker. Secrets and local captures remain excluded from Git.

## 7. References

- [Mosquitto `mosquitto.conf` reference](https://mosquitto.org/man/mosquitto-conf-5.html) — `listener`, `allow_anonymous`, `password_file`, `cafile`, `certfile`, `keyfile`, `tls_version`, `persistence`, `log_dest`.
- [Mosquitto TLS cheat sheet](https://mosquitto.org/man/mosquitto-tls-7.html) — creating the x509 CA and broker certificates.
- [Mosquitto authentication methods](https://mosquitto.org/documentation/authentication-methods/) — `allow_anonymous` and password-based authentication.
- [Mosquitto main documentation](https://mosquitto.org/documentation/).

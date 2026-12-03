# M03 hardware and network record

Verified on 2026-12-03. Full certificate fingerprints, sanitized broker
configuration and client acceptance results are in [M03-pi.md](M03-pi.md).

| Item | Observed value |
| --- | --- |
| Lab SSID | OrangeMango (previously recorded) |
| Broker PC | 192.168.8.248/24, Wi-Fi interface 3, Private profile |
| Lab subnet | 192.168.8.0/24 |
| Pico W | 192.168.8.101; live COM8 TCP reachability rerun after firewall update |
| Listener | Mosquitto, 0.0.0.0:8883, C:\Program Files\Mosquitto\mosquitto.exe |
| Certificate subject / issuer | CN=localhost / CN=iot-group3-ca |
| Certificate SAN | DNS:localhost, IP:127.0.0.1, IP:192.168.8.248 |
| Client identities verified | localhost and 192.168.8.248 |
| PC client | CPython 3.14.3, Paho MQTT 2.2.0; setup topic iot/group3/setup-test |
| Authentication | Username/password required; wrong-password and anonymous clients rejected |
| TLS | Lab CA trusted; certificate chain and SAN required; unrelated CA and absent SAN rejected |

The effective Windows firewall policy was inspected outside the sandbox.
All profiles are enabled, with BlockInbound/AllowOutbound defaults.
`Mosquitto TLS (lab subnet)` allows inbound TCP 8883 on Private networks
from 192.168.8.0/24. `iot-group3-m03-block-outside-lab` explicitly blocks
TCP 8883 from all other non-loopback source addresses on every profile.
No enabled inbound authenticated bypass rules were found.

The policy was applied with [set_lab_firewall.ps1](../broker/set_lab_firewall.ps1).
It is specific to this PC's address, interface and existing allow-rule ID;
review these before using it on a different deployment.
The block takes precedence over ordinary broad allow rules, leaving
unrelated Windows application rules intact.

Evidence, local and gitignored:

- [Effective rules](../data/m03/firewall-verified.json)
- [Firewall profiles](../data/m03/firewall-profiles.txt)
- [Candidate rules](../data/m03/firewall-candidates.json)
- [Live Pico TCP check after firewall update](../data/m03/pico-after-firewall.txt)
- [Authenticated LAN exchange after negative checks](../data/m03/lab-recovery.json)

Policy inspection verifies the configured source restriction. No independent
external/off-subnet probe was performed. PC-local connections alone do not
test inbound filtering; the physical Pico check confirms allowed LAN access.
This records M03 acceptance, not Pico MQTT/TLS validation (M04/M05).

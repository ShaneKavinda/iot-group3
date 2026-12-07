# Setting Up the Mosquitto MQTT Broker (PC)

This guide covers setting up the local Mosquitto broker on the PC host,
matching the project configuration in `broker/mosquitto.example.conf`:
a TLS listener on port **8883** with password authentication, used by the
Pico W firmware in `pico/`.

The broker runs on the PC (not the Pico). All commands below are for
Windows PowerShell, in the repository root unless noted otherwise.

This procedure prepares M03; it does not mark the milestone complete.
See the [M03 acceptance checklist](M03-pi.md). The current Pico startup
code checks TCP reachability and reads the sensor; it does not yet publish
MQTT or validate TLS. Those checks belong to M04/M05.

## Prerequisites: install tools and choose the network

Install the broker and command-line clients using the official
[Windows installer](https://mosquitto.org/download/). Commands below use
the default installation directory. Install OpenSSL 3.x separately, or
use the binary supplied by Git for Windows if present:

```powershell
$env:Path += ';C:\Program Files\Mosquitto'
# Only needed if OpenSSL is not already on PATH:
# $env:Path += ';C:\Program Files\Git\mingw64\bin'
mosquitto -h
openssl version
Get-Command mosquitto, mosquitto_passwd, mosquitto_sub, mosquitto_pub, openssl
```

`mosquitto -h` prints the installed version without starting a broker.
The examples target Mosquitto 2.x and OpenSSL 3.x; command options were
checked against installed Mosquitto 2.1.4 and OpenSSL 3.6.3.

Guide validation: PowerShell blocks parsed successfully, and temporary
certificates supported a local authenticated TLS publish/subscribe exchange.
Wrong-password, anonymous and wrong-CA client attempts were rejected;
offline certificate checks rejected an unrelated CA and mismatched hostname.
These checks used an isolated loopback listener, not the lab firewall,
Windows service, hosts-file test, or a physical Pico.

List IPv4 addresses and select the adapter connected to the Pico's lab AP:

```powershell
Get-NetIPConfiguration
Get-NetIPAddress -AddressFamily IPv4 | Select-Object InterfaceAlias, IPAddress, PrefixLength
$BrokerIp = Read-Host 'PC IPv4 address on the lab network'
$MqttUser = Read-Host 'MQTT username (no colon)'
```

Do not select loopback, a VPN, or a disconnected adapter. Keep the PC IP
stable (for example with a DHCP reservation); changing it requires a new
server certificate and client configuration. The Pico connects to this
LAN IP, never `localhost`, which would refer to the Pico itself.

PowerShell continuation uses a backtick as the last character on a line,
with no trailing spaces. Check `$LASTEXITCODE` immediately after each
native tool command; stop and fix any nonzero result.

## Step 1: Prepare the broker configuration

### 1.1 Create the local config file

Copy the template to the local configuration file used at runtime:

```powershell
if (-not (Test-Path broker/mosquitto.local.conf)) {
    Copy-Item broker/mosquitto.example.conf broker/mosquitto.local.conf
}
```

The relative paths in the template resolve when the broker is started
from the repository root. If the broker will run as a Windows service,
replace them with absolute paths (see Step 3).

### 1.2 Generate the TLS certificates and CA

The broker needs a root CA, and a server certificate signed by it that
is valid for both `localhost` and the PC's LAN IP (the Pico connects by IP).

Create the broker-local directory and generate the CA (a self-signed
root, valid for 3650 days). Run certificate generation only for a new
setup: do not overwrite existing keys/CA, which would invalidate clients'
trust. The CA key prompts for an encryption passphrase; keep it private.

```powershell
New-Item -ItemType Directory -Force broker/local | Out-Null

openssl req -x509 -newkey rsa:2048 -sha256 -days 3650 `
  -keyout broker/local/ca.key -out broker/local/ca.crt `
  -subj '/CN=iot-group3-ca' `
  -addext 'basicConstraints=critical,CA:TRUE' `
  -addext 'keyUsage=critical,keyCertSign,cRLSign'
```

Generate the broker server key, CSR, and certificate signed by the CA.
Write a valid OpenSSL extension file using the selected LAN IP:

```powershell
@"
[server_cert]
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:localhost,IP:127.0.0.1,IP:$BrokerIp
"@ | Set-Content -Encoding ascii broker/local/san.txt
```

Generate the server key, CSR, and signed certificate (825-day validity).
The server key is unencrypted so Mosquitto can start unattended; restrict
its filesystem access to the broker account and administrators.

```powershell
openssl req -new -newkey rsa:2048 -noenc -sha256 `
  -keyout broker/local/broker.key -out broker/local/broker.csr `
  -subj '/CN=localhost'

openssl x509 -req -in broker/local/broker.csr `
  -CA broker/local/ca.crt -CAkey broker/local/ca.key -CAcreateserial `
  -sha256 -days 825 -out broker/local/broker.crt `
  -extfile broker/local/san.txt -extensions server_cert
```

Verify the certificate is valid and contains both SAN entries:

```powershell
openssl x509 -in broker/local/broker.crt -noout -subject -dates -ext subjectAltName
openssl verify -CAfile broker/local/ca.crt -purpose sslserver -verify_hostname localhost broker/local/broker.crt
openssl verify -CAfile broker/local/ca.crt -purpose sslserver -verify_ip $BrokerIp broker/local/broker.crt
```

Both verification commands should print `broker/local/broker.crt: OK`.
Copy only the public CA certificate to clients (Step 6). The password
hash file, CA key, and server key stay on the PC; clients use the actual
username/password, not the hash file.

Note: do not commit `broker/local/` — it contains private keys and the
password hash, and is git-ignored.

### 1.3 Create the password file

Create the password file using the Mosquitto tool from the Windows install
(prompted for the password, which is then salted and hashed in the file):

```powershell
if (Test-Path broker/local/passwd) {
    mosquitto_passwd broker/local/passwd $MqttUser
} else {
    mosquitto_passwd -c broker/local/passwd $MqttUser
}
```

Use the same username in both clients. `-c` overwrites an existing file;
omit it when adding users or changing passwords. Restart the foreground
broker after password changes. Verify the file exists without printing hashes:

```powershell
Test-Path broker/local/passwd
```

The file should contain one line in the form `username:passwordhash`.

## Step 2: Restrict Windows Firewall access to the lab subnet

Allow TCP 8883 only from the lab subnet (the subnet containing the Pico's
IP), not from the internet or other networks. Run the following in an
**administrator PowerShell** window before starting the listener. Choose
the actual subnet from the adapter's address/prefix; the example is not
necessarily your subnet. Use the Private profile only on a trusted lab
network and confirm it with `Get-NetConnectionProfile`.

```powershell
New-NetFirewallRule -DisplayName 'Mosquitto TLS (lab subnet)' `
  -Direction Inbound -Protocol TCP -LocalPort 8883 `
  -RemoteAddress '192.168.1.0/24' -Profile Private -Action Allow
```

Replace `192.168.1.0/24` with the actual lab subnet. Confirm the rule
is active:

```powershell
Get-NetFirewallRule -DisplayName "Mosquitto TLS (lab subnet)" | Select-Object DisplayName, Enabled, Direction, Action
Get-NetFirewallRule -DisplayName "Mosquitto TLS (lab subnet)" | Get-NetFirewallAddressFilter
Get-NetFirewallRule -DisplayName "Mosquitto TLS (lab subnet)" | Get-NetFirewallPortFilter
```

Inspect existing inbound allow rules for Mosquitto or port 8883 in Windows
Defender Firewall with Advanced Security. Disable or narrow any broader
rule: adding a narrow allow rule does not override another broad allow.
Keep the firewall enabled, retain default inbound blocking, and do not
configure router port forwarding. This is a lab-only listener.

For the recorded M03 deployment (`192.168.8.248/24`, interface 3),
[set_lab_firewall.ps1](../broker/set_lab_firewall.ps1) adds an explicit
off-subnet TCP 8883 block while retaining the Private lab-subnet allow.
Run it as administrator only after reviewing its deployment-specific values.
The [network record](m03_network_record.md) describes the effective policy,
post-update Pico reachability and verification limits.

## Step 3: Configure the broker

1. Edit `broker/mosquitto.local.conf` (created in Step 1.1). For
   development from the repository
   root, the relative paths in the template work as-is. If running the
   broker as a Windows service (or from another working directory), replace
   the relative paths with absolute ones, e.g.:

   ```
   listener 8883 0.0.0.0
   allow_anonymous false
   password_file C:\path\to\iot-group3\broker\local\passwd
   cafile C:\path\to\iot-group3\broker\local\ca.crt
   certfile C:\path\to\iot-group3\broker\local\broker.crt
   keyfile C:\path\to\iot-group3\broker\local\broker.key
   tls_version tlsv1.3
   persistence false
   log_dest stdout
   ```

2. Key settings (units/behaviour):

   | Setting | Value | Meaning |
   |---|---|---|
   | `listener` | `8883 0.0.0.0` | Accept TLS connections on port 8883 on all interfaces |
   | `allow_anonymous` | `false` | Require password authentication |
   | `password_file` | `broker/local/passwd` | File with `username:hash` lines |
   | `cafile` / `certfile` / `keyfile` | `broker/local/*.crt`, `broker/local/broker.key` | TLS certificates; the client must trust the CA |
   | `tls_version` | `tlsv1.3` | Minimum TLS 1.3 on Mosquitto 2.x; TLS 1.2 clients are rejected (policy updated 2026-12-07) |
   | `persistence` | `false` | Do not write the queue to disk (lab usage) |
   | `log_dest` | `stdout` | Log to the console instead of a file |

3. The broker will not start until the files referenced in the config
   exist: `broker/local/passwd`, `ca.crt`, `broker.crt`, and `broker.key`.

This template uses server-authenticated TLS plus MQTT passwords; it does
not require client certificates. There is no topic ACL, so authenticated
users can access all topics. Keep that scope to the trusted lab. Do not
add a plaintext listener on port 1883 for these checks.

## Step 4: Start the broker and verify it is listening

Run the broker from the repository root so the relative paths resolve:

```powershell
& "C:\Program Files\Mosquitto\mosquitto.exe" -c broker/mosquitto.local.conf
```

Keep this foreground window open; Ctrl+C stops it. If an installed
Mosquitto service already owns the port, inspect it with
`Get-Service *mosquitto*` and stop that service in an administrator window
before starting this instance. This guide uses foreground operation.
For a service deployment, use absolute paths, ensure its account can read
the cert/key/password files, and verify its actual config path; starting
the default service does not automatically load this repository's config.

Verify the listener is up. Open another PowerShell window and run:

```powershell
Test-NetConnection -ComputerName localhost -Port 8883
```

Expected output: `TcpTestSucceeded : True`.

In the broker console you should see a line like:

```
Opening ipv4 listen socket on port 8883.
```

Wording varies by version. A successful TCP probe proves only that a
socket accepts connections; proceed with TLS and MQTT checks below.

## Step 5: Test a client connection

Verify the broker accepts TLS + password connections using the Mosquitto
CLI tools. In **each** client window, open the repository root, add the
Mosquitto directory to PATH as above, and enter credentials:

```powershell
$MqttUser = Read-Host 'MQTT username'
$MqttPassword = (Get-Credential -UserName $MqttUser -Message 'MQTT lab password').GetNetworkCredential().Password
```

This avoids typing a literal password into shell history. The CLI still
receives it as a process argument; use temporary lab credentials and do
not share process listings or debug logs containing secrets.

Start the subscriber first and wait for its SUBACK debug message:

```powershell
mosquitto_sub -h localhost -p 8883 -t 'iot/group3/setup-test' -q 0 -v -d -C 1 `
  --cafile broker/local/ca.crt -u $MqttUser -P $MqttPassword
```

Then publish from another window:

```powershell
mosquitto_pub -h localhost -p 8883 -t 'iot/group3/setup-test' -q 0 -m 'hello' `
  --cafile broker/local/ca.crt -u $MqttUser -P $MqttPassword
```

Expected subscriber message: `iot/group3/setup-test hello`, followed by
exit after one message. Both tools should return exit code 0. No retained
message is created. If the subscriber hangs, stop it with Ctrl+C and
diagnose the connection before retrying.

Repeat the exchange with `-h` set to the PC LAN IP in both windows. This
checks the certificate's IP SAN; a same-PC test still does not establish
reachability from the Pico's Wi-Fi network.

### 5.1 Confirm invalid connections are rejected

Run these from a client window with the variables above. Each must fail
with a nonzero `$LASTEXITCODE`; exact messages vary by version. For TLS
tests, ensure the error is a certificate-validation failure rather than
a network timeout. Do not use `--insecure` to bypass identity checks.

```powershell
# Valid TLS, wrong password: MQTT authentication must fail.
mosquitto_pub -h localhost -p 8883 -t 'iot/group3/setup-test' -m 'must-not-arrive' `
  --cafile broker/local/ca.crt -u $MqttUser -P 'deliberately-wrong-password'
$LASTEXITCODE
```

Also repeat that command with both `-u` and `-P` omitted to check anonymous
access is rejected. Use a clean CLI environment with no saved default
client credentials for this check.

Create an unrelated CA only for the negative trust test:

```powershell
openssl req -x509 -newkey rsa:2048 -noenc -sha256 -days 1 `
  -keyout broker/local/wrong-ca.key -out broker/local/wrong-ca.crt `
  -subj '/CN=untrusted-test-ca' -addext 'basicConstraints=critical,CA:TRUE'
mosquitto_pub -h localhost -p 8883 -t 'iot/group3/setup-test' -m 'must-not-arrive' `
  --cafile broker/local/wrong-ca.crt -u $MqttUser -P $MqttPassword
$LASTEXITCODE
```

For a live hostname-mismatch test, add a temporary Windows hosts-file
entry mapping `mqtt-wrong.invalid` to `127.0.0.1` (administrator editor,
`C:\Windows\System32\drivers\etc\hosts`). This name is absent from the
certificate SAN. Run:

```powershell
mosquitto_pub -h mqtt-wrong.invalid -p 8883 -t 'iot/group3/setup-test' -m 'must-not-arrive' `
  --cafile broker/local/ca.crt -u $MqttUser -P $MqttPassword
$LASTEXITCODE
```

Remove the temporary hosts entry afterward. None of these attempts should
deliver a message. Re-run the successful exchange after the negative
tests to confirm the broker remains usable.

## Step 6: Prepare the Pico and PC client settings

Create local config copies only if absent, preserving existing sensor settings:

```powershell
if (-not (Test-Path pico/config.py)) { Copy-Item pico/config.example.py pico/config.py }
if (-not (Test-Path pc/config.local.json)) { Copy-Item pc/config.example.json pc/config.local.json }
New-Item -ItemType Directory -Force pico/certs | Out-Null
openssl x509 -in broker/local/ca.crt -outform DER -out pico/certs/ca.der
```

In `pico/config.py`, set `WIFI_SSID`, `WIFI_PASSWORD`, `MQTT_HOST` (PC LAN
IP), `MQTT_PORT = 8883`, `MQTT_USERNAME`, `MQTT_PASSWORD`, and
`TLS_SERVER_HOSTNAME = MQTT_HOST`. Keep `TLS_CA_FILE = "certs/ca.der"`,
`TLS_VERIFY_REQUIRED = True`, `MQTT_TOPIC = "iot/group3/sensor"`, and
`MQTT_QOS = 0`. In `pc/config.local.json`, set the corresponding `mqtt`
host, port, username, password and topic; keep `ca_file` pointing to
`broker/local/ca.crt` and `verify_server_identity` true.

These settings are scaffolds, not an implemented MQTT client. Transfer
`config.py`, `wifi.py`, and `check_broker.py` to the Pico with Thonny; run
`check_broker.py` to check LAN TCP reachability. A broker TLS EOF message
after this plain TCP probe can be expected. Copy `pico/certs/ca.der` to
`certs/ca.der` on the board when provisioning the M04/M05 TLS client.
Never copy broker private keys or `passwd` onto the Pico.

M04/M05 must confirm the installed MicroPython client's CA encoding,
correct device time, enforced certificate-chain and server-identity
validation, rejection of invalid peers, and a real MQTT exchange. This
guide's PC tests do not establish those hardware results.

## Step 7: Record acceptance evidence

Keep raw console output under ignored `data/` and record the actual tool
versions, PC/Pico addresses, subnet/profile, broker startup, successful
exchange, and negative-test errors. Record public certificate fingerprints:

```powershell
openssl x509 -in broker/local/ca.crt -noout -sha256 -fingerprint
openssl x509 -in broker/local/broker.crt -noout -sha256 -fingerprint -dates -ext subjectAltName
git status --short
git check-ignore broker/mosquitto.local.conf broker/local/ca.key broker/local/passwd pico/config.py pico/certs/ca.der pc/config.local.json
```

Review evidence for credentials before committing a sanitized summary.
Mark [M03](M03-pi.md) complete only after observing its acceptance checks;
record untested items explicitly. Stop the foreground broker with Ctrl+C
when finished.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Broker exits with "Invalid config" | Missing cert/passwd files or bad paths | Create the files in `broker/local/` and check the paths in `mosquitto.local.conf` |
| `mosquitto_sub` fails with a cert error | Wrong CA, SAN, validity dates or client clock | Check the trust certificate and Step 1.2 verification output; reissue only if required and update affected clients |
| Connection refused on 8883 | Broker not running or firewall blocking | Check the broker console; allow port 8883 in Windows Firewall for the lab subnet |
| Authentication failure | Wrong username/password in `passwd` file | The file format is `username:hash` (use `mosquitto_passwd` to create it, see Step 1.3) |
| Address already in use | Another broker/service owns 8883 | Inspect `Get-NetTCPConnection -LocalPort 8883 -State Listen`; stop the intended conflicting instance |
| Local tests pass; Pico cannot connect | Wrong LAN IP, AP client isolation, routing, firewall/profile | Check both addresses, lab AP isolation and the scoped firewall rule |
| Hostname/IP mismatch or expired certificate | SAN differs from client host, changed DHCP IP, or incorrect clock | Check SAN/dates and client time; reissue the server cert if needed |
| OpenSSL SAN/config error | Malformed extension file or invalid `$BrokerIp` | Use the `[server_cert]` file exactly as generated in Step 1.2 |

## References

- [Mosquitto configuration](https://mosquitto.org/man/mosquitto-conf-5.html): listener, authentication and minimum TLS version.
- [Mosquitto subscriber CLI](https://mosquitto.org/man/mosquitto_sub-1.html): CA trust, credentials and output options.
- [Mosquitto password tool](https://mosquitto.org/man/mosquitto_passwd-1.html): creation and password updates.
- [OpenSSL req](https://docs.openssl.org/3.0/man1/openssl-req/), [x509](https://docs.openssl.org/3.6/man1/openssl-x509/) and [verify](https://docs.openssl.org/3.6/man1/openssl-verify/): certificate generation, extensions and identity checks.

# Final reproduction runbook and peer handoff

Status: agent technical review in progress; **independent peer reproduction has
not been performed**. The user confirmed that hardware was with one member.
Assistant checks, a second terminal or an AI agent do not satisfy the required
independent team-member step. M27 and Gate 5 cannot be declared complete yet.

## 1. Prepare the documented environment

Use the [README setup](../README.md#python-environment-windows-powershell),
CPython 3.14 and the pinned dependencies. From the repository root:

```powershell
py -3.14 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.venv\Scripts\python.exe -m pip check
.venv\Scripts\python.exe pc/check_environment.py --require-lab-tools
```

Create the environment only for a new checkout; do not overwrite a working
one during a capture. Verify Git, OpenSSL, Mosquitto, Wireshark/TShark and Npcap.
Record versions actually used; tool availability is not proof of provisioning
or capture permission. Preserve the repository's `.gitattributes` source bytes
because saved analysis source hashes are byte-sensitive.

## 2. Provision locally, never through the repository

Create the ignored configurations only when absent, following
[local configuration](../README.md#local-configuration-and-secrets). Provision
Wi-Fi/MQTT credentials, the lab CA and broker certificate/key locally. The
broker certificate SAN must match the configured host/IP. Keep CA/server private
keys off the Pico and out of shared artifacts. Use the actual lab endpoints,
not an old run's DHCP address. Confirm [wiring](M02-pi.md) and
[TLS 1.3 firmware](../firmware/tls13/README.md); the historical M02 stock firmware
is not the later accepted TLS build. Follow [M05](M05-pi.md) for identity and UTC
validation. Do not bypass certificates or copy secrets into tracked examples.

The original hardware holder can make the bench available to a second member
without publishing credentials. That member must actually operate and review
the reproduction independently; hardware ownership alone is not reproduction.
No peer session is claimed or scheduled by this document.

## 3. Independently collect one B0 physical run

The peer can use the normal console (not the short demo) to repeat a documented
real-sensor B0 run and its application/capture analysis:

```powershell
.venv\Scripts\python.exe pc/experiment_gui.py
```

Select real-demo, B0, source upload, packet capture and a 632-second duration.
Choose the actual serial/capture interface and Pico/broker IPv4 addresses.
Use the broker-management checkbox according to whether the broker is already
running. Set reachable ON/OFF thresholds and record them; to repeat the accepted
settings use 22.5/22.0 degrees Celsius only if room conditions permit both.
Follow the [M09 run procedure](M09-pi.md) and [recovery checklist](M26-recovery.md).
Warm until LED ON, release until OFF, and wait through receipt drain and cleanup.

The peer must record their own genuine LED observation in the console after
the run and select **Save observation and audit**. Never reuse another session's
observation. Save the new run path displayed by the console. It contains
`manifest.json`, `session.json`, device/receipt logs, PCAP, capture lifecycle,
metadata and quality reports. Compare the manifest's deployed source hashes,
mode, thresholds and duration with the documented reference settings.

Set `$peerRun` to the actual new folder, not a literal placeholder, then run:

```powershell
.venv\Scripts\python.exe pc/check_m09.py --output $peerRun
```

Require exit code zero and `summary.json` with `ok: true`; also inspect
`session.json` and `pcaps/quality-report.json` for completed capture and passing
M11 quality. The GUI already performs the capture extraction. Record commands,
logs, peer identity, manifest and outputs. A stopped run or missing physical
observation is not a successful reproduction. A short 90-second demo does not
pass the long stability audit. Do not retune models or reset test-access ledgers.

## 4. Reproduce saved analysis and figures

This is a separate saved-data check, not a substitute for step 3. Obtain the
private accepted dataset/raw artifacts and frozen analysis bundles through the
project's authorized local handoff; they are not in a public checkout. From
the repository root, an implemented read/rebuild command is:

```powershell
.venv\Scripts\python.exe pc/check_m23.py --run data/m23_analysis_v4 --output data/peer_m23_audit.json
.venv\Scripts\python.exe pc/check_m25_report.py
```

M23's checker regenerates frozen predictions/metrics and costs from original
captures and compares all public figures/tables. It neither reselects/refits
models nor modifies old manifests. Keep the saved audit and its exit code. For
new comparison output, follow [M23 reproduction](M23-results.md), choosing new
private/public directories. The current report is in
[final_report.tex](../report/final_report.tex) with its adjacent addendum and
relative `../results/` images. The [M26 deck](../results/m26/index.html) is an
offline demonstration, not an independent peer run.

## 5. Record real peer evidence and evaluate the final gate

Copy [the pending template](../experiments/peer_reproduction.example.json) to a
private location under `data/` only after deciding who will reproduce the run.
After actual completion, the peer fills their name, independent-operation
statement, commands, local-provisioning confirmation, run manifest and saved
collection/analysis logs. Record SHA-256 for each path in `artifact_sha256`.
Keep private logs and identifying paths under `data/`; do not commit them.
Change booleans/status only for work actually performed. A template is not
acceptance evidence, and no such completed record currently exists.

When genuine evidence is available, set `$peerRecord` to its actual path:

```powershell
.venv\Scripts\python.exe pc/check_m27.py --peer-record $peerRecord
```

Without peer evidence, run `pc/check_m27.py` without that option. Exit code 2
means technical checks passed but the human gate is still blocked; exit code
1 means a technical check also failed. Exit code 0 requires all declared checks
and actual peer evidence. The checker cannot independently establish human
identity or honesty; the named peer's statement remains a required attestation.

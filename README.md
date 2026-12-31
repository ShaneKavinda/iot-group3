# Defending against inference attacks in IoT communication

This course project evaluates how MQTT payload padding and constant-rate publication affect event inference from encrypted Pico W traffic. A PC hosts the broker, subscriber, capture tools, and analysis. Implementation is tracked in [the milestones](docs/implementation_milestones.md); the [implementation plan](docs/iot_inference_defense_implementation_plan.md) defines the experiment and acceptance gates.

[Architecture and threat boundaries](docs/M24-architecture.md) documents the
hardware/network flow, trusted endpoints, metadata-only attacker, private
evaluation data, TLS assumptions and each defense's delivery/failure policy.
M24-M26 are complete. The [results report and evidence index](docs/M25-results-report.md)
links the LaTeX report, final metrics/figures and Git-based team
attribution. The report source is [final_report.tex](report/final_report.tex)
with its adjacent [results addendum](report/results_addendum.tex), figures and
helper scripts under `report/`; the [Final report](#final-report) section
covers rebuilding it. The [recorded-evidence presentation](results/m26/index.html)
has eight slides, speaker notes, a [timed script](docs/M26-demo-script.md) and
[recovery guidance](docs/M26-recovery.md). It uses accepted physical-system and
controlled comparison evidence; no new video/live session is claimed.
M27 remains pending independent peer reproduction. The
[final reproduction runbook](docs/M27-reproduction.md) covers setup, local
provisioning, a fresh physical run and its analysis, and saved-data rebuilding.
[Final deliverable review](docs/M27-deliverables.md) maps source-plan section 14
to evidence; the [final-gate audit](results/m27_summary.json) records remaining
blockers without treating assistant checks as another member's reproduction.
Latest PDF page review and the public report copy at `output/pdf/final_report.pdf`
also remain pending; see the audit status.

[M15 D1 padding](docs/M15-pi.md) is available in the experiment console and runner.
Select D1 for 320-byte MQTT payloads with baseline publication timing; B0 remains
the default. M15 is complete: physical B0/D1 heap, delivery and capture evidence
passed acceptance. A tested TCP-gap review verifies recovered stream coverage
while preserving retransmission flags, raw captures and historical audit reports.

[M16 D2 fixed-rate sending](docs/M16-pi.md) sends one message per 5 s slot, alarms
included. Healthy and stress recordings now pass physical acceptance under the
tested PC **No SMPS** Wi-Fi setting, with no relaxed timing limits. The reversible
`pc/test_m16_wifi.ps1` wrapper reproduces that configuration and restores the
original adapter setting afterward. See the M16 guide and
[timing-resolution evidence](results/m16_timing_resolution.json); ordinary GUI
runs retain the PC's current adapter settings.

[M17 D3 combined mode](docs/M17-pi.md) applies the shared 320-byte padding
encoder to the constant-rate publisher. Select D3 in the console or runner;
`pc/check_m17.py --run RUN_FOLDER` audits size, slots and alert receipt together.
M17 is complete: the accepted physical run delivered 124/124 padded messages
with all 30 alarms and passing slot/capture checks. See the
[acceptance evidence](results/m17_summary.json).

[M18 integration](docs/M18-integration.md) adds the `m18-integration` GUI workload
and `pc/run_m18.py` sequential B0-D3 collector. Mode-specific audits reconcile
LED commands, immediate/queued alarm outcomes, padding, captures and recovery;
`pc/check_m18.py` requires a matching four-mode set before passing Gate 3.
M18 is complete: [four physical integration recordings](results/m18_summary.json)
passed the shared-source, delivery, LED-command, padding, capture and recovery
checks. Gate 3 is passed.

[M19 pilot collection](docs/M19-pilots.md) documents preparation, the automated
eight-run batch, output files, failure handling and the review required before
protocol freeze. The [M19 plan](docs/M19-plan.md) defines the milestone scope.
M19 is complete: [pilot review](results/m19_summary.json),
[frozen four-mode protocol](experiments/phase4_protocol.json) and
[manifest template](experiments/phase4_manifest.example.json) are saved. The
32 final recordings are reserved privately. The [M20 collection runbook](docs/M20-collection.md)
provides commands for automated collection, retries, dataset building and final audit.
M20 is complete: all 32 accepted recordings passed the independent audit
([summary](results/m20_summary.json): `ok: true`, `milestone_complete: true`);
the private dataset is in `data/phase4_dataset_v1/`.

M21 is complete: [per-mode attacker evaluation](docs/M21-evaluation.md) implements
selection, freezing, prediction and scoring with a persistent test-access guard.
The [independent audit](results/m21_summary.json) reproduced all four modes'
frozen predictions and reports.

M22 is complete: [cost accounting](docs/M22-costs.md) measures observed IPv4
bytes, paired overhead, calibrated onset latency, sampled heap and reliability
from all 32 accepted recordings. The [cost audit](results/m22_summary.json)
independently rebuilt the results without changing M20/M21 evidence.

M23 is complete: [reproducible comparisons](docs/M23-results.md) combine frozen
inference results with all-session and matched held-out costs. Tables and six
PNG/SVG figure families cover inference, IPv4 bytes/overhead, latency, heap,
reliability and tradeoffs. The [independent audit](results/m23_summary.json)
reproduced all 32 recordings' comparisons and every public output. Gate 4 passed.
D1 leaves the tested primary attack fully effective; D2/D3 reduce observed primary
balanced accuracy to 0.5 while delaying alerts. See the results guide for scopes,
clock uncertainty and limits on privacy and reliability claims.

For a real sensor demonstration with five-second frozen-model predictions,
open `.venv\Scripts\python.exe pc/live_alarm_demo.py`. The
live launcher defaults to 90 seconds per mode (six minutes of capture for all
four modes, plus setup and cleanup); use `--duration-s` to adjust it. The
[live demo guide](docs/live-alarm-demo.md) explains B0-D3 runs, warming/cooling,
provisional capture checks and the distinction between an onset prediction and
the current alarm state. The [completed real-sensor report](docs/live-demo-results-20261230.md)
contains the new results and figures: D3 predicts every window positive, and
D2 also produces extra positives. All captures pass quality checks; exact live
replay retains the documented SYN-anchor discrepancy for D1-D3.

## Repository layout

| Folder | Responsibility |
|---|---|
| `pico/` | MicroPython sensor, LED, MQTT/TLS, and defense firmware |
| `pc/` | Host setup checks, M07 telemetry subscriber, capture, and analysis tools |
| `firmware/` | Pinned custom MicroPython TLS 1.3 build configuration and record |
| `broker/` | Mosquitto example configuration; ignored local TLS/authentication files |
| `experiments/` | Experiment definitions; ignored local run artifacts |
| `report/` | Final report LaTeX source, figures and report/submission helper scripts |
| `docs/` | Plan, milestones, and toolchain/version record |
| `results/` | Reviewed summary tables and figures suitable for version control |
| `output/` | Generated submission PDFs, including the repository-link PDF |
| `tests/` | Host-side unit test suite (`python -B -m unittest discover -s tests -v`) |
| `data/` | Local captures, private labels, and raw logs; created when needed and ignored |

## Final report

The report source is [final_report.tex](report/final_report.tex), which includes
the adjacent [results_addendum.tex](report/results_addendum.tex), figures under
`report/figures/` and relative `../results/` images. The revised source adds the
defense-cost overview figure (`report/figures/defense-costs.png`) and
cross-references. Regenerate that figure from the saved M23 aggregates with:

```powershell
.\.venv\Scripts\python.exe report/plot_defense_costs.py
```

The script reads `results/m23/costs.csv` and rewrites
`report/figures/defense-costs.png`. Compile `report/final_report.tex` with
`report/` as the working directory using a local LaTeX installation; the
[M27 deliverable review](docs/M27-deliverables.md#report-build-and-review-status)
records the build command and review status. A local build is at the ignored
`report/final_report.pdf`; the final-gate audit expects the reviewed public copy
at `output/pdf/final_report.pdf` and records its current status.

[report/create_repository_link.py](report/create_repository_link.py) writes the
standalone repository-link PDF to `output/pdf/github_repository_group_3.pdf`; it
requires `reportlab`, which is not part of the pinned experiment environment.

## Python environment (Windows PowerShell)

Use **64-bit CPython 3.14** for the PC tools. The setup was checked with Python 3.14.3. Install it from [python.org](https://www.python.org/downloads/windows/) with the Python launcher, and install [Git for Windows](https://git-scm.com/download/win). Open a fresh PowerShell window afterward.

From a new checkout:

```powershell
git clone https://github.com/ShaneKavinda/iot-group3.git
Set-Location iot-group3
```

If you already have the repository, open PowerShell in its root instead. Create the environment there:

```powershell
py -3.14 --version
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe pc/check_environment.py
```

The requirements pin the PC MQTT client, serial/Pico tooling, and analysis libraries. They are **PC packages**; do not install them onto the Pico. `requirements-lock.txt` records the complete verified Windows/Python 3.14 environment, including transitive dependencies. To reproduce that environment, use `-r requirements-lock.txt` instead of `-r requirements.txt` when installing. Other platforms should start with `requirements.txt`, then record their resolved versions.

Activation is optional:

```powershell
.\.venv\Scripts\Activate.ps1
python --version
# When finished:
deactivate
```

If PowerShell blocks activation, continue using `.\.venv\Scripts\python.exe`; no execution-policy change is needed. If `py` is unavailable but `python --version` reports the intended 3.14 interpreter, use `python -m venv .venv` to create the environment. Keep using the environment's interpreter afterward.

After changing dependencies, reinstall, run `pip check` and the environment check, then regenerate the lock file from a clean environment:

```powershell
.\.venv\Scripts\python.exe -m pip freeze | Set-Content -Encoding ascii requirements-lock.txt
```

Keep the direct pins in `requirements.txt` consistent with the lock. Record the reason and validated interpreter/tool versions in [toolchain.md](docs/toolchain.md).

### Launch the experiment GUI

With the environment ready, launch the experiment GUI from the repository root by double-clicking `run_experiments.cmd`, or from PowerShell:

```powershell
.\run_experiments.cmd
```

The launcher starts `pc/experiment_gui.py` with `.venv\Scripts\pythonw.exe` and prints a reminder if `.venv` is missing. Provision the board and local configuration as described below before a run; see the [experiment GUI guide](docs/experiment_gui.md) for first use and run steps.

## Other dependencies

These programs are installed separately from Python. Use the official installers/downloads and record the versions actually used; a Python package installation does not install the broker or packet-capture driver.

| Tool | Setup | Verification |
|---|---|---|
| Git | Install [Git for Windows](https://git-scm.com/download/win). | `git --version` |
| OpenSSL | Use an existing trusted OpenSSL CLI or install it using the [OpenSSL project guidance](https://www.openssl.org/source/). Add its executable directory to PATH. Used to prepare lab certificates in M03. | `openssl version` |
| Mosquitto | Install the Windows build from [Eclipse Mosquitto](https://mosquitto.org/download/). Make `mosquitto`, `mosquitto_pub`, `mosquitto_sub`, and `mosquitto_passwd` available on PATH, or use their full paths. Broker provisioning/validation is M03. | `mosquitto -h` |
| Wireshark/TShark + Npcap | Install [Wireshark for Windows](https://www.wireshark.org/download.html), including TShark and the offered Npcap driver. Capture-driver installation may require Windows administrator access. Capture interface validation is M11. | `tshark --version`, then `tshark -D` to list capture interfaces |
| Pico editor/serial tool | `mpremote` is included in the Python requirements. [Thonny](https://thonny.org/) is an optional alternative editor. Select the Pico W MicroPython interpreter in Thonny. | `.\.venv\Scripts\mpremote.exe --version` |

Common executable locations are `C:\Program Files\mosquitto` and `C:\Program Files\Wireshark`. If an installer did not update PATH, use the actual installation directory. For example, in the current PowerShell session:

```powershell
$env:Path += ';C:\Program Files\mosquitto;C:\Program Files\Wireshark'
mosquitto -h
tshark --version
```

Reopen PowerShell after changing PATH permanently. `pc/check_environment.py` reports missing lab tools without failing the Python setup check. Run it with `--require-lab-tools` when preparing the broker/capture milestones to require them as well. Tool detection alone does not prove that a broker is configured or packet capture is permitted.

## Local configuration and secrets

Create local copies of the tracked examples **only if the destination does not already exist**:

```powershell
if (-not (Test-Path pico/config.py)) {
    Copy-Item pico/config.example.py pico/config.py
}
if (-not (Test-Path pc/config.local.json)) {
    Copy-Item pc/config.example.json pc/config.local.json
}
if (-not (Test-Path broker/mosquitto.local.conf)) {
    Copy-Item broker/mosquitto.example.conf broker/mosquitto.local.conf
}
New-Item -ItemType Directory -Force broker/local, pico/certs, data | Out-Null
```

Edit only the local copies to set Wi-Fi credentials, broker identity, MQTT credentials, and local paths. The tracked examples are scaffolds, not deployable secrets or verified device settings. Sensor pin assignments and the actual sensor/driver are recorded in M02; MQTT/TLS setup must follow M03-M05 before a run.

In M03, create a private lab CA and a broker certificate whose SAN matches the hostname/IP used by both clients. Provision broker keys, certificates, and the password file under `broker/local/`. Update the local Mosquitto configuration with actual paths (absolute paths are preferable when running as a Windows service). Restrict the listener/firewall to the lab network before starting it. The [Mosquitto configuration reference](https://mosquitto.org/man/mosquitto-conf-5.html) describes the TLS and authentication directives in the example.

Copy only the public CA trust certificate to `pico/certs/ca.der` in the encoding required by the selected MicroPython client. Keep CA/server private keys on the PC. The Pico must validate the certificate chain and server identity with correct device time; M04/M05 select and test a compatible firmware/client. A successful TCP/TLS connection alone is not proof of certificate validation.

Keep raw data in `data/`, for example `data/pcaps/`, `data/events_private/`, and `data/metadata_only/`. `.gitignore` excludes local configuration, private keys, certificates, packet captures, private logs, virtual environments, and local run folders. Store only reviewed summary artifacts in `results/`. Before committing, inspect `git status --short` and the staged diff; ignore rules do not remove files already tracked by Git.

## Firmware/build record

The corrected M02 driver and ten-sample logger are in `pico/`; follow the [deployment and evidence procedure](docs/M02-pi.md). Historical validation verified a BMP280 (ID `0x58`) at `0x76`, SDA GPIO0 and SCL GPIO1 on I2C0. M02 used stock v1.26.1 firmware; later accepted TLS recordings use the [pinned custom MicroPython v1.29.0 TLS 1.3 build](firmware/tls13/README.md), validated in [M05](docs/M05-pi.md). Do not substitute generic stock firmware for the tested TLS build. See the [hardware record](docs/m02_hardware_record.md) and [version record](docs/toolchain.md); keep flashed/deployed hashes with each run.

To identify a connected board during M02, close Thonny's serial connection, list ports, replace `COM5` below with the Pico port, and query its build:

```powershell
.\.venv\Scripts\mpremote.exe connect list
.\.venv\Scripts\mpremote.exe connect COM5 exec "import sys, os; print(sys.implementation); print(os.uname())"
Get-FileHash -Algorithm SHA256 -LiteralPath 'C:\path\to\RPI_PICO_W-firmware.uf2'
```

An `mpremote exec` action can interrupt the running Pico program; use it during setup, outside experimental recordings. No firmware has been flashed or hardware verification claimed by M01.

## Setup evidence

Run the environment check and save a local record when preparing an experiment:

```powershell
.\.venv\Scripts\python.exe pc/check_environment.py > data/environment.json
.\.venv\Scripts\python.exe -m pip check
git rev-parse HEAD
```

Save the Git revision with each later run manifest. Current observed versions, remaining hardware/tool checks, and M01 validation are recorded in [toolchain.md](docs/toolchain.md).

## Baseline telemetry (M07)

For the complete current workflow, start with the [M27 runbook](docs/M27-reproduction.md).
The milestone procedures below retain historical evidence and specific setup details.

The M07 B0 publisher and PC receiver are documented in the [M07 device checklist](docs/M07-pi.md). The receiver is `pc/subscribe_telemetry.py`; it uses the local TLS/MQTT configuration and reports message sequence and event IDs.

Choose demo alarm thresholds relative to room temperature, without changing
saved configuration:

```powershell
.\.venv\Scripts\python.exe pc/run_alarm_demo.py --ambient-offset-c 1.0 --hysteresis-c 0.5
```

Keep the sensor untouched for the five calibration readings. Use
`--on-c 23.5 --off-c 23.0` for explicit thresholds, or add `--local-only` for a
sensor/LED demo without the broker. The default run is 180 samples; saved
thresholds are restored afterward. See the [threshold setup instructions](docs/M07-pi.md#choose-thresholds-for-the-room)
for persistent defaults, run length, and cleanup.

## Diagnostics and recovery (M08)

See the [M08 validation record](docs/M08-pi.md) for receipt logging and
sent/received reconciliation. The [watchdog and Wi-Fi recovery procedure](docs/M08-recovery.md)
documents firmware backup/deployment, physical fault checks, expected results,
private evidence paths, and cleanup. Run `pc/check_m08_recovery.py` only against
a provisioned board with the lab broker running; these checks intentionally
interrupt Wi-Fi or reset the Pico.

## Stable application run (M09)

For desktop setup, double-click `run_experiments.cmd` on Windows, or run:

```powershell
.\.venv\Scripts\python.exe pc/experiment_gui.py
```

For M10, choose **scheduled** workload mode, seed/episode count, and analysis
duration, or select a saved replay schedule. The [M10 guide](docs/M10-pi.md)
documents private ground truth, USB clock alignment and pending physical
acceptance. **real-demo** retains the ordinary physical sensor alarm behavior.

For M11, enable **Capture Pico/broker packets**, configure the interface and
IPv4 endpoints in **Capture setup**, then start the run. The GUI captures before
Pico boot and saves raw PCAP/quality evidence in `pcaps/` and approved packet CSV
in `metadata_only/` after a passing audit. See the [M11 guide](docs/M11-pi.md).

M12 adds offline 5 s windows, private onset labels and independent dataset
reservations. Follow the [M12 guide](docs/M12-pi.md) to reserve schedules, collect
and review two pilots, freeze the protocol, then collect the four training,
two validation and two test sessions. `pc/make_windows.py` produces unlabeled
metadata features; `pc/build_dataset.py` audits schedules, clocks, artifacts and
splits before writing separate feature/label files. **M12 is complete:**
`data/m12_dataset_v1/` passed physical dataset acceptance with ten independent
sessions, 1,200 windows (960 excluding pilots), 20 model features and separate
private labels. See the [acceptance evidence](results/m12_summary.json).
**M13 is complete:** the frozen primary size rule detected all 60 onset windows
across two held-out B0 sessions with zero false positives (240 windows total).
The [M13 baseline guide](docs/M13-baseline.md) documents selection, freezing,
scoring and reproduction; [aggregate evidence](results/m13_summary.json)
includes references, ablations and the independent audit.
**M14 is complete and Gate 2 passed:** see the [baseline validation](docs/phase2_validation.md).
The [physical alarm-delivery proof of concept](docs/natural_alarm_delivery_poc.md)
includes the measured eight-event result, prediction timeline, confusion matrices
and reproduction commands using the archived physical capture.

The [experiment GUI](docs/experiment_gui.md) starts the broker, checks the PC
TLS client, uploads the Pico application, and records the experiment. Choose the
serial port, duration in seconds, and alarm thresholds in degrees C, then select
**Start experiment**. Logs go automatically into a new UTC timestamp folder under
`data/experiments/`. **Stop and restore** stops capture and restores the board's
saved configuration. Record the actual LED observation in the GUI to complete
the M09 audit. Existing board credentials, CA, and local broker/client configuration
must already be provisioned as described above.

Use the [M09 run and audit procedure](docs/M09-pi.md) to record a complete physical
demo. `pc/run_m09.py` verifies deployed source hashes, backs up the board's
configuration, installs fixed temporary alarm thresholds, captures one hardware
boot with a TLS subscriber, and restores the exact configuration afterward.
`pc/check_m09.py` audits delivery, timing, diagnostics, and the independent LED
observation. Both commands keep raw logs and private backups under `data/`.
The procedure records the current firmware's soft-reset limitation and the
bench's Wi-Fi power-management setting.


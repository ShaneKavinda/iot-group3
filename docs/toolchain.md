# Toolchain and setup record

Recorded for M01 on **2026-11-28**. Follow [README setup instructions](../README.md) to recreate the PC environment. This is a setup record, not evidence that the sensor, broker, TLS verification, or inference experiment has passed later milestones.

## Host tools

| Component | Observed version/status | Follow-up |
|---|---|---|
| Host | Windows 11, 64-bit | Use native Windows broker/capture tools for the initial lab setup. |
| PowerShell | 5.1.26100.9818 | README commands use PowerShell syntax. |
| CPython | 3.14.3, 64-bit | PC environment created in ignored `.venv/`. |
| pip in `.venv` | 25.3 | Dependency resolution/install and `pip check` succeeded. |
| Git | 2.51.2.windows.1 | Available on PATH. |
| OpenSSL CLI/library | 3.6.3 (9 Jun 2026) | Available on PATH; lab CA/certificates remain M03 work. |
| TShark/Wireshark | 4.6.2 | Found at `C:\Program Files\Wireshark\tshark.exe`, outside current PATH. Add that directory per README. |
| Npcap | 1.83 (libpcap 1.10.5), reported by TShark | Installed; selecting/validating the Pico capture interface remains M11 work. |
| Mosquitto | Not found on PATH or at the common `C:\Program Files\mosquitto\mosquitto.exe` location | Install or locate it using the README before M03; broker operation has not been tested. |
| Thonny | Optional portable folder named `thonny-5.0.1-windows-portable-x64` exists | Executable version not independently verified; `mpremote` is the verified CLI alternative. |

Mosquitto and capture tools are reported separately from the Python setup check. Their installation/operation is not implied by a successful `pc/check_environment.py` run. Use `--require-lab-tools` to require tool discovery before later integration work.

## Python dependency baseline

Direct dependencies are pinned in [requirements.txt](../requirements.txt). [requirements-lock.txt](../requirements-lock.txt) records all 22 installed packages, including transitive dependencies, resolved in the clean Windows CPython 3.14 environment. Every direct dependency imported successfully.

| Package | Version | Purpose / upstream release information |
|---|---|---|
| paho-mqtt | 2.2.0 | PC MQTT client ([PyPI](https://pypi.org/project/paho-mqtt/2.2.0/)) |
| pyserial | 3.5 | USB serial event control/logging ([PyPI](https://pypi.org/project/pyserial/3.5/)) |
| mpremote | 1.29.0 | MicroPython serial/deployment tool ([PyPI](https://pypi.org/project/mpremote/1.29.0/)) |
| numpy | 2.5.5 | Numeric features/analysis ([PyPI](https://pypi.org/project/numpy/2.5.5/)) |
| pandas | 3.1.1 | Logs and tabular datasets ([PyPI](https://pypi.org/project/pandas/3.1.1/)) |
| scikit-learn | 1.9.1 | Metadata classifiers/evaluation ([PyPI](https://pypi.org/project/scikit-learn/1.9.1/)) |
| matplotlib | 3.11.2 | Analysis figures ([PyPI](https://pypi.org/project/matplotlib/3.11.2/)) |

These pins establish a reproducible starting point. Refresh deliberately with a new environment, dependency check, and updated lock/version record. No MicroPython sensor driver or MQTT client has been selected by this PC installation.

## Firmware and device libraries

| Item | Recorded state | Completion milestone |
|---|---|---|
| Board/model | Raspberry Pi Pico W with RP2040 (verified via `sys.implementation`, M02) | M02 |
| MicroPython release/build | v1.26.1 on 2025-09-11 (verified from the Pico via `sys.version` / `sys.implementation` / `os.uname()`, M02) | M02, then confirm TLS compatibility in M04/M05 |
| UF2 source/checksum | `micropython-1.26.1-pico-w.uf2` from [MicroPython v1.26.1 release](https://github.com/micropython/micropython/releases/download/v1.26.1/micropython-1.26.1-pico-w.uf2); SHA256 `0019dfc4b32d63c1392aa264aed2253c1e0c2fb09216f8e2cc269bbfb8bb49b5` (197609 bytes) | M02/M04 |
| Sensor model/driver revision | BMP280; driver from [dafvid/micropython-bmp280](https://github.com/dafvid/micropython-bmp280) rev `83dfdd6` with chip-ID check (M02) | M02 |
| Device MQTT/TLS client revision | Pending actual certificate-chain/hostname validation and memory feasibility | M04/M05 |

Record actual `sys.implementation` and `os.uname()` output using the README commands during hardware setup. Keep any device identifier private if sharing a log. Do not mark the security gate complete until invalid-certificate and hostname-mismatch connections are rejected.

## M01 validation

- Created `.venv` and installed the direct pins successfully using the README command.
- `python -m pip check`: **No broken requirements found.**
- `python pc/check_environment.py`: direct versions matched, imports succeeded, virtual environment detected, `ok: true`; unavailable lab tools were reported separately.
- `mpremote --version`: **1.29.0**; no board was connected or altered for this check.
- Parsed `pico/config.example.py` and `pc/config.example.json` successfully.
- Synthetic analysis/plotting and offline MQTT client smoke checks passed; the strict lab-tool check correctly returned a failure for missing Mosquitto. No network experiment was performed.
- Verified Git ignores local configuration, keys/certificates, captures, private labels, run folders, and environment files while leaving templates and reviewed result CSVs visible.
- Existing `pico/main.py` was empty and left unchanged. Empty experiment/result directories now have tracked placeholders so they survive a fresh checkout.

No broker listener, firewall rule, certificate, capture session, or firmware deployment was created by M01. Local example copies remain user-specific; the README provides repeatable creation steps.

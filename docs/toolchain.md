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
| Board/model | Raspberry Pi Pico W with RP2040, verified live on COM8 on 2026-11-29; raw build output below | M02 |
| MicroPython release/build | M05 current: custom v1.29.0-dirty on 2026-12-07, `_build='RPI_PICO_W'`, GCC 13.2.1, SDK 2.3.0; [pinned source/build](../firmware/tls13/README.md). M04 initially observed stock v1.29.0; M02 used v1.26.1. | M05 passed |
| Historical M02 UF2 | [RPI_PICO_W-20250911-v1.26.1.uf2](https://micropython.org/resources/firmware/RPI_PICO_W-20250911-v1.26.1.uf2), 1750016 bytes; SHA256 `710eac1ba5dc10e2cbdf9e070d5b7c662962a57b0ebc4bb0202c87b40413ed85`; validated UF2 blocks and device program-byte match at M02 | M02 |
| Current M05 UF2 | [Built artifact](../data/m05/tls13-build/firmware.uf2), SHA256 `8a915c77ac0a8a8b98b7feb663b3e41998a57ef2ef588e5147e10d3670f1c194`; all 938604 program bytes match device flash ([record](../data/m05/tls13-build/flash-verification.json)) | M05 |
| Sensor model/driver revision | BMP280 ID 0x58; local driver adapted from [dafvid/micropython-bmp280](https://github.com/dafvid/micropython-bmp280), historical base recorded as `83dfdd6`; `DRIVER_REVISION=m02-fresh-read-v1`. Corrected host/device files match; live readings and MicroPython compensation checks passed | M02 |
| Device MQTT/TLS client revision | umqtt.simple 1.7.0, ssl wrapper 0.2.1, Mbed TLS 3.6.6 with upstream TLS 1.3/PSA/RSA-PSS enabled; verified TLS 1.3 delivery, wrong-CA and hostname rejection; 142064 bytes free heap connected. [M05 results](M05-pi.md#5-evidence-and-firmwareclient-record) | M05 passed |

Record actual `sys.implementation` and `os.uname()` output using the README commands during hardware setup. Keep any device identifier private if sharing a log. Do not mark the security gate complete until invalid-certificate and hostname-mismatch connections are rejected.

The UF2 checksum and flash verification below describe the historical M02
v1.26.1 firmware. M04 observed stock v1.29.0 already installed without verifying
its provenance. M05 replaced it with the recorded custom TLS 1.3 build, after
backing up all 2097152 flash bytes and the device files. Host/device hashes
matched for both the backup and the deployed program; existing filesystem
boundaries and all backed-up device files were preserved.

The former 197609-byte firmware record and its checksum were withdrawn: UF2
consists of 512-byte blocks, so that size cannot describe a complete UF2 image
([format specification](https://github.com/microsoft/uf2#overview)). A version
string alone does not identify the exact flashed bytes. On 2026-11-29 the
official artifact was downloaded and all 3418 UF2 blocks were checked for magic
numbers, payload size, block numbering, contiguous addresses and RP2040 family
ID `0xE48BFF56`. The 875008 program bytes cover `0x10000000`–`0x100D5A00`
(exclusive). Their SHA256 is
`db44447b4b6229a6e48496f30e78617ab6f32a0d6ed4f4952eb7324db5c62470`.
Reading and hashing that same flash range on the Pico produced the identical
hash. This verifies current program content against the official artifact;
it does not reconstruct the historical flashing operation or inspect the
separate user filesystem. No firmware reflash was performed.

Raw connected-device output captured on 2026-11-29:

```text
VERSION: 3.4.0; MicroPython v1.26.1 on 2025-09-11
IMPLEMENTATION: (name='micropython', version=(1, 26, 1, ''), _machine='Raspberry Pi Pico W with RP2040', _mpy=4870, _build='RPI_PICO_W', _thread='unsafe')
UNAME: (sysname='rp2', nodename='rp2', release='1.26.1', version='v1.26.1 on 2025-09-11 (GNU 14.2.0 MinSizeRel)', machine='Raspberry Pi Pico W with RP2040')
```

Evidence: `data/m02_validation_ecf5787c/` (gitignored), including raw device
output, round-trip file hashes, live log, on-device reference/freshness tests,
UF2 metadata and the read-only flash-check script/output. See the
[hardware validation record](m02_hardware_record.md#7-corrected-source-live-validation--2026-11-29).

M02 software regression checks use a simulated I2C bus and monotonic clock:
`.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v`.
Live sensor/firmware compatibility was additionally checked on COM8 with the
corrected source on 2026-11-29. MQTT/TLS feasibility remains M04/M05. See
[the deployment and evidence procedure](M02-pi.md).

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

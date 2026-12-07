# Pico W TLS 1.3 build

This build uses MicroPython v1.29.0 commit
`0fd6c573ea815774668bbb16b8e197c8822368b2` and its pinned Mbed TLS 3.6.6
submodule. It retains upstream RP2 allocation/time/random hooks and crypto
implementations. `mbedtls_config.h` enables TLS 1.3 certificate authentication,
ephemeral key exchange, PSA, HKDF and RSA-PSS. `prepare.py` adds the upstream
TLS 1.3 and PSA source files to MicroPython's explicit CMake source list.
MicroPython already initializes PSA for TLS 1.3; its TLS binding is unchanged.

The firmware retains upstream TLS 1.2/DTLS support, but this project's broker
and PC clients require TLS 1.3 and the M05 verifier rejects TLS 1.2 evidence.
No fallback listener is provided. Early data/0-RTT is not enabled by this build.

From the repository root in PowerShell, with Docker running:

```powershell
docker build --progress plain -t iot-group3-m05-toolchain firmware/tls13
New-Item -ItemType Directory -Force data/m05/tls13-build | Out-Null
$inputs = Join-Path (Get-Location) 'firmware/tls13'
$outputs = Join-Path (Get-Location) 'data/m05/tls13-build'
docker run -d --name iot-group3-m05-tls13-build `
  --mount "type=bind,source=$inputs,target=/tls13,readonly" `
  --mount "type=bind,source=$outputs,target=/out" `
  iot-group3-m05-toolchain sleep infinity
docker exec iot-group3-m05-tls13-build sh /tls13/build.sh
if ($LASTEXITCODE -ne 0) { throw 'Firmware build failed; do not flash' }
Get-Content data/m05/tls13-build/firmware-info.txt
Get-FileHash data/m05/tls13-build/firmware.uf2 -Algorithm SHA256
```

Reuse the named container if it already exists; start it with
`docker start iot-group3-m05-tls13-build` if stopped, rather than recreating it.
The script uses explicit CMake board selection, checks picotool reports
`pico_w` and the existing filesystem range `0x1012c000-0x10200000`, then exports
`firmware.uf2`. Source revisions, build changes and compiler/package versions
are saved beside it. The Ubuntu package versions used are recorded rather
than permanently pinned by the Dockerfile.

Back up the board before deployment. For the M05 run, both its files and a
complete 2097152-byte flash image were saved privately under `data/m05/`;
the flash backup's host/device SHA-256 hashes matched. A successful build alone
does not validate Wi-Fi, TLS, free heap or sensor operation: run the hardware
checks in [M05](../../docs/M05-pi.md) after deployment.

For deployment, enter the RP2040 bootloader and copy the inspected UF2 to the
volume whose `INFO_UF2.TXT` identifies `RPI-RP2`; use the official deployment
instructions linked below. Do not erase the filesystem. The M05 deployment
verified all 938604 program bytes against the built binary, retained every
backed-up device file unchanged, and passed real sensor/TLS 1.3 tests.

References: [MicroPython v1.29.0 RP2 build instructions](https://github.com/micropython/micropython/blob/v1.29.0/ports/rp2/README.md),
[Mbed TLS 3.6.6 feature configuration](https://github.com/Mbed-TLS/mbedtls/blob/mbedtls-3.6.6/include/mbedtls/mbedtls_config.h),
[Mbed TLS 3.6.6 prerequisites](https://github.com/Mbed-TLS/mbedtls/blob/mbedtls-3.6.6/include/mbedtls/check_config.h).

#!/bin/sh
set -eu
cd /work/micropython
python3 /tls13/prepare.py
make -j4 -C mpy-cross
cmake -S ports/rp2 -B ports/rp2/build-RPI_PICO_W-tls13 \
    -DPICO_BUILD_DOCS=0 -DMICROPY_BOARD=RPI_PICO_W \
    -DMICROPY_BOARD_DIR=/work/micropython/ports/rp2/boards/RPI_PICO_W \
    -DMBEDTLS_CONFIG_FILE=/tls13/mbedtls_config.h
cmake --build ports/rp2/build-RPI_PICO_W-tls13 -j4
ports/rp2/build-RPI_PICO_W-tls13/_deps/picotool/picotool info -a \
    ports/rp2/build-RPI_PICO_W-tls13/firmware.uf2 > /out/firmware-info.txt
grep -Eq 'pico_board:[[:space:]]+pico_w$' /out/firmware-info.txt
grep -q '0x1012c000-0x10200000' /out/firmware-info.txt
cp ports/rp2/build-RPI_PICO_W-tls13/firmware.uf2 /out/firmware.uf2
cp ports/rp2/build-RPI_PICO_W-tls13/firmware.bin /out/firmware.bin
git rev-parse HEAD > /out/upstream-revision.txt
git submodule status > /out/upstream-submodules.txt
git diff -- extmod/extmod.cmake > /out/upstream-build.patch
arm-none-eabi-gcc --version > /out/compiler-version.txt
dpkg-query -W gcc-arm-none-eabi libnewlib-arm-none-eabi libstdc++-arm-none-eabi-newlib \
    > /out/build-packages.txt

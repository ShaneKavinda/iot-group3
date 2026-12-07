FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential cmake ninja-build gcc-arm-none-eabi libnewlib-arm-none-eabi \
    libstdc++-arm-none-eabi-dev libstdc++-arm-none-eabi-newlib python3 git ca-certificates
WORKDIR /work
RUN git clone --branch v1.29.0 --depth 1 https://github.com/micropython/micropython.git micropython
WORKDIR /work/micropython
RUN test "$(git rev-parse HEAD)" = "0fd6c573ea815774668bbb16b8e197c8822368b2"
RUN make -C ports/rp2 BOARD=RPI_PICO_W submodules

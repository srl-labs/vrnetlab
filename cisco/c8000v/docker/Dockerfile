FROM ghcr.io/srl-labs/vrnetlab-base:0.3.0

ARG VERSION
ENV VERSION=${VERSION}
ARG IMAGE
COPY $IMAGE* /
COPY *.py /

ARG MODE=autonomous
ENV MODE=${MODE}

ARG QEMU_CPU=Haswell-noTSX
ENV QEMU_CPU=${QEMU_CPU}

# Default VM size: 8GB RAM, 2 vCPU (override at runtime via env)
ENV QEMU_MEMORY=8192
ENV QEMU_SMP=2

EXPOSE 22 161/udp 830 5000 10000-10099

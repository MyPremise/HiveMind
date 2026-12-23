FROM debian:12-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
      qemu-system-x86 qemu-utils genisoimage openssh-client curl ca-certificates python3 \
    && rm -rf /var/lib/apt/lists/*

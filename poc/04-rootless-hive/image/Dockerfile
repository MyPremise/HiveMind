# PoC 1's hive (variant C or D) with the tools for the ordinary work
ARG BASE=hm-poc1-hive-c
FROM ${BASE}
USER root
RUN apt-get update && apt-get install -y --no-install-recommends python3-venv python3-pip golang-go gcc libc6-dev make bubblewrap fuse3 \
  && rm -rf /var/lib/apt/lists/*
# One state volume: the agents' state, and the hive's key under a second account
RUN useradd -r -u 990 hmc && mkdir -p /state/agent /state/key && chown dev /state/agent && chown hmc /state/key && chmod 700 /state/agent /state/key
ENV CLAUDE_CONFIG_DIR=/state/agent
USER dev

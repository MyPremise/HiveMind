FROM node:22-bookworm-slim
ARG CLAUDE_CODE_VERSION=2.1.352
ARG CODEX_VERSION=0.179.0
RUN apt-get update && apt-get install -y --no-install-recommends \
      openssh-client sshfs python3 git procps strace ripgrep ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && npm install -g "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" "@openai/codex@${CODEX_VERSION}" \
    && userdel -r node && useradd -m -u 1000 -s /bin/bash dev \
    && mkdir -p /nod /keys /home/dev/.ssh /pubkey /results /var/lib/hm/pass /home/dev/.claude /home/dev/login /etc/claude-code \
    && chown dev:dev /home/dev/login /home/dev/.ssh /nod /keys /pubkey /results /var/lib/hm /var/lib/hm/pass /home/dev/.claude
COPY hm.py mcp.py codex.py /opt/hm/
COPY enter.sh entrypoint.sh gate.sh gate-env.sh /opt/hm/
COPY ssh_config /opt/hm/ssh_config
# Managed settings: the agent can't edit its own hooks away
COPY settings /opt/hm/settings
ARG HM_VARIANT=b
RUN s=$HM_VARIANT; [ $s != d ] || s=b; cp /opt/hm/settings/$s.json /etc/claude-code/managed-settings.json \
    && if [ $HM_VARIANT = c ]; then cp /opt/hm/settings/mcp-c.json /etc/claude-code/managed-mcp.json; fi
RUN mkdir -p /etc/codex && cp /opt/hm/settings/codex/hooks.json /opt/hm/settings/codex/config.toml /etc/codex/ \
    && if [ $HM_VARIANT = c ]; then cat /opt/hm/settings/codex/config-c.toml >> /etc/codex/config.toml; fi
RUN chmod +x /opt/hm/codex.py /opt/hm/hm.py /opt/hm/mcp.py /opt/hm/entrypoint.sh /opt/hm/gate.sh && ln -s /opt/hm/hm.py /usr/local/bin/hm
ENV HM_VARIANT=$HM_VARIANT CLAUDE_CONFIG_DIR=/home/dev/.claude CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 DISABLE_AUTOUPDATER=1 HM_NODES=vm1,vm2
USER dev
WORKDIR /nod
ENTRYPOINT ["/opt/hm/entrypoint.sh"]

# Variant D: the same image with D's settings, as in PoC 1's Dockerfile
FROM hm-poc4-hive
USER root
RUN cp /opt/hm/settings/b.json /etc/claude-code/managed-settings.json && rm -f /etc/claude-code/managed-mcp.json && cp /opt/hm/settings/codex/config.toml /etc/codex/config.toml
ENV HM_VARIANT=d
USER dev

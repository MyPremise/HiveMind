FROM debian:12-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
      openssh-server python3 git iproute2 procps ripgrep \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -m -u 1000 -s /bin/bash dev && mkdir -p /run/sshd /nod
COPY sshd.conf /etc/ssh/sshd_config.d/hm.conf
COPY hm-node.py /usr/local/bin/hm-node
COPY seed.py entrypoint.sh /opt/
RUN chmod +x /usr/local/bin/hm-node /opt/entrypoint.sh
ENTRYPOINT ["/opt/entrypoint.sh"]

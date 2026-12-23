#!/bin/sh
set -e
# On the node, /nod/<itself> points at its own root, so /nod paths in commands and
# output need no translation. A shortcut for this PoC (Linux nodes only).
ln -sfn / "/nod/$(hostname)"
[ -e /srv/api ] || python3 /opt/seed.py "$(hostname)"
if [ "${HM_DELAY_MS:-0}" != 0 ]; then
  tc qdisc replace dev eth0 root netem delay "${HM_DELAY_MS}ms"
fi
touch /var/log/hm-node.jsonl && chown dev /var/log/hm-node.jsonl
exec /usr/sbin/sshd -D -e

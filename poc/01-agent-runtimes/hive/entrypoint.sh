#!/bin/sh
set -e
[ -f /keys/id_ed25519 ] || ssh-keygen -q -t ed25519 -N '' -f /keys/id_ed25519
cp /keys/id_ed25519.pub /pubkey/id_ed25519.pub
sed "s/@NET@/$HM_NET/" /opt/hm/ssh_config > /home/dev/.ssh/config && chmod 600 /home/dev/.ssh/config
mkdir -p /nod/vm1 /nod/vm2
if [ "$HM_VARIANT" = a ]; then
  # One second of attribute cache; an unreachable node gives an error instead of a hang.
  for n in vm1 vm2; do
    i=0
    until sshfs "$n:/" "/nod/$n" -o reconnect,dcache_timeout=1,attr_timeout=1,entry_timeout=1,ControlPath=none; do
      i=$((i + 1)); [ $i -lt 20 ] || exit 1; sleep 0.5
    done
  done
fi
if [ "$HM_RUNTIME" = codex ]; then
  chmod 555 /nod/vm1 /nod/vm2 /nod # see codex.py: a patch the hook did not handle must fail
fi
exec sleep infinity

#!/bin/bash
# In the VM, once: Podman, Docker for the baseline, accounts. All secrets are fake and made by the tests.
set -eu; export DEBIAN_FRONTEND=noninteractive
for i in $(seq 60); do cloud-init status 2>/dev/null | grep -q running || break; sleep 1; done
grep -rl '//archive.ubuntu.com' /etc/apt/sources.list /etc/apt/sources.list.d 2>/dev/null | xargs -r sed -i 's#//archive.ubuntu.com#//kr.archive.ubuntu.com#'
apt-get update -qq
extra=; for p in passt netavark aardvark-dns containernetworking-plugins golang-github-containernetworking-plugin-dnsname; do apt-cache show $p >/dev/null 2>&1 && extra="$extra $p"; done
apt-get install -y -qq --no-install-recommends podman crun catatonit uidmap slirp4netns fuse-overlayfs dbus-user-session libpam-systemd docker.io iptables \
  python3 keyutils curl ca-certificates procps openssh-client openssh-server acl $extra >/dev/null
id owner >/dev/null 2>&1 || useradd -m -s /bin/bash -u 1000 owner
id hm-hive >/dev/null 2>&1 || useradd -m -s /bin/bash -u 1500 hm-hive   # owns nothing but hives
chmod 750 /home/owner /home/hm-hive
[ -f /root/.ssh/id_users ] || ssh-keygen -q -t ed25519 -N '' -f /root/.ssh/id_users
for u in owner hm-hive; do install -d -m 700 -o $u -g $u /home/$u/.ssh; install -m 600 -o $u -g $u /root/.ssh/id_users.pub /home/$u/.ssh/authorized_keys; loginctl enable-linger $u; done
printf 'Host owner hm-hive\n HostName 127.0.0.1\n IdentityFile /root/.ssh/id_users\n StrictHostKeyChecking no\n UserKnownHostsFile /dev/null\n LogLevel ERROR\n ControlMaster auto\n ControlPath /run/cm-%%r\n ControlPersist 600\nHost owner\n User owner\nHost hm-hive\n User hm-hive\n' > /root/.ssh/config
if uname -r | grep -q -- -kvm; then
  apt-get install -y -qq --no-install-recommends linux-image-virtual >/dev/null
  echo 'GRUB_FLAVOUR_ORDER="generic"' > /etc/default/grub.d/99-hm.cfg; update-grub >/dev/null 2>&1
fi
apt-get clean; df -h / | tail -1; echo provisioned

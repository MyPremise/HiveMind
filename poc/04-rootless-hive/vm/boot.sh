#!/bin/bash
# In the container: one VM on KVM with a disk layered over the official image, and a throwaway key for root.
set -eu; n=$1; cd /vm
[ -f key ] || ssh-keygen -q -t ed25519 -N '' -f key
b=/vm/base/$n.img; [ -f $b ] || b=/poc3/base/$n.img
[ -f "$n.qcow2" ] || qemu-img create -q -f qcow2 -F qcow2 -b $b "$n.qcow2" 24G
mkdir -p /root/.ssh /seed; cp key /root/.ssh/id_ed25519; chmod 600 /root/.ssh/id_ed25519
printf 'Host vm\n HostName 127.0.0.1\n Port 2222\n User root\n StrictHostKeyChecking no\n UserKnownHostsFile /dev/null\n LogLevel ERROR\n ControlMaster auto\n ControlPath /tmp/cm\n ControlPersist 600\n' > /root/.ssh/config
echo "instance-id: $n" > /seed/meta-data
cat > /seed/user-data <<U
#cloud-config
disable_root: false
users: [{name: root, ssh_authorized_keys: ["$(cat key.pub)"]}]
swap: {filename: /swapfile, size: 1G}
U
genisoimage -quiet -o /tmp/seed.iso -V cidata -r -J /seed/meta-data /seed/user-data
exec qemu-system-x86_64 -enable-kvm -cpu host -smp 4 -m $MEM -display none -serial stdio -monitor none \
  -drive file="$n.qcow2",if=virtio,cache=none,discard=unmap -drive file=/tmp/seed.iso,if=virtio,format=raw,readonly=on \
  -nic user,model=virtio,net=192.168.76.0/24,hostfwd=tcp:127.0.0.1:2222-:22 -device virtio-rng-pci < /dev/null

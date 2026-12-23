#!/bin/bash
# vm.sh up|down|wipe NAME        start, stop, or stop and forget the disk of one VM (u2004 u2204 deb12 u2404)
# vm.sh sh NAME 'command'        run as root in the VM; stdin is passed on
# One VM at a time: each takes up to 1 GB of memory.
set -eu; export MSYS_NO_PATHCONV=1
here=$(cd "$(dirname "$0")/.." && (pwd -W 2>/dev/null || pwd)); c=hm-poc3-$2
case $1 in
up)
  # Docker Desktop's kernel has KVM as a module that nothing loads
  docker run --rm --pull never --privileged --pid host hm-poc3-vm nsenter -t 1 -m modprobe kvm_intel 2>/dev/null ||
    docker run --rm --pull never --privileged --pid host hm-poc3-vm nsenter -t 1 -m modprobe kvm_amd
  docker rm -f "$c" >/dev/null 2>&1 || true
  docker run -d --pull never --name "$c" --memory 1g --cpus 4 --device /dev/kvm -v hm-poc3-vm:/vm -v "$here:/w:ro" hm-poc3-vm bash /w/vm/boot.sh "$2" >/dev/null
  for i in $(seq 90); do docker exec "$c" ssh -o ConnectTimeout=2 vm true 2>/dev/null && exit 0; sleep 1; done
  docker logs --tail 20 "$c"; exit 1 ;;
down) docker exec "$c" ssh vm 'sync; poweroff' 2>/dev/null || true; timeout 40 docker wait "$c" >/dev/null || true; docker rm -f "$c" >/dev/null ;;
wipe) docker rm -f "$c" >/dev/null 2>&1 || true; docker run --rm --pull never -v hm-poc3-vm:/vm hm-poc3-vm sh -c 'cd /vm && rm -f "$1.qcow2"' _ "$2" ;;
sh) docker exec -i "$c" ssh vm "$3" ;;
esac

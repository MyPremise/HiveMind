#!/bin/bash
# vm.sh up|down NAME         start or stop one VM (u2204 deb12 u2404 deb13); MEM=2048 megabytes
# vm.sh sh NAME 'command'    run as root in the VM; stdin is passed on
set -eu; export MSYS_NO_PATHCONV=1
here=$(cd "$(dirname "$0")/.." && (pwd -W 2>/dev/null || pwd)); c=hm-poc4-$2; img=hm-poc3-vm
case $1 in
up)
  docker run --rm --pull never --privileged --pid host $img nsenter -t 1 -m modprobe kvm_intel 2>/dev/null ||
    docker run --rm --pull never --privileged --pid host $img nsenter -t 1 -m modprobe kvm_amd
  docker rm -f "$c" >/dev/null 2>&1 || true
  docker run -d --pull never --name "$c" --memory $((${MEM:-1536} + 256))m --cpus 4 -e MEM=${MEM:-1536} --device /dev/kvm \
    -v hm-poc4-vm:/vm -v hm-poc3-vm:/poc3:ro -v "$here:/w:ro" $img bash /w/vm/boot.sh "$2" >/dev/null
  for i in $(seq 90); do docker exec "$c" ssh -o ConnectTimeout=2 vm true 2>/dev/null && exit 0; sleep 1; done
  docker logs --tail 20 "$c"; exit 1 ;;
down) docker exec "$c" ssh vm 'fstrim / 2>/dev/null; sync; poweroff' 2>/dev/null || true; timeout 60 docker wait "$c" >/dev/null || true; docker rm -f "$c" >/dev/null ;;
sh) docker exec -i "$c" ssh vm "$3" ;;
esac

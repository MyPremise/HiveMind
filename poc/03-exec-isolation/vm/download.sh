#!/bin/bash
# Official cloud images, checked against the publisher's checksums. Runs in the container; /vm is a volume.
set -eu
mkdir -p /vm/base; cd /vm/base
get() { # name, directory URL, file, checksum list, checksum tool
  [ -s "$1.img" ] || curl -sSfL --retry 5 --retry-all-errors -C - -o "$1.part" "$2/$3"
  want=$(curl -sSfL "$2/$4" | awk -v f="$3" '{sub(/^\*/,"",$2)} $2==f {print $1; exit}')
  [ -f "$1.part" ] && mv "$1.part" "$1.new" || ln -sf "$1.img" "$1.new"
  have=$($5 < "$1.new" | cut -d' ' -f1)
  [ -n "$want" ] && [ "$want" = "$have" ] || { echo "$1: CHECKSUM MISMATCH"; exit 1; }
  if [ -L "$1.new" ]; then unlink "$1.new"; else mv "$1.new" "$1.img"; fi
  echo "$1 ok $(du -h "$1.img" | cut -f1) $have"
}
U=https://cloud-images.ubuntu.com/minimal/releases
get u2004 $U/focal/release ubuntu-20.04-minimal-cloudimg-amd64.img SHA256SUMS sha256sum &
get u2204 $U/jammy/release ubuntu-22.04-minimal-cloudimg-amd64.img SHA256SUMS sha256sum &
get u2404 $U/noble/release ubuntu-24.04-minimal-cloudimg-amd64.img SHA256SUMS sha256sum &
get deb12 https://cloud.debian.org/images/cloud/bookworm/latest debian-12-genericcloud-amd64.qcow2 SHA512SUMS sha512sum &
for j in $(jobs -p); do wait $j || rc=1; done; exit ${rc:-0}

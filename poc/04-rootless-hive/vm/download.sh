#!/bin/bash
# In the container: Debian 13, checked against the publisher's checksum. The other images are PoC 3's.
set -eu; mkdir -p /vm/base; cd /vm/base
U=https://cloud.debian.org/images/cloud/trixie/latest; f=debian-13-genericcloud-amd64.qcow2
curl -sSfL --retry 5 --retry-all-errors -C - -o deb13.part $U/$f
want=$(curl -sSfL $U/SHA512SUMS | awk -v f=$f '$2==f {print $1}'); have=$(sha512sum < deb13.part | cut -d' ' -f1)
[ -n "$want" ] && [ "$want" = "$have" ] || { echo "CHECKSUM MISMATCH"; exit 1; }
mv deb13.part deb13.img; echo "deb13 ok $(du -h deb13.img | cut -f1) $have"

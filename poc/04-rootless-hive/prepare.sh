#!/bin/bash
# Prepare the four VMs, two at a time
cd "$(dirname "$0")"; export MSYS_NO_PATHCONV=1
here=$(pwd -W 2>/dev/null || pwd); (docker run --rm --pull never -v hm-poc4-vm:/vm -v "$here/vm:/s:ro" hm-poc3-vm bash /s/download.sh && MEM=1024 bash vm/setup.sh deb13; MEM=1024 bash vm/setup.sh deb12) &
(MEM=1024 bash vm/setup.sh u2404; MEM=1024 bash vm/setup.sh u2204) & wait

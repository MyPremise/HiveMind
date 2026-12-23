#!/bin/bash
# setup.sh NAME: boot, install, reboot, record versions
set -eu; cd "$(dirname "$0")/.."; n=$1; mkdir -p results
vm/vm.sh up $n
vm/vm.sh sh $n 'cat > /root/p.sh; bash /root/p.sh' < vm/provision.sh > results/provision-$n.log 2>&1 || { tail -20 results/provision-$n.log; exit 1; }
vm/vm.sh down $n; vm/vm.sh up $n; vm/vm.sh sh $n 'bash -s' < vm/info.sh | tee results/info-$n.txt; vm/vm.sh down $n

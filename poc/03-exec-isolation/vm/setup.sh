#!/bin/bash
# setup.sh NAME: boot, provision, reboot (Ubuntu gets its generic kernel), copy the tests
set -eu; cd "$(dirname "$0")/.."; n=$1; mkdir -p results
vm/vm.sh up $n
vm/vm.sh sh $n 'cat > /root/p.sh; bash /root/p.sh' < vm/provision.sh > results/provision-$n.log 2>&1 || { tail -20 results/provision-$n.log; exit 1; }
vm/vm.sh down $n; vm/vm.sh up $n; vm/push.sh $n
vm/vm.sh sh $n 'cd /opt/hm/tests && python3 -B -c "import world,json; print(json.dumps(world.info()))"' | tee results/info-$n.json

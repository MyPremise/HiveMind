#!/bin/bash
# full.sh NAME [VARIANTS]: every test but the timing on one VM, about eight minutes. Two VMs may run at once.
cd "$(dirname "$0")"; mkdir -p results; n=$1; vs=${2:-N1,N2,L1,L2,W1,W2}; iso=$(echo $vs | sed 's/N[12],//g')
export ALLOW="truncate,modes,signals,localhost services"
docker ps --format '{{.Names}}' | grep -qx hm-poc3-$n || bash vm/vm.sh up $n
if [ $n = u2404 ]; then bash vm/vm.sh sh $n 'cat > /etc/apparmor.d/hm-exec; apparmor_parser -r /etc/apparmor.d/hm-exec' < vm/apparmor-hm; fi
bash all.sh $n $vs
bash vm/vm.sh sh $n "cd /opt/hm/tests; ALLOW='$ALLOW' python3 -B failures.py $iso 2>&1" > results/$n-failures.jsonl
bash vm/vm.sh down $n; echo finished > results/$n.finished

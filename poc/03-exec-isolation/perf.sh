#!/bin/bash
# perf.sh: added time per command on each VM, one VM at a time and nothing else running
cd "$(dirname "$0")"
for n in ${@:-u2004 u2204 deb12 u2404}; do
  bash vm/vm.sh up $n; vs=N1,N2,L1,L2,W1,W2; [ $n = u2004 ] && vs=N1,N2,W1,W2
  bash vm/vm.sh sh $n "sleep 8; cd /opt/hm/tests; ALLOW='truncate,modes,signals,localhost services' python3 -B perf.py $vs 200 2>&1" > results/$n-perf.jsonl
  bash vm/vm.sh down $n
done

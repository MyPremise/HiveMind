#!/bin/bash
# all.sh NAME [VARIANTS]: everything on one running VM, into results/NAME-*.jsonl. ALLOW: protections that may be missing
cd "$(dirname "$0")"; n=$1; vs=${2:-N1,N2,L1,L2,W1,W2}; bash vm/push.sh $n
for t in attacks work tasks6; do
  bash vm/vm.sh sh $n "cd /opt/hm/tests && ALLOW='${ALLOW-}' python3 -B $t.py $vs 2>&1" > results/$n-$t${TAG-}.jsonl
done
echo done > results/$n${TAG-}.done

#!/usr/bin/env bash
# Tests 10 and 11 (lost writes) at 0 and 40 ms, twice each, all variants at once. Results: results/<variant>/busy.txt
cd "$(dirname "$0")" || exit 1
for v in ${VARIANTS:-a b c d}; do (
  . ./env.sh "$v"
  delay() { for n in vm1 vm2; do docker compose exec -T $n sh -c "tc qdisc del dev eth0 root 2>/dev/null; [ $1 = 0 ] || tc qdisc add dev eth0 root netem delay ${1}ms"; done; }
  for d in 0 40; do
    delay $d
    for i in 1 2; do for t in 10 11; do echo "-- $d ms, run $i"; docker compose exec -T hive timeout 80 python3 /tests/stage1.py $t; done; done
  done > "results/$v/busy.txt" 2>&1
  delay 0
) & done; wait

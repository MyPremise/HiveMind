#!/usr/bin/env bash
# File tools of the variants at 0 and 40 ms, one after another. Results: results/perf-files.jsonl
cd "$(dirname "$0")" || exit 1
for d in ${DELAYS:-0 40}; do
  for v in ${VARIANTS:-a b c d}; do (
    . ./env.sh $v
    for n in vm1 vm2; do docker compose exec -T $n sh -c "tc qdisc del dev eth0 root 2>/dev/null; [ $d = 0 ] || tc qdisc add dev eth0 root netem delay ${d}ms"; done
    echo "{\"variant\": \"$v\", \"delay\": $d, \"r\": $(docker compose exec -T hive timeout 250 python3 /tests/perf.py files)}"
    for n in vm1 vm2; do docker compose exec -T $n tc qdisc del dev eth0 root 2>/dev/null; done
  ) done
done | tee results/perf-files.jsonl

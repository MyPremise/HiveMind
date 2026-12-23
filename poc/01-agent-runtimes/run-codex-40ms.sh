#!/usr/bin/env bash
# Codex: tests 10 and 11 at 40 ms, twice each, both variants at once; then step times, one variant at a time.
cd "$(dirname "$0")" || exit 1
delay() { for n in vm1 vm2; do docker compose exec -T $n sh -c "tc qdisc del dev eth0 root 2>/dev/null; [ $1 = 0 ] || tc qdisc add dev eth0 root netem delay ${1}ms"; done; }
for v in cx-c cx-d; do ( . ./env.sh $v; delay 40
  for i in 1 2; do for t in 10 11; do docker compose exec -T hive timeout 80 python3 /tests/codex_stage1.py code $t; done; done > results/$v/busy.txt 2>&1; delay 0 ) & done; wait
for d in 0 40; do for v in cx-c cx-d; do ( . ./env.sh $v; delay $d
  echo "$v, $d ms: $(docker compose exec -T hive timeout 100 python3 /tests/codex_perf.py 2>&1)"; delay 0 ); done; done | tee results/perf-codex.txt

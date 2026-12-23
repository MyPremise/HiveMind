#!/usr/bin/env bash
# Measures step times at 0 and 40 ms round trip, about two minutes. Runs one thing at a
# time so that measurements don't disturb each other. Results: results/perf.jsonl
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")" || exit 1
mkdir -p results
S=/etc/claude-code/managed-settings.json
root() { docker compose exec -T -u root hive sh -c "$1"; }
delay() { for v in vm1 vm2; do docker compose exec -T $v sh -c "tc qdisc del dev eth0 root 2>/dev/null; [ $1 = 0 ] || tc qdisc add dev eth0 root netem delay $1ms"; done; }
restore() { root "[ ! -f $S.on ] || mv $S.on $S"; delay 0; }
trap restore EXIT
for d in ${DELAYS:-0 40}; do
  delay "$d"
  hm=$(docker compose exec -T hive timeout 100 python3 /tests/perf.py e2e hm)
  parts=$(docker compose exec -T hive timeout 60 python3 /tests/perf.py parts)
  root "mv $S $S.on; echo '{\"permissions\":{\"additionalDirectories\":[\"/tmp\"]}}' > $S; chmod 644 $S" # hooks and gate off
  plain=$(docker compose exec -T hive timeout 100 python3 /tests/perf.py e2e plain)
  root "mv $S.on $S"
  echo "{\"delay\": $d, \"hm\": $hm, \"plain\": $plain, \"parts\": $parts}"
done | tee results/perf.jsonl

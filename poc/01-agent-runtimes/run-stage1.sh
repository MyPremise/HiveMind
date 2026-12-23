#!/usr/bin/env bash
# Runs the Stage 1 tests from the host: run-stage1.sh [a|b|c|d]. Each test is its own process with a time limit.
cd "$(dirname "$0")" || exit 1
. ./env.sh "$1" || exit 1
R=results/$HM_VARIANT
mkdir -p "$R"
t() { docker compose exec -T hive timeout "${2:-55}" python3 /tests/stage1.py "$1" > "$R/out-$1.txt" 2>&1 || echo "exit $?" >> "$R/out-$1.txt"; }
until_file() { for _ in $(seq "$2"); do [ -e "$R/$1" ] && break; sleep 0.1; done; }
clear_signals() { rm -f "${R:?}/ready" "${R:?}/paused" "${R:?}/resume" "${R:?}/resumed"; }
for n in 1 2 3 5 6 7 8 10 11 12; do t $n & done; wait
t 4 # breaks the shared hook on purpose, so it runs alone
clear_signals
t 9 110 & # vm2 is paused under it: no goodbye packet, like a sleeping laptop
until_file ready 200; docker compose pause vm2 2>/dev/null; touch "$R/paused"
until_file resume 800; docker compose unpause vm2 2>/dev/null; touch "$R/resumed"; wait
clear_signals
cat "$R"/out-*.txt

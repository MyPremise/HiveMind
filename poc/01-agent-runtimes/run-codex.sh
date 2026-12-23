#!/usr/bin/env bash
# Stage 1 with Codex: run-codex.sh cx-c|cx-d. Under a minute; details in results/<cx-c|cx-d>
cd "$(dirname "$0")" || exit 1
. ./env.sh "$1" || exit 1
R=results/$HM_ENV; mkdir -p "$R"; rm -f "$R"/out-*.txt
t() { docker compose exec -T hive timeout "${3:-58}" python3 /tests/codex_stage1.py "$1" "$2" > "$R/out-$1-$2.txt" 2>&1 || echo "exit $?" >> "$R/out-$1-$2.txt"; }
until_file() { for _ in $(seq "$2"); do [ -e "$R/$1" ] && break; sleep 0.1; done; }
clear_signals() { rm -f "${R:?}/ready" "${R:?}/paused" "${R:?}/resume" "${R:?}/resumed"; }
for n in 1 2 3 5 6; do t code $n & done; wait
for n in 7 8 10 11; do t code $n & done; t direct 5 & wait
t code 4 # breaks the shared hook on purpose, so it runs alone
clear_signals
t code 9 90 &
until_file ready 200; docker compose pause vm2 2>/dev/null; touch "$R/paused"
until_file resume 500; docker compose unpause vm2 2>/dev/null; touch "$R/resumed"; wait
clear_signals
cat "$R"/out-*.txt

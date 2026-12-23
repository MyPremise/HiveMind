#!/bin/bash
# guard.sh NAME PART...: runs the parts one by one. A watcher ends the VM when drive C runs low (Windows grows its page file).
cd "$(dirname "$0")"; export MSYS_NO_PATHCONV=1; n=$1; shift; me=$$
free() { df -m /c | awk 'END{print $4}'; }
[ $(free) -ge 5000 ] || { echo "{\"stopped\": \"not begun, $(free) MB free on C\"}"; exit 3; }
( while kill -0 $me 2>/dev/null; do f=$(free); if [ $f -lt ${MIN:-3000} ]; then echo "{\"stopped\": \"$f MB free on C\"}" | tee -a results/$n.jsonl; docker kill hm-poc4-$n >/dev/null; kill $me; fi; sleep 3; done ) & w=$!
for p in "$@"; do
  timeout 280 bash vm/vm.sh sh $n "cd /opt/hm/tests && python3 -B run.py $p 2>&1" | tee -a results/$n.jsonl
  # memory used only as file cache in Docker's VM goes back to Windows
  docker run --rm --pull never --privileged --pid host hm-poc3-vm nsenter -t 1 -m sh -c 'echo 1 > /proc/sys/vm/drop_caches' 2>/dev/null
done; kill $w

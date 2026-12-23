#!/bin/bash
# rest.sh NAME...: full.sh for several VMs, one after another
cd "$(dirname "$0")"; for n in "$@"; do bash full.sh $n > results/full-$n.log 2>&1; docker rm -f hm-poc4-$n hm-poc4-cache >/dev/null 2>&1; sleep 20; done; ls results/*.finished

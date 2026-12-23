#!/bin/bash
# push.sh NAME: tests, launcher and PoC 1's tasks into the VM
set -eu; cd "$(dirname "$0")/.."; mkdir -p bin
tar c --exclude=__pycache__ tests bin -C ../01-agent-runtimes stage2 |
  vm/vm.sh sh $1 'tar x -C /opt/hm --no-same-owner && if [ -f /opt/hm/bin/hm-exec ]; then install -m 755 /opt/hm/bin/hm-exec /opt/hm/hm-exec; fi; chmod -R a+rX /opt/hm'

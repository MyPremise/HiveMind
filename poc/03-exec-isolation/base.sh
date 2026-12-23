#!/bin/bash
# base.sh NAME: attacks and work without isolation. Attacks in one lane; work after it, since both reset the same project
cd "$(dirname "$0")"; bash vm/push.sh $1
bash vm/vm.sh sh $1 'cd /opt/hm/tests && python3 -B attacks.py N1,N2 2>&1' > results/base-attacks-$1.jsonl
bash vm/vm.sh sh $1 'cd /opt/hm/tests && python3 -B work.py N1,N2 2>&1' > results/base-work-$1.jsonl

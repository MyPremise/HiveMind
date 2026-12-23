#!/bin/bash
# full.sh NAME: everything on one VM, about 25 minutes; removes the images from the VM afterwards
cd "$(dirname "$0")"; export MSYS_NO_PATHCONV=1; n=$1; export MEM=${MEM:-1408}; rm -f results/$n.jsonl results/$n.finished
free() { df -m /c | awk 'END{print $4}'; }
# While images are loaded, file cache in Docker's VM is given back at once; otherwise Windows grows its page file
docker rm -f hm-poc4-cache >/dev/null 2>&1
docker run -d --rm --name hm-poc4-cache --pull never --privileged --pid host hm-poc3-vm nsenter -t 1 -m sh -c 'while sleep 2; do echo 1 > /proc/sys/vm/drop_caches; done' >/dev/null
for i in $(seq 40); do [ $(free) -ge 6500 ] && break; sleep 6; done
[ $(free) -ge 5000 ] || { echo "not begun: $(free) MB free"; docker rm -f hm-poc4-cache >/dev/null; exit 3; }
( while sleep 3; do [ $(free) -ge 3000 ] || { echo "stopped: $(free) MB free"; docker kill hm-poc4-$n; exit; }; done ) & w=$!
bash vm/vm.sh up $n && bash push.sh $n images > results/push-$n.log 2>&1 || { tail -5 results/push-$n.log; kill $w; docker rm -f hm-poc4-cache >/dev/null; exit 1; }
kill $w; docker rm -f hm-poc4-cache >/dev/null
if ! grep "hm-hive" results/info-$n.txt | grep -q "controllers.*cpu"; then
  bash guard.sh $n start; mv results/$n.jsonl results/$n-as-installed.jsonl   # no CPU limit for users: must be refused
  bash vm/vm.sh sh $n 'for u in 1000 1500; do d=/etc/systemd/system/user@$u.service.d; mkdir -p $d; printf "[Service]\nDelegate=\nDelegate=cpu memory pids\n" > $d/hm.conf; done; systemctl daemon-reload; ssh -O exit owner; ssh -O exit hm-hive; systemctl restart user@1000 user@1500; sleep 2' 2>/dev/null
fi
bash guard.sh $n start refuse files tools router fuse codex net limits life perf reboot-before
bash vm/vm.sh down $n; bash vm/vm.sh up $n
bash guard.sh $n reboot-after poc1:c poc1:cx-c poc1:c poc1:cx-c poc1:d poc1:cx-d
bash vm/vm.sh sh $n 'tar c -C /root $(cd /root; ls poc1-*.txt)' > results/poc1-$n.tar
bash vm/vm.sh sh $n 'for u in owner hm-hive; do ssh $u podman system reset -f; done >/dev/null 2>&1; docker rm -f vm1 vm2 >/dev/null; docker rmi -f hm-poc1-node >/dev/null'
bash vm/vm.sh down $n; date > results/$n.finished

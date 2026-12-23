#!/bin/bash
# push.sh NAME [images]: tests into the VM, and with "images" the container images (once per VM)
set -eu; export MSYS_NO_PATHCONV=1; cd "$(dirname "$0")"; n=$1
tar c --exclude=__pycache__ tests -C ../01-agent-runtimes tests/stage1.py tests/codex_stage1.py tests/mock_api.py tests/mock_codex.py tests/window.py --transform 's#^tests/\(stage1\|codex_stage1\|mock_api\|mock_codex\|window\)#poc1/\1#' \
  -C ../02-routing --transform 's#^\(cases\|check\|routers\|unseen\|unseen2\).py#router/&#' cases.py check.py routers.py unseen.py unseen2.py bin/route |
  vm/vm.sh sh $n 'mkdir -p /opt/hm && tar x -C /opt/hm --no-same-owner && mkdir -p /opt/hm/router/bin && mv /opt/hm/bin/route /opt/hm/router/bin/ && sed -i "s#^    p = subprocess.run(.*#    p = subprocess.run([here + \"/bin/route\"],#" /opt/hm/router/routers.py && chmod a+x /opt/hm/router/bin/route && chmod -R a+rX /opt/hm'
[ "${2:-}" = images ] || exit 0
vm/vm.sh sh $n 'command -v docker >/dev/null || apt-get install -y -qq docker-cli >/dev/null; systemctl start docker
  for u in owner hm-hive; do d=/home/$u/.config/containers; [ -f $d/storage.conf ] || { install -d -o $u -g $u /home/$u/.config $d; printf "[storage]\ndriver = \"overlay\"\n" > $d/storage.conf; chown $u:$u $d/storage.conf; }; ssh $u "podman system reset -f" >/dev/null 2>&1 || true; done'
# Inside Docker only: piped through Windows, the images filled its memory and page file
docker run --rm --pull never -v hm-poc4-vm:/vm -v /var/run/docker.sock:/d.sock:ro hm-poc3-vm bash -c '
  [ -s /vm/node.tar ] || { curl -sf --unix-socket /d.sock "http://d/images/hm-poc1-node/get" -o /vm/node.new && mv /vm/node.new /vm/node.tar; }
  [ -s /vm/hive.tar ] || { curl -sf --unix-socket /d.sock "http://d/images/get?names=hm-poc4-hive&names=hm-poc4-hive-d" -o /vm/hive.new && mv /vm/hive.new /vm/hive.tar; }; ls -la /vm/*.tar'
docker exec hm-poc4-$n sh -c 'ssh vm "cat > /var/tmp/node.tar" < /vm/node.tar'
vm/vm.sh sh $n 'docker load -q < /var/tmp/node.tar; chmod 644 /var/tmp/node.tar; for u in owner hm-hive; do ssh $u "podman load -q -i /var/tmp/node.tar"; done; rm /var/tmp/node.tar'
docker exec hm-poc4-$n sh -c 'ssh vm "ssh hm-hive podman load -q" < /vm/hive.tar'
vm/vm.sh sh $n 'ssh hm-hive "podman info --format {{.Store.GraphDriverName}}; podman images"; df -h / | tail -1'

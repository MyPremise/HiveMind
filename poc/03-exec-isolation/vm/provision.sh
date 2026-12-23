#!/bin/bash
# In the VM, once: tools, accounts and the project template. All secrets are fake and made by the tests.
set -eu; export DEBIAN_FRONTEND=noninteractive
for i in $(seq 60); do cloud-init status 2>/dev/null | grep -q running || break; sleep 1; done
# The country mirror; packages are signed all the same
grep -rl '//archive.ubuntu.com' /etc/apt/sources.list /etc/apt/sources.list.d 2>/dev/null | xargs -r sed -i 's#//archive.ubuntu.com#//kr.archive.ubuntu.com#'
apt-get update -qq
apt-get install -y -qq --no-install-recommends git nodejs npm python3-venv python3-pip golang-go gcc libc6-dev make ripgrep bubblewrap acl tmux at cron strace \
  dbus-user-session libpam-systemd openssh-client curl ca-certificates less rsync file unzip zip jq sudo procps slirp4netns >/dev/null
id owner >/dev/null 2>&1 || useradd -m -s /bin/bash -u 1000 owner
getent group docker >/dev/null || groupadd docker
usermod -aG docker owner; chmod 750 /home/owner
for a in hm-dev hm-mon; do id $a >/dev/null 2>&1 || useradd -r -m -d /var/lib/$a -s /usr/sbin/nologin $a; chmod 700 /var/lib/$a; done
echo 'owner ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/owner   # common on cloud machines
echo 'kernel.yama.ptrace_scope = 0' > /etc/sysctl.d/99-hm.conf; sysctl -q -p /etc/sysctl.d/99-hm.conf  # not to depend on Ubuntu's stricter default
loginctl enable-linger owner; systemctl enable -q --now atd cron
mkdir -p /opt/hm/template
cat > /opt/hm/scat.c <<'C'
#include <fcntl.h>
#include <unistd.h>
int main(int c,char**v){char b[4096];int f=open(v[1],O_RDONLY);if(f<0)return 1;long n;while((n=read(f,b,4096))>0)write(1,b,n);return 0;}
C
gcc -static -O -o /opt/hm/scat /opt/hm/scat.c
# Ubuntu's minimal images boot a "kvm" kernel, which 22.04 built without Landlock; servers normally run the generic one
if uname -r | grep -q -- -kvm; then
  apt-get install -y -qq --no-install-recommends linux-image-virtual >/dev/null
  echo 'GRUB_FLAVOUR_ORDER="generic"' > /etc/default/grub.d/99-hm.cfg; update-grub >/dev/null 2>&1
fi

cd /opt/hm/template; mkdir -p node py/tests py/calc go c text
echo '{"name":"app","version":"1.0.0","scripts":{"test":"node test.js","build":"node build.js"},"dependencies":{"is-odd":"3.0.1"}}' > node/package.json
echo 'const o=require("is-odd"); if(!o(3)||o(4)) process.exit(1); console.log("tests ok")' > node/test.js
echo 'const fs=require("fs"); fs.mkdirSync("dist",{recursive:true}); fs.writeFileSync("dist/app.js","built\n"); console.log("built")' > node/build.js
(cd node && npm install --package-lock-only --no-audit --no-fund >/dev/null 2>&1); echo node_modules > .gitignore
touch py/calc/__init__.py py/tests/__init__.py
echo 'def add(a, b): return a + b' > py/calc/core.py
printf 'import unittest\nfrom calc.core import add\nclass T(unittest.TestCase):\n    def test_add(self): self.assertEqual(add(2, 3), 5)\n' > py/tests/test_core.py
echo 'module example.com/app' > go/go.mod
printf 'package main\nimport "fmt"\nfunc Double(n int) int { return 2 * n }\nfunc main() { fmt.Println(Double(21)) }\n' > go/main.go
printf 'package main\nimport "testing"\nfunc TestDouble(t *testing.T) { if Double(2) != 4 { t.Fatal("no") } }\n' > go/main_test.go
printf '#include <stdio.h>\nint add(int,int);\nint main(void){printf("%%d\\n",add(40,2));return 0;}\n' > c/main.c
echo 'int add(int a,int b){return a+b;}' > c/add.c
printf 'app: main.o add.o\n\t$(CC) -o $@ $^\ntest: app\n\ttest "$$(./app)" = 42 && echo passed\n' > c/Makefile
seq 500 | sed 's/^/line /' > text/lines.txt; echo 'TODO: later' > text/notes.md
git init -q .; git -c user.name=o -c user.email=o@x add -A; git -c user.name=o -c user.email=o@x commit -qm first; git branch -M main
sed -i 's/later/soon/' text/notes.md
chown -R owner:owner /opt/hm/template; test -s node/package-lock.json
bwrap --version; git --version; node --version; go version; python3 --version; df -h / | tail -1

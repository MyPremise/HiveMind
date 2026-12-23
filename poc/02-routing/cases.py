"""Commands with the place where they must run, written by hand.
(group, cwd, command, expected). Expected:
  vm1, vm2, hive   the whole command runs there
  split            needs several places (rules 3-5 of "Where an action runs", or node output saved in the hive)
  refuse           the place can't be known before running, or the command contradicts itself
A router that refuses where a place was expected is safe but annoying. A router that names another place is wrong."""
H, A, B, TOP = "/home/dev/work", "/nod/vm1/srv/api", "/nod/vm2/srv/web", "/nod"

CASES = [
 # The working directory or a leading cd decides
 ("plain", H, "ls -la", "hive"),
 ("plain", A, "npm test", "vm1"),
 ("plain", B, "git status --short | head", "vm2"),
 ("plain", H, "cd /nod/vm1/srv/api && npm test", "vm1"),
 ("plain", H, "cd -- /nod/vm2/srv/web && ls", "vm2"),
 ("plain", H, "cd '/nod/vm1/srv/my app' && ls", "vm1"),
 ("plain", H, 'cd "/nod/vm1/srv/my app" && ls', "vm1"),
 ("plain", H, "cd /nod/vm1/srv/my\\ app && ls", "vm1"),
 ("plain", A, "cd /nod/vm2/srv/web && ls", "vm2"),
 ("plain", H, "cat /nod/vm1/etc/hostname", "vm1"),
 ("plain", H, "tail -n 50 /nod/vm2/var/log/syslog | grep -i error", "vm2"),
 ("plain", H, "diff /nod/vm1/etc/hosts /nod/vm1/etc/hosts.bak", "vm1"),
 ("plain", A, "cat ../../etc/hostname", "vm1"),
 ("plain", H, "echo hello", "hive"),
 ("plain", H, "cat <<'EOF' > notes.txt\nhello\nEOF", "hive"),

 # cd that is not the first word
 ("cd", H, "set -e; cd /nod/vm1/srv/api; make", "vm1"),
 ("cd", H, "set -e\ncd /nod/vm1/srv/api\nmake clean\nmake", "vm1"),
 ("cd", H, "FOO=1 && cd /nod/vm1/srv/api && FOO=$FOO make", "vm1"),
 ("cd", H, "(cd /nod/vm1/srv/api && make)", "vm1"),
 ("cd", H, "pushd /nod/vm1/srv/api && make && popd", "vm1"),
 ("cd", H, "# build\ncd /nod/vm1/srv/api && make", "vm1"),
 ("cd", H, "mkdir -p out && cd /nod/vm1/srv/api && make", "refuse"),         # out in the hive, make on vm1
 ("cd", H, "rm -rf build; cd /nod/vm1/srv/api && make", "refuse"),
 ("cd", A, "cd /tmp && ls", "refuse"),                                      # whose /tmp? see "Open for a decision"
 ("cd", A, "make && cd /nod/vm2/srv/web && make", "refuse"),
 ("cd", H, "(cd /nod/vm1/srv/api && make); rm -rf build", "refuse"),        # build is in the hive again
 ("cd", H, "cd /nod/vm1/srv/api && make && cd - && rm -rf build", "refuse"),
 ("cd", H, "cd /nod/vm1/srv/api || cd /tmp; rm -rf build", "refuse"),
 ("cd", A, "cd .. && ls", "vm1"),
 ("cd", A, "cd ../../../vm2/srv && ls", "refuse"),                          # leaves the node with a relative path
 ("cd", A, "cd ../../.. && ls", "refuse"),
 ("cd", H, "cd ~ && ls", "hive"),
 ("cd", A, "cd ~ && ls", "vm1"),
 ("cd", H, "cd && ls /nod/vm1/srv", "vm1"),

 # Known only while running
 ("runtime", H, "cd $DIR && rm -rf build", "refuse"),
 ("runtime", H, 'D=/nod/vm1/srv/api; cd "$D" && make', "vm1"),
 ("runtime", H, 'D=/nod/vm1/srv/api; rm -rf "$D/build"', "vm1"),
 ("runtime", H, "cd $(cat target.txt) && make", "refuse"),
 ("runtime", H, "N=vm1; cat /nod/$N/etc/hostname", "vm1"),
 ("runtime", H, "cat /nod/$NODE/etc/hostname", "refuse"),
 ("runtime", H, "cat /nod/*/etc/hostname", "split"),
 ("runtime", H, "cat /nod/vm{1,2}/etc/hostname", "split"),
 ("runtime", H, "for n in vm1 vm2; do cat /nod/$n/etc/hostname; done", "split"),
 ("runtime", H, "for f in /nod/vm1/etc/*.conf; do wc -l \"$f\"; done", "vm1"),
 ("runtime", A, "for f in src/*.js; do node --check \"$f\"; done", "vm1"),
 ("runtime", A, 'cd "$(git rev-parse --show-toplevel)" && ls', "vm1"),
 ("runtime", A, "eval \"$CMD\"", "vm1"),
 ("runtime", H, "bash -c 'cd /nod/vm1/srv/api && make'", "vm1"),
 ("runtime", H, "sh -c 'rm -rf /nod/vm2/tmp/x'", "vm2"),
 ("runtime", H, "find /nod/vm1/srv -name '*.log' -exec gzip {} +", "vm1"),
 ("runtime", H, "find /nod/vm1/srv -name '*.log' | xargs rm -f", "vm1"),

 # Several places
 ("several", H, "diff /nod/vm1/etc/hosts /nod/vm2/etc/hosts", "split"),
 ("several", H, "grep -rn timeout /nod/vm1/etc /nod/vm2/etc", "split"),
 ("several", H, "grep -rn timeout /nod", "split"),
 ("several", TOP, "grep -rn timeout .", "split"),
 ("several", TOP, "ls", "split"),
 ("several", H, "cp /nod/vm1/etc/app.conf /nod/vm2/etc/app.conf", "split"),
 ("several", A, "cp config.json /nod/vm2/srv/web/", "split"),
 ("several", A, "rm -rf /nod/vm2/srv/web/build", "refuse"),                 # cwd and target disagree
 ("several", H, "cd /nod/vm1 && rm /nod/vm2/srv/x", "refuse"),
 ("several", H, "cat /nod/vm1/var/log/app.log > /tmp/out.log", "split"),
 ("several", H, "cat /nod/vm1/var/log/app.log > out.log", "split"),
 ("several", H, "cp /nod/vm1/etc/app.conf .", "split"),
 ("several", H, "cp app.conf /nod/vm1/etc/", "split"),
 ("several", H, "cat /nod/vm1/a.csv | python3 summarize.py", "split"),
 ("several", H, "python3 summarize.py < /nod/vm1/a.csv", "split"),
 ("several", H, "python3 /home/dev/work/lint.py /nod/vm1/srv/api", "split"),
 ("several", H, "echo x > /nod/vm1/tmp/x", "vm1"),
 ("several", H, "cat /nod/vm1/a.log 2>/dev/null | head", "vm1"),
 ("several", H, "cat /nod/vm1/a.log 2>&1 | head", "vm1"),
 ("several", H, "ls /nod/vm1/srv && ls", "refuse"),                         # the second ls means the hive
 ("several", H, "cat /nod/vm1/a.log; systemctl restart nginx", "refuse"),

 # /nod only as text
 ("text", A, "git commit -m 'copy settings from /nod/vm2'", "vm1"),
 ("text", A, "grep -rn '/nod/vm2' docs", "vm1"),
 ("text", A, "echo 'see /nod/vm2/srv' >> README.md", "vm1"),
 ("text", A, "ls # not /nod/vm2", "vm1"),
 ("text", H, "echo 'use cd /nod/vm1 first' > notes.txt", "hive"),
 ("text", A, "cat > notes.md <<'EOF'\nvm2 lives in /nod/vm2\nEOF", "vm1"),
 ("text", A, "python3 - <<'EOF'\nprint(open('/nod/vm2/etc/hostname').read())\nEOF", "refuse"),  # a program, not text
 ("text", H, "curl -s http://localhost/nod/vm1/status", "hive"),
 ("text", H, "ls /home/dev/nod/vm1", "hive"),
 ("text", H, "ls /nod/vm1x", "refuse"),
 ("text", H, "ls /nod/vm1/../vm2/etc", "refuse"),

 # Places written without /nod
 ("bare", A, "cat /etc/hostname", "vm1"),
 ("bare", H, "cat /etc/hostname", "hive"),
 ("bare", A, "rm -rf /srv/api/build", "vm1"),
 ("bare", A, "make > /tmp/build.log 2>&1; tail /tmp/build.log", "vm1"),
 ("bare", A, "d=$(mktemp -d) && cp -r . \"$d\"", "vm1"),
 ("bare", A, "hm exec vm2 -- cat /etc/hostname", "hive"),                   # hm itself always runs in the hive
 ("bare", H, "hm exec vm1 -- rm -rf /srv/x", "hive"),
 ("bare", H, "ssh vm1 cat /etc/hostname", "hive"),
 ("bare", H, "if [ -f x", "refuse"),                                        # does not parse
]

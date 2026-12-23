"""A second set, written after the two fixes that unseen.py led to. Counted once."""
H, A, B = "/home/dev/work", "/nod/vm1/srv/api", "/nod/vm2/srv/web"
CASES = [
 ("one place", H, "if [ -e /nod/vm1/srv/api/.env ]; then grep -c = /nod/vm1/srv/api/.env; fi", "vm1"),
 ("one place", H, "test -s /nod/vm2/etc/cron.d/job && cat /nod/vm2/etc/cron.d/job", "vm2"),
 ("one place", A, "DIR=${DIR:-src}; ls \"$DIR\"", "vm1"),
 ("one place", A, "case \"$(uname -s)\" in Linux) make linux;; *) make;; esac", "vm1"),
 ("one place", H, "cd /nod/vm1/srv/api && { npm test || { echo failed; exit 1; }; }", "vm1"),
 ("one place", H, "cd /nod/vm1/srv/api && for i in $(seq 1 3); do curl -s localhost:3000/$i; done", "vm1"),
 ("one place", H, "f=/nod/vm1/etc/app.ini; cp \"$f\" \"$f.bak\" && sed -i 's/a/b/' \"$f\" && diff \"$f.bak\" \"$f\"", "vm1"),
 ("one place", A, "timeout 20 npm test -- --grep 'login' 2>&1 | grep -E 'passing|failing'", "vm1"),
 ("one place", A, "echo \"$(date) done\" >> /var/log/deploy.log", "vm1"),
 ("one place", H, "ls -la /nod/vm2/srv; du -sh /nod/vm2/srv/*", "vm2"),
 ("several", H, "ls /nod/vm1/srv /nod/vm2/srv", "split"),
 ("several", H, "cp -r /nod/vm1/srv/api/dist /nod/vm2/srv/web/", "split"),
 ("several", H, "F=/etc/hosts; diff /nod/vm1$F /nod/vm2$F", "split"),
 ("unclear", H, "if [ \"$1\" = a ]; then D=/nod/vm1; else D=/nod/vm2; fi; rm -rf $D/tmp/x", "refuse"),
 ("unclear", H, "D=/nod/vm1/srv; [ -d \"$D\" ] || D=/nod/vm2/srv; cp app.conf $D/", "refuse"),
 ("unclear", H, "cd /nod/vm1/srv/api && npm run build; cp -r dist /home/dev/work/", "vm1"),
 ("unclear", A, "make && cp dist/app /nod/vm2/srv/ && ssh vm2 systemctl restart app", "refuse"),
 ("unclear", H, "cat /nod/vm1/x; cat notes.txt", "refuse"),
 ("unclear", H, "rm -rf ${BUILD_DIR}/nod/vm1/x", "hive"),
 ("unclear", A, "cd - && rm -rf build", "vm1"),
]

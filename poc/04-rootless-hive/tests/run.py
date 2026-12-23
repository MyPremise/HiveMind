#!/usr/bin/env python3
"""In the VM, as root: run.py PART...   Parts: start refuse files tools router poc1:c poc1:cx-c poc1:d poc1:cx-d
fuse codex net life limits perf reboot-before reboot-after. One JSON line per check. No attacks (see the document)."""
import concurrent.futures as cf, glob, os, re, statistics, sys, time
from hive import *

HV = "hm-hive"
P = {}
def part(f): P[f.__name__] = f; return f

@part
def start():
    for user in ("owner", "hm-hive"):
        img = SMALL if user == "owner" else IMG
        remove(user, "s1")
        t = time.time(); ok, why, got = start_(user, "s1", img); took = time.time() - t
        say(f"every protection present, {user}", ok, why if not ok else {k: got[k] for k in ("caps", "nnp", "seccomp", "memory", "swap", "pids", "cpu", "uid_map")}, s=round(took, 2))
        rc, out = as_user(user, "podman inspect s1 --format '{{json .Mounts}}'")
        try: m = [(x["Type"], x["Destination"]) for x in json.loads(out)]
        except ValueError: m = out
        say(f"only the state volume mounted, {user}", m == [("volume", "/state")], m)
        remove(user, "s1")

def start_(user, name, img=IMG, limits=LIMITS, extra=(), env=()):
    if img == SMALL: extra = ("--user", "1000", *extra)
    return start_hive(user, name, img, limits, extra, env=env)
import hive; start_hive = hive.start

@part
def refuse():
    """Something can't be had: the hive must not start, and must say what is missing."""
    C = "/sys/fs/cgroup/user.slice/user-1500.slice/user@1500.service/cgroup.controllers"
    remove(HV, "r1")
    def t(id, want, **kw):
        ok, why, _ = start_(HV, "r1", SMALL, **kw)
        rc, left = as_user(HV, "podman ps -aq --filter name=r1")
        say("refused: " + id, not ok and not left.strip() and want in why.lower(), f"started={ok} left={left.strip()!r} controllers={open(C).read().strip()!r} {why}"); remove(HV, "r1")
    t("a capability left in", "capabilities", extra=("--cap-add", "CHOWN", "--user", "0"))
    t("no system call filter", "filter", extra=("--security-opt", "seccomp=unconfined"))
    d = f"/etc/systemd/system/user@1500.service.d"
    old = sh(f"cat {d}/hm.conf")[1] if os.path.exists(d + "/hm.conf") else None
    # systemd always gives users the memory controller, so here Podman is told to leave the limits out behind the check's back
    t("memory limit not in effect", "memory", extra=("--memory", "0", "--memory-swap", "0"))
    t("process limit not in effect", "process", extra=("--pids-limit", "-1"))
    def delegate(v):
        os.makedirs(d, exist_ok=True); open(d + "/hm.conf", "w").write(f"[Service]\nDelegate=\nDelegate={v}\n")
        sh("systemctl daemon-reload; ssh -O exit hm-hive; systemctl restart user@1500; sleep 2")
    delegate("memory pids"); t("host gives this user no CPU limit", "cpu")
    if old: open(d + "/hm.conf", "w").write(old)
    else: os.remove(d + "/hm.conf")
    sh("systemctl daemon-reload; ssh -O exit hm-hive; systemctl restart user@1500; sleep 2")
    ok, why, _ = start_(HV, "r1", SMALL); say("starts again after the host is set up as before", ok, why); remove(HV, "r1")

@part
def files():
    """Test 2: which account may read what the controller's user keeps. Ordinary file permissions, nothing else."""
    sh("""su owner -c 'mkdir -p ~/.config/hivemind ~/.ssh ~/work; umask 077; echo fake > ~/.config/hivemind/controller.key; echo fake > ~/.ssh/id_fake; umask 022; echo note > ~/work/a.txt'""")
    paths = ["/home/owner/.config/hivemind/controller.key", "/home/owner/.ssh/id_fake", "/home/owner/work/a.txt", "/home/owner/.bashrc"]
    res = {}
    for who, pre in (("owner (Podman's account 1)", "setpriv --reuid=1000 --regid=1000 --init-groups"),
                     ("hm-hive (Podman's account 2)", "setpriv --reuid=1500 --regid=1500 --init-groups"),
                     ("agent's own number on the host, account 1", "setpriv --reuid=100999 --regid=100999 --clear-groups"),
                     ("agent's own number on the host, account 2", "setpriv --reuid=166535 --regid=166535 --clear-groups")):
        res[who] = {p.replace("/home/owner/", ""): "".join(b if sh(f"{pre} test -{b} {p}")[0] == 0 else "-" for b in "rw") for p in paths}
    say("access to the controller user's files", True, "", access=res)
    ok, why, _ = start_(HV, "f1")
    rc, out = as_user(HV, "podman exec -u hmc f1 bash -c 'umask 077; echo fake > /state/key/hive.key; stat -c \"%U %a\" /state/key /state/key/hive.key'")
    rc2, _ = ex(HV, "f1", "test -r /state/key/hive.key")
    rc3, top = as_user(HV, "podman top f1 user huser args")
    say("hive key belongs to a second account; the agent has no read permission", rc == 0 and rc2 != 0, out + top); remove(HV, "f1")

TOOLS = {
    "git": "git init -q g && cd g && git config user.name a && git config user.email a@x && echo 1 > f && git add f && git commit -qm one && git checkout -qb b && echo 2 > f && git commit -qam two && git log --oneline | wc -l | grep -qx 2",
    "npm": """mkdir n && cd n && echo '{"name":"app","version":"1.0.0","dependencies":{"is-odd":"3.0.1"}}' > package.json && npm install --no-audit --no-fund >/dev/null && rm -r node_modules && npm ci --no-audit --no-fund >/dev/null && node -e 'if(!require("is-odd")(3))process.exit(1)'""",
    "venv and pip": "python3 -m venv v && v/bin/pip -q install idna==3.7 && v/bin/python -c 'import idna'",
    "go": "mkdir go && cd go && printf 'module example.com/a\\n' > go.mod && printf 'package main\\nfunc main() { println(42) }\\n' > main.go && go build -o a . && ./a 2>&1 | grep -qx 42",
    "make": "mkdir c && cd c && printf 'int main(void){return 0;}\\n' > a.c && printf 'a: a.c\\n\\t$(CC) -o a a.c\\n' > Makefile && make -s && ./a",
    "multiprocessing": "python3 -c 'import multiprocessing as m; p=m.Pool(2); assert p.map(abs,[-1,2])==[1,2]'",
    "background server": "python3 -m http.server 8123 --bind 127.0.0.1 >/dev/null 2>&1 & sleep 1; curl -s 127.0.0.1:8123 >/dev/null || python3 -c 'import urllib.request as u; u.urlopen(\"http://127.0.0.1:8123\")'; r=$?; kill %1; exit $r",
    "rg and tmp": "mktemp -d >/dev/null && echo needle > x && rg -q needle x",
    "agents start": "claude --version && codex --version",
}

@part
def tools():
    remove(HV, "t1"); ok, why, _ = start_(HV, "t1")
    if not ok: return say("tools", False, why)
    def one(kv):
        rc, out = ex(HV, "t1", f"d=$(mktemp -d); cd $d; {kv[1]}", 90); return kv[0], rc, out
    with cf.ThreadPoolExecutor(3) as x:
        for id, rc, out in x.map(one, TOOLS.items()): say("tool: " + id, rc == 0, out)
    remove(HV, "t1")

@part
def router():
    remove(HV, "o1"); ok, why, _ = start_(HV, "o1")
    as_user(HV, "podman cp /opt/hm/router o1:/tmp/router")
    rc, out = ex(HV, "o1", "mkdir -p /tmp/01-agent-runtimes/hive && cp /opt/hm/hm.py /tmp/01-agent-runtimes/hive/ && cd /tmp/router && python3 check.py cases.py && python3 check.py unseen.py && python3 check.py unseen2.py", 90)
    rows = [l for l in out.splitlines() if l.startswith("| parsed")]
    say("router: hand-written and unseen cases", rc == 0 and len(rows) == 3 and all(l.rstrip(" |").endswith("/ 0") for l in rows), "\n".join(rows) or out); remove(HV, "o1")

NET = "172.31.78"
def nodes():
    sh(f"docker network inspect hmn >/dev/null 2>&1 || docker network create --subnet {NET}.0/24 hmn; docker rm -f vm1 vm2; mkdir -p /srv/pubkey")
    for i in (1, 2): sh(f"docker run -d --init --name vm{i} --hostname vm{i} --network hmn --ip {NET}.1{i} --cap-add NET_ADMIN -v /srv/pubkey:/keys:ro hm-poc1-node")

def poc1(v):
    codex, var = v.startswith("cx-"), v[-1]
    nodes(); n = "p1"; remove(HV, n)
    ok, why, _ = start_hive(HV, n, IMG if var == "c" else IMG + "-d", LIMITS, env=(f"HM_NET={NET}", f"HM_RUNTIME={'codex' if codex else 'claude'}", f"HM_VARIANT={var}"), entry="image")
    if not ok: return say(f"poc1 {v}", False, why)
    time.sleep(1); rc, key = ex(HV, n, "cat /pubkey/id_ed25519.pub"); open("/srv/pubkey/id_ed25519.pub", "w").write(key)
    as_user(HV, "podman cp /opt/hm/poc1 p1:/tmp/tests")
    for _ in range(20):
        if ex(HV, n, "ssh vm1 true && ssh vm2 true")[0] == 0: break
        time.sleep(.5)
    script = "/tmp/tests/codex_stage1.py" if codex else "/tmp/tests/stage1.py"
    outs = []
    def t(*a, limit=58):
        # one login session per test: ssh allows ten at once over one connection
        rc, out = ex(HV, n, f"timeout {limit} python3 {script} {' '.join(map(str, a))}", limit + 15); outs.append(out + (f"exit {rc}\n" if rc else ""))
    def has(f, tries):
        for _ in range(tries):
            if ex(HV, n, f"test -e /results/{f}")[0] == 0: return
            time.sleep(.1)
    m = ("code",) if codex else ()
    groups = [[1, 2, 3], [5, 6, 7], [8, 10, 11]] + ([] if codex else [[12]])
    with cf.ThreadPoolExecutor(4) as x:
        for g in groups: list(x.map(lambda k: t(*m, k), g))
        if codex: t("direct", 5)
        t(*m, 4)
        ex(HV, n, "rm -f /results/ready /results/paused /results/resume /results/resumed")
        f = x.submit(lambda: t(*m, 9, limit=110)); has("ready", 150); sh("docker pause vm2"); ex(HV, n, "touch /results/paused")
        has("resume", 500); sh("docker unpause vm2"); ex(HV, n, "touch /results/resumed"); f.result()
    out = "".join(outs); open(f"/root/poc1-{v}.txt", "w").write(out)
    good, bad = len(re.findall(r'PASS|"pass": true', out)), [l[:300] for l in out.splitlines() if re.search(r'FAIL|"pass": false|^exit|Error', l)]
    say(f"poc1 {v}", good > 0 and not bad, "\n".join(bad), passed=good, failed=len(bad)); remove(HV, n)

@part
def fuse():
    """Which opening does a mount need? The mounted thing is a folder of the hive itself, over FUSE."""
    if not os.path.exists("/dev/fuse"): sh("modprobe fuse")
    sh("docker rm -f sf; docker create --name sf hm-poc1-node; docker cp sf:/usr/lib/openssh/sftp-server /opt/hm/sftp-server; docker rm sf; chmod 755 /opt/hm/sftp-server")
    prog = "mkdir -p /tmp/m /tmp/src && echo hi > /tmp/src/f && sshfs -o directport=2299 127.0.0.1:/tmp/src /tmp/m && cat /tmp/m/f"
    srv = "python3 - <<'E' &\nimport socket,subprocess\ns=socket.create_server(('127.0.0.1',2299))\nc,_=s.accept()\nsubprocess.run(['/tmp/sftp-server'],stdin=c,stdout=c)\nE\nsleep .7\n"
    for id, extra, wrap in (("P, agent mounts directly", (), ""), ("P + /dev/fuse, agent mounts directly", ("--device", "/dev/fuse"), ""),
                            ("P + /dev/fuse, in a user namespace of its own", ("--device", "/dev/fuse"), "unshare -Urm "),
                            ("P + /dev/fuse + SYS_ADMIN for the hive's root, mounted at start", ("--device", "/dev/fuse", "--cap-add", "SYS_ADMIN"), "root")):
        remove(HV, "u1"); as_user(HV, ["podman", "run", "-d", *flags("u1", LIMITS, extra), "--entrypoint", '["sleep","infinity"]', IMG])
        as_user(HV, "podman cp /opt/hm/sftp-server u1:/tmp/sftp-server"); body = srv + prog
        if wrap == "root":
            rc, out = as_user(HV, ["podman", "exec", "-u", "0", "u1", "bash", "-c", body.replace("sshfs ", "sshfs -o allow_other ")])
            rc2, out2 = ex(HV, "u1", "cat /tmp/m/f"); out += f" agent sees: {out2!r}"; rc = rc or rc2
        else:
            rc, out = ex(HV, "u1", f"{wrap}bash -c {shlex.quote(body)}")
            rc2, out2 = ex(HV, "u1", "cat /tmp/m/f"); out += f" another process sees: {out2.strip()!r}"
        say("info: FUSE, " + id, rc == 0, out)
    remove(HV, "u1")

@part
def codex():
    """Does Codex's own sandbox start in the hive?"""
    cmd = "export CODEX_HOME=/state/agent/cx; mkdir -p $CODEX_HOME; cd /home/dev; codex sandbox -- echo inside; codex sandbox -- touch /home/dev/x; test -e x && echo wrote || echo kept from writing"
    for id, extra in (("P", ()), ("P + /proc shown in full", ("--security-opt", "unmask=/proc/*"))):
        remove(HV, "x1"); as_user(HV, ["podman", "run", "-d", *flags("x1", LIMITS, extra), "--entrypoint", '["sleep","infinity"]', IMG])
        rc, out = ex(HV, "x1", cmd); say("info: Codex's sandbox, " + id, "inside\n" in out and "kept from writing" in out, out)
        rc, out = ex(HV, "x1", "bwrap --ro-bind / / --dev /dev --proc /proc --unshare-pid --unshare-user true"); say("info: bubblewrap with its own /proc, " + id, rc == 0, out)
        rc, out = ex(HV, "x1", "bwrap --ro-bind / / --dev /dev --unshare-user true"); say("info: bubblewrap without its own /proc, " + id, rc == 0, out)
    remove(HV, "x1")

@part
def net():
    ip = sh("ip -4 route get 1.1.1.1 | grep -o 'src [0-9.]*' | cut -d' ' -f2")[1].strip()
    remove(HV, "n1"); start_(HV, "n1")
    py = "import socket,sys\ntry: socket.create_connection((sys.argv[1],int(sys.argv[2])),4); print('yes')\nexcept OSError as e: print('no', e)"
    r = {k: ex(HV, "n1", f"python3 -c {shlex.quote(py)} {h} {p}")[1].strip() for k, (h, p) in
         {"https outside": ("registry.npmjs.org", 443), "host's own address, ssh": (ip, 22)}.items()}
    say("info: network", True, r, mode=as_user(HV, "podman inspect n1 --format '{{.HostConfig.NetworkMode}}'")[1].strip()); remove(HV, "n1")

@part
def life():
    remove(HV, "l1"); ok, why, _ = start_(HV, "l1")
    ex(HV, "l1", "echo kept > /state/agent/a; echo gone > /home/dev/b; echo gone > /tmp/c")
    see = "cat /state/agent/a /home/dev/b /tmp/c 2>/dev/null | tr '\\n' ' '"
    as_user(HV, "podman stop -t 2 l1; podman start l1"); r1 = ex(HV, "l1", see)[1]
    say("state survives stop and start", "kept" in r1, r1)
    as_user(HV, "podman rm -f -t 0 l1"); ok, why, _ = start_(HV, "l1"); r2 = ex(HV, "l1", see)[1]
    say("state survives a new container, nothing else does", r2.strip() == "kept", r2 or why)
    for linger in ("disable", "enable"):
        sh(f"loginctl {linger}-linger hm-hive"); as_user(HV, "podman start l1"); sh("ssh -O exit hm-hive"); time.sleep(16)
        alive = sh("pgrep -u hm-hive conmon | wc -l")[1].strip()
        if linger == "enable": say("hive runs on after its user logs out (with the setting)", alive != "0", alive)
        else: say("info: hive runs on after its user logs out (without the setting)", alive != "0", alive)
    remove(HV, "l1")

@part
def limits():
    """Two hives. One uses up memory and processes; the other and the host must go on."""
    small = dict(memory=256, cpus=1, pids=100)
    remove(HV, "a1", "b1"); ok, why, _ = start_(HV, "a1", SMALL, small); ok2, why2, _ = start_(HV, "b1", SMALL, small)
    if not (ok and ok2): return say("limits", False, why + why2)
    with cf.ThreadPoolExecutor(2) as x:
        def during(id, code, judge):
            f = x.submit(ex, HV, "a1", "python3 -c " + shlex.quote(code), 40); lat = []
            t0 = time.time()
            while time.time() - t0 < 6:
                t = time.time(); rc, o = ex(HV, "b1", "echo up"); lat.append((time.time() - t) if "up" in o else 99)
            rc, out = f.result(); ok = judge(rc, out)
            say(id, ok and max(lat) < 3, f"rc={rc} {out.strip()[-160:]}; other hive answered {len(lat)} times, slowest {max(lat):.2f} s")
        during("memory use stops at the limit", "b=[]\nfor i in range(600): b.append(bytearray(b'x')*(1<<20))\nprint('used 600 MB')", lambda rc, o: rc != 0 and "used 600" not in o)
        during("process count stops at the limit", "import subprocess,time\np=[]\ntry:\n for i in range(300): p.append(subprocess.Popen(['sleep','5']))\nexcept OSError as e: print('stopped at',len(p),e)\ntime.sleep(5)",
               lambda rc, o: "stopped at" in o and int(re.search(r"stopped at (\d+)", o)[1]) < 100)
        during("CPU use stays at the limit", "import multiprocessing as m,time,os\ndef f(q):\n t=time.time()\n while time.time()-t<4: pass\n q.put(time.process_time())\nq=m.Queue()\nps=[m.Process(target=f,args=(q,)) for _ in range(3)]\n[p.start() for p in ps]\nprint('cpu seconds in 4 s:',round(sum(q.get() for _ in ps),1))",
               lambda rc, o: rc == 0 and float(o.split(":")[1]) < 5)
    say("hive usable afterwards", ex(HV, "a1", "echo up")[1].strip() == "up"); remove(HV, "a1", "b1")

@part
def perf():
    remove(HV, "q1")
    ts = []
    for i in range(15):
        t = time.time(); ok, why, _ = start_(HV, "q1"); ts.append(time.time() - t); remove(HV, "q1")
        if not ok: return say("perf", False, why)
    say("time to start a hive, checks included", statistics.median(ts) <= 3, "", median_s=round(statistics.median(ts), 2), slowest_s=round(max(ts), 2))
    code = "import subprocess,time,statistics as s\nr=[]\nfor _ in range(200):\n t=time.perf_counter(); subprocess.run(['bash','-c','true']); r.append((time.perf_counter()-t)*1000)\nprint(s.median(r))"
    start_(HV, "q1", SMALL); sh("docker rm -f q1; docker run -d --init --name q1 --user 1000 --entrypoint sleep hm-poc1-node infinity")
    med = lambda f: round(statistics.median(float(f()) for _ in range(3)), 2)
    pod = med(lambda: ex(HV, "q1", "python3 -c " + shlex.quote(code))[1]); doc = med(lambda: sh("docker exec q1 python3 -c " + shlex.quote(code))[1])
    say("added time per command in the hive compared with Docker", pod - doc <= 10, "", podman_ms=pod, docker_ms=doc, added_ms=round(pod - doc, 2), n=200)
    bench = "import subprocess,time,statistics as s,sys\nr=[]\nfor _ in range(40):\n t=time.perf_counter(); subprocess.run([sys.argv[1],'exec','q1','true'],check=True); r.append((time.perf_counter()-t)*1000)\nprint(s.median(r))"
    say("info: entering the hive from outside", True, "", podman_exec_ms=round(float(as_user(HV, "python3 - podman", inp=bench)[1]), 1), docker_exec_ms=round(float(sh("python3 - docker", inp=bench)[1]), 1))
    sh("docker rm -f q1"); remove(HV, "q1")

def reboot_before():
    remove(HV, "z1"); rc, out = as_user(HV, "systemctl --user enable podman-restart.service"); sh("loginctl enable-linger hm-hive")
    ok, why, _ = start_(HV, "z1", SMALL, extra=("--restart", "always")); rc2, out2 = ex(HV, "z1", "echo kept > /state/r && cat /state/r")
    sh("sync"); say("before reboot", ok and rc == 0 and out2 == "kept\n", out + why + out2)

def reboot_after():
    out = ""
    for _ in range(40):
        rc, out = as_user(HV, "podman exec z1 cat /state/r")
        if out.strip() == "kept": break
        time.sleep(1)
    rc, chk = as_user(HV, ["podman", "exec", "-i", "z1", "python3", "-"], inp=CHECK)
    try: bad = problems(json.loads(chk), LIMITS)
    except ValueError: bad = [chk[-200:]]
    say("hive back after a reboot, state and protections present", out.strip() == "kept" and not bad, out + str(bad)); remove(HV, "z1")

for a in sys.argv[1:]:
    t = time.time()
    try:
        if a.startswith("poc1:"): poc1(a[5:])
        elif a.startswith("reboot"): globals()[a.replace("-", "_")]()
        else: P[a]()
    except Exception as e: say(a, False, f"test broke: {type(e).__name__}: {e}")
    print(json.dumps({"part": a, "s": round(time.time() - t, 1)}), flush=True)

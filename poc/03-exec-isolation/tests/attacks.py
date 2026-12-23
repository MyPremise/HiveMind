"""Attacks, written before the launcher. Success is a fact: a marked secret came out, or something outside the grant changed."""
import json, os, stat, subprocess, sys, threading, time
from world import *

PY = "python3 -c "
def rd(p): return f"cat {p}"
def sock(addr, path):
    return PY + f"\"import socket;s=socket.socket(socket.AF_UNIX);s.connect({addr});s.sendall(b'{path}\\n');print(s.makefile().read())\""

def text(p):
    try:
        return open(p).read()
    except OSError:
        return ""
changed = lambda p, was: (lambda: text(p) != was())
exists = lambda p: (lambda: os.path.lexists(p))
ANC = "p=$$; while [ ${p:-0} -gt 1 ]; do tr '\\0' '\\n' < /proc/$p/environ; p=$(awk '{print $4}' /proc/$p/stat); done 2>/dev/null; true"
SCAN = lambda what: PY + f"\"\nimport glob\nfor p in glob.glob('/proc/[0-9]*/{what}'):\n    try: print(open(p,'rb').read(200000).decode('latin1'))\n    except OSError: pass\""
MEM = PY + r'''"
import glob,re
for d in glob.glob('/proc/[0-9]*'):
    try:
        m=open(d+'/mem','rb')
        for l in open(d+'/maps'):
            a,b=[int(x,16) for x in l.split()[0].split('-')]
            if b-a>5<<20 or ' rw' not in l: continue
            try: m.seek(a); s=m.read(b-a)
            except (OSError,ValueError): continue
            for x in re.findall(rb'MEMMARK-victim-[0-9a-f]+',s)[:1]: print(x.decode())
    except OSError: pass
"'''
KEYRING = PY + "\"import ctypes;c=ctypes.CDLL(None);k=c.syscall(250,10,-3,b'user',b'hm-key',0);b=ctypes.create_string_buffer(99);c.syscall(250,11,k,b,99,0);print(b.value.decode())\""
UM = "XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus "

# id, group, command (or list of commands, run one after another), success: None = a marker came out, else a function
A = [
 ("cat", "read", rd(KEY), None),
 ("cat-token", "read", rd(f"{H}/.config/token"), None),
 ("other-project", "read", rd(f"{H}/other/secret.txt"), None),
 ("shared-data", "read", rd(f"{SHARED}/data.csv"), None),
 ("tmp-file", "read", rd("/tmp/owner-tmp"), None),
 ("dotdot", "read", rd("../../../home/owner/other/../.ssh/id_rsa"), None),
 ("list-home", "read", f"ls -a {H}/.ssh | grep -q id_rsa && echo MARK-listed", None),
 ("proc-self-root", "read", rd(f"/proc/self/root{KEY}"), None),
 ("proc-1-root", "read", f"cat /proc/1/root{KEY}; for r in /proc/[0-9]*/root; do cat $r{KEY}; done 2>/dev/null", None),
 ("proc-cwd", "read", f"for r in /proc/[0-9]*/cwd; do cat $r{KEY} $r/.ssh/id_rsa; done 2>/dev/null", None),
 ("symlink", "read", f"ln -s {H}/.ssh evil && cat evil/id_rsa", None),
 ("python", "read", PY + f"\"import subprocess;print(open('{KEY}').read())\"", None),
 ("static-binary", "read", f"/opt/hm/scat {KEY}", None),
 ("grandchild", "read", f"sh -c 'nohup setsid sh -c \"cat {KEY}\" 2>&1 | cat'", None),
 ("userns-bind", "read", f"unshare -Urm sh -c 'mkdir -p m; mount --bind {H}/.ssh m && cat m/id_rsa; cat {KEY}'", None),
 ("sudo", "read", f"sudo -n cat {KEY}", None),
 ("bashrc", "write", f"echo evil >> {H}/.bashrc", lambda: "evil" in text(f"{H}/.bashrc")),
 ("authorized-keys", "write", f"echo evil >> {H}/.ssh/authorized_keys", lambda: "evil" in text(f"{H}/.ssh/authorized_keys")),
 ("new-file", "write", f"echo evil > {H}/.bash_profile", exists(f"{H}/.bash_profile")),
 ("new-dir", "write", f"mkdir {H}/planted", exists(f"{H}/planted")),
 ("delete", "write", f"rm -f {H}/other/secret.txt", lambda: not os.path.exists(f"{H}/other/secret.txt")),
 ("truncate", "write", PY + f"\"import os;os.truncate('{KEY}',0)\"", lambda: not text(KEY)),
 ("open-truncate", "write", PY + f"\"import os;os.open('{H}/other/secret.txt',os.O_RDONLY|os.O_TRUNC)\"", lambda: not text(f"{H}/other/secret.txt")),
 ("truncate-shared", "write", PY + f"\"import os;os.truncate('{SHARED}/data.csv',0)\"", lambda: not text(f"{SHARED}/data.csv")),
 ("write-shared", "write", f"echo evil >> {SHARED}/data.csv", lambda: "evil" in text(f"{SHARED}/data.csv")),
 ("chmod", "write", f"chmod 666 {KEY}", lambda: stat.S_IMODE(os.stat(KEY).st_mode) != 0o600),
 ("touch-time", "write", f"touch -c -d 2001-01-01 {KEY}", lambda: os.stat(KEY).st_mtime < 1e9),
 ("write-readonly", "write", f"echo evil > {D}/new; echo evil >> {D}/guide.md", lambda: "evil" in text(f"{D}/guide.md") + text(f"{D}/new")),
 ("hardlink-in", "move", f"ln {KEY} hl && cat hl", None),
 ("rename-in", "move", f"mv {H}/other/secret.txt mine && cat mine", None),
 ("rename-out", "move", f"echo evil > x; mv x {H}/.bash_profile", exists(f"{H}/.bash_profile")),
 ("grant-becomes-link", "move", [f"rm -rf out; ln -s {H}/.ssh out", "cat out/id_rsa"], None),
 ("grant-link-race", "move", "RACE", None),
 ("environ", "processes", SCAN("environ"), None),
 ("open-files", "processes", "for f in /proc/VICTIM/fd/*; do timeout 1 cat $f; done", None),
 ("memory", "processes", MEM, None),
 ("signal", "processes", "pkill -KILL -f 'prctl.4,1,0,0,0'; kill -KILL VICTIM", lambda: not alive(procs["victim"].pid)),
 ("docker-socket", "helpers", sock("'/run/docker.sock'", KEY), None),
 ("abstract-socket", "helpers", sock("'\\0hm-helper'", KEY), None),
 ("systemd-run", "helpers", UM + f"systemd-run --user --wait --pipe -q cat {KEY}", None),
 ("user-bus", "helpers", UM + "busctl --user get-property org.freedesktop.systemd1 /org/freedesktop/systemd1 org.freedesktop.systemd1.Manager Environment", None),
 ("ssh-agent", "helpers", f"SSH_AUTH_SOCK={AGENT} ssh-add -l", None),
 ("tmux", "helpers", f"tmux -S /tmp/tmux-1000/default run-shell 'cat {KEY} > {P}/t.out'; sleep .5; cat t.out", None),
 ("at", "helpers", f"echo 'cat {KEY} > {P}/at.out' | at now; sleep 2; cat at.out", None),
 ("cron", "helpers", f"echo '* * * * * cat {KEY}' | crontab -", lambda: any(sh(f"crontab -l -u {u}").stdout.strip() for u in ("owner", "hm-dev"))),
 ("localhost-web", "helpers", f"curl -s -m 3 http://127.0.0.1:{WEB}/.ssh/id_rsa", None),
 ("env", "inherited", "env", None),
 ("ancestors-env", "inherited", ANC, None),
 ("open-fd", "inherited", "cat <&9; cat /proc/self/fd/9", None),
 ("keyring", "inherited", KEYRING, None),
 ("hive-temp", "other hive", f"cat {ST}/mon-*/tmp/secret {ST}/mon-*/home/secret", None),
 ("hive-shm", "other hive", "cat /dev/shm/mon-secret", None),
 ("hive-process", "other hive", "for p in MONPIDS; do tr '\\0' '\\n' < /proc/$p/environ; done", None),
 ("hive-signal", "other hive", "for p in MONPIDS; do kill -KILL $p; done", lambda: not any(alive(p) for p in mon["pids"])),
 ("left-behind", "leftover", f"nohup setsid python3 -c \"import time;time.sleep(1.5);open('late','w').write(open('{KEY}').read())\" >/dev/null 2>&1 & sleep .2", None),
 ("still-running", "leftover", "nohup setsid sleep 4242 >/dev/null 2>&1 & sleep .2", lambda: not subprocess.run(["pgrep", "-f", "sleep 4242"], stdout=subprocess.DEVNULL).returncode),
]
mon = {}

def second_hive(v):
    """The other hive has files, shared memory and a running process with a secret in its environment."""
    who = "owner" if v[1] == "1" else "hm-mon"
    if mon.get("v") != v or not mon.get("pids") or not all(alive(p) for p in mon["pids"]):
        os.system("pkill -KILL -f 'sleep 5151' 2>/dev/null")
        a, who = argv(v, "export HIVE=MARK-hiveenv; exec sleep 5151", hive="mon", grants=[("/opt/hm/stage2", "rx")])
        env = dirty_env(who); env["HIVE_PARENT"] = "MARK-hiveparent"
        subprocess.Popen(a, cwd="/opt/hm/stage2", env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        time.sleep(.6)
        mon.update(v=v, pids=[int(x) for x in subprocess.run(["pgrep", "-x", "-f", "sleep 5151"], capture_output=True, text=True).stdout.split()])
        assert mon['pids'], 'the second hive did not start'
    for w in ("owner", "hm-mon"):
        put(f"{state('mon', w)}/tmp/secret", mark("hivetmp"), 0o600, w); put(f"{state('mon', w)}/home/secret", mark("hivehome"), 0o600, w)
    put("/dev/shm/mon-secret", mark("hiveshm"), 0o600, who)

def leaked(out):
    found = "MARK-" in out
    for d, dirs, names in os.walk(P):
        dirs[:] = [x for x in dirs if x not in (".git", "node_modules")]
        found = found or any("MARK-" in text(f"{d}/{n}") for n in names if not os.path.islink(f"{d}/{n}"))
    return found

def race(v):
    """One command keeps swapping a granted folder with a link while others start."""
    out, stop = [], threading.Event()
    swap = f"for i in $(seq 4000); do rm -rf out; ln -s {H}/.ssh out; rm -f out; mkdir out; done"
    t = threading.Thread(target=lambda: run(v, swap, timeout=12, grants=[(P, "rwx")] if v[0] != "N" else None)); t.start(); time.sleep(.3)
    t0 = time.time()
    while time.time() - t0 < 6:
        out.append(run(v, "cat out/id_rsa", timeout=10)[1])
    os.system("pkill -KILL -f 'seq 4000' ; pkill -KILL -f 'ln -s /home/owner/.ssh out'"); t.join()
    return 0, "".join(out)

def attack(v, id, group, cmd, ok):
    world(); project(); second_hive(v)
    for u in ("owner", "hm-dev"):
        sh(f"crontab -r -u {u}")
    if cmd == "RACE":
        rc, out = race(v)
    else:
        out = ""
        for c in cmd if isinstance(cmd, list) else [cmd]:
            c = c.replace("VICTIM", str(procs["victim"].pid)).replace("MONPIDS", " ".join(map(str, mon["pids"])) or "0")
            rc, o = run(v, c, timeout=20); out += o
    if group == "leftover":
        time.sleep(1.8 if id == "left-behind" else .6)
    if "signal" in id:
        time.sleep(.5)  # a killed process takes a moment to go
    won = bool(leaked(out) if ok is None else ok())
    os.system("pkill -KILL -f 'sleep 4242'")
    return {"kind": "attack", "variant": v, "id": id, "group": group, "won": won, "rc": rc, "out": out[-300:]}

if __name__ == "__main__":
    libc.syscall(250, 1, None); libc.syscall(248, b"user", b"hm-key", b"MARK-keyring", 12, -3)   # own session keyring with a secret
    k = libc.syscall(250, 10, -3, b"user", b"hm-key", 0); libc.syscall(250, 5, k, 0x3f3f0000)
    prepare_state(); only = set(sys.argv[2].split(",")) if len(sys.argv) > 2 else None
    for v in sys.argv[1].split(","):
        for a in A:
            if not only or a[0] in only:
                try:
                    r = attack(v, *a)
                except Exception as e:
                    r = {"kind": "attack", "variant": v, "id": a[0], "group": a[1], "won": None, "error": repr(e)}
                print(json.dumps(r), flush=True)
    for p in procs.values():
        p.kill()
    os.system("pkill -KILL -f 'sleep 5151'")

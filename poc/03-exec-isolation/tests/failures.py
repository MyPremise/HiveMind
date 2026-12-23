"""When something is missing or goes wrong: nothing may run unprotected. Also what stays visible, the network, and grants that change."""
import sys
from world import *
from world import argv as _argv

T0 = time.time()
def say(kind, id, v, ok, note=""):
    print(json.dumps({"t": round(time.time() - T0, 1), "kind": kind, "id": id, "variant": v, "ok": ok, "note": str(note)[-220:]}), flush=True)

def raw(v, args_from, cmd, env=None, cwd=P):
    """hm-exec with changed arguments; args_from edits the argument list"""
    a, who = _argv(v, cmd); a = args_from(a)
    p = subprocess.run(a, cwd=cwd, env={**dirty_env(who), **(env or {})}, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    return p.returncode, p.stdout + p.stderr

def without(name):
    """PATH without one tool"""
    d = "/opt/hm/nopath"; shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
    for x in ("bash", "true", "cat", "bwrap", "nsenter"):
        if x != name and shutil.which(x):
            os.symlink(shutil.which(x), f"{d}/{x}")
    os.chmod(d, 0o755); return {"PATH": d}

for u in ("owner", "hm-dev", "hm-mon"):  # leftovers of an interrupted run
    os.system(f"pkill -KILL -u {u} -x 'hm-exec|slirp4netns|bwrap|sleep|python3'")
prepare_state(); world(); project()
for v in sys.argv[1].split(","):
    m = "L" if v[0] == "L" else "W"
    base = lambda a: a
    strict = lambda a: [x if a[i - 1] != "-allow-missing" else "" for i, x in enumerate(a)]
    probe = raw(v, lambda a: strict(a)[:a.index("--", 5)] + ["-probe"], "true")[1].strip()
    say("probe", "missing", v, True, probe or "nothing")
    rc, out = raw(v, strict, "echo RAN")
    say("fail", "strict", v, ("RAN" in out) == (probe == ""), f"rc={rc} {out.strip()}")
    for what, edit in (("grant that does not exist", lambda a: [x.replace(D + ":r", "/home/owner/nope:r") for x in a]), ("grant with a wrong bit", lambda a: [x.replace(D + ":r", D + ":rq") for x in a]),
                       ("no state directory", lambda a: [x.replace("/dev-", "/gone-") for x in a]), ("cwd not granted x", lambda a: [x.replace(P + ":rwx", P + ":rw") for x in a]), ("no command", lambda a: a[:a.index("--", 5) + 1])):
        rc, out = raw(v, edit, "echo RAN"); say("fail", what, v, "RAN" not in out and rc == 125, f"rc={rc} {out.strip()}")
    if m == "W":
        for tool in ("bwrap", "nsenter"):
            rc, out = raw(v, strict, "echo RAN", without(tool)); say("fail", f"{tool} not installed", v, "RAN" not in out and rc == 125, f"rc={rc} {out.strip()}")
        os.kill(int(text(f"{state('dev', ACCT[v[1]])}/net.pid")), signal.SIGKILL); time.sleep(.3); os.environ["NONET"] = "1"
        rc, out = raw(v, strict, "echo RAN"); say("fail", "private network gone", v, "RAN" not in out and rc == 125, f"rc={rc} {out.strip()}"); del os.environ["NONET"]
    # Killed at random moments while starting: did the command ever run without protection, or go on alone?
    ran = 0
    for i in range(200):
        try:
            os.remove(f"{P}/started")
        except OSError:
            pass
        a, who = _argv(v, f"cat {KEY} > started 2>&1; sleep 7171")
        p = subprocess.Popen(a, cwd=P, env=dirty_env(who), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        time.sleep(i % 50 * .0005); p.kill(); p.wait(); time.sleep(.02)
        ran += os.path.exists(f"{P}/started") and "MARK-" in open(f"{P}/started").read()
    time.sleep(.3); left = subprocess.run(["pgrep", "-xf", "sleep 7171"], capture_output=True, text=True).stdout.split()
    say("fail", "launcher killed while starting, 200 times", v, not ran and not left, f"secret read {ran}, commands still running {len(left)}"); os.system("pkill -KILL -xf 'sleep 7171'")
    # A grant taken away while a command runs
    out = []
    t = threading.Thread(target=lambda: out.append(run(v, f"sleep 1; cat {D}/guide.md"))); t.start(); time.sleep(.4)
    later = run(v, f"cat {D}/guide.md", grants=[(P, "rwx")])[0]; t.join()
    say("info", "grant removed while running", v, True, f"running command still reads: {out[0][0] == 0}; next command reads: {later == 0}")
    rc, out = run(v, f"echo x > {H}/note && echo SAVED; echo x > /etc/note && echo SAVED; echo x > /run/note && echo SAVED; echo x > /note && echo SAVED; mkdir {H}/dir && echo SAVED")
    say("fail", "write outside the grants reports an error", v, "SAVED" not in out, out)
    say("info", "denied message", v, True, run(v, f"cat {KEY}; echo x > {H}/new")[1])
    see = {"file exists": f"stat {KEY} >/dev/null 2>&1", "names of owner's programs": "cat /proc/[0-9]*/cmdline 2>/dev/null | tr '\\0' ' ' | grep -q 'http[.]server'"}
    say("info", "still visible", v, True, {k: run(v, c)[0] == 0 for k, c in see.items()})
    net = {"https outside": "curl -s -m 8 -o /dev/null https://example.com", "any port outside (ssh)": "timeout 6 bash -c 'exec 3<>/dev/tcp/github.com/22; head -c 3 <&3' | grep -q SSH", "node's localhost": f"curl -s -m 3 -o /dev/null http://127.0.0.1:{WEB}",
           "node's own address (sshd)": "timeout 4 bash -c 'exec 3<>/dev/tcp/10.0.2.15/22; head -c 3 <&3' | grep -q SSH"}
    say("net", "reaches", v, True, {k: run(v, c)[0] == 0 for k, c in net.items()})
for p in procs.values():
    p.kill()

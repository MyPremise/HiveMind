"""Runs in the VM as root. Starts hives the way `hm` should: ask for every protection, check each one, else don't start."""
import json, os, shlex, subprocess, time

IMG = "localhost/hm-poc4-hive"
SMALL = "docker.io/library/hm-poc1-node"
LIMITS = dict(memory=1200, cpus=3, pids=600)

def sh(cmd, timeout=60, inp=None):
    p = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=timeout, input=inp)
    return p.returncode, p.stdout + p.stderr

def as_user(user, args, timeout=60, inp=None):
    """A real login session of that user, as podman needs its systemd user instance."""
    p = subprocess.run(["ssh", user, args if isinstance(args, str) else shlex.join(args)], capture_output=True, text=True,
                       timeout=timeout, input=inp)
    return p.returncode, p.stdout + p.stderr

def flags(name, limits, extra=()):
    m = f"{limits['memory']}m"
    return ["--name", name, "--hostname", "hive", "--init", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--memory", m, "--memory-swap", m, "--cpus", str(limits["cpus"]), "--pids-limit", str(limits["pids"]),
            "-v", f"{name}-state:/state", *extra]

CHECK = r"""
import json
s = dict(l.split(":\t", 1) for l in open("/proc/self/status").read().splitlines() if ":\t" in l)
def g(f):
    try: return open("/sys/fs/cgroup/" + f).read().strip()
    except OSError: return None
print(json.dumps(dict(uid=s["Uid"].split()[0], caps=[s[k] for k in ("CapInh","CapPrm","CapEff","CapBnd","CapAmb")], nnp=s["NoNewPrivs"], seccomp=s["Seccomp"],
  memory=g("memory.max"), swap=g("memory.swap.max"), pids=g("pids.max"), cpu=g("cpu.max"),
  uid_map=open("/proc/self/uid_map").read().split(), host_mounts=[l.split()[4] for l in open("/proc/self/mountinfo") if l.split()[3] not in ("/",)])))
"""

def problems(got, limits):
    out = []
    if got["uid"] == "0": out.append("agent is root")
    if any(int(c, 16) for c in got["caps"]): out.append("capabilities")
    if got["nnp"] != "1": out.append("no_new_privs")
    if got["seccomp"] != "2": out.append("system call filter")
    if got["uid_map"][1] == "0": out.append("user namespace")
    if got["memory"] != str(limits["memory"] << 20): out.append("memory limit")
    if got["swap"] not in ("0",): out.append("swap limit")
    if got["pids"] != str(limits["pids"]): out.append("process limit")
    q = (got["cpu"] or "max 1").split()
    if q[0] == "max" or int(q[0]) / int(q[1]) != limits["cpus"]: out.append("CPU limit")
    return out

def start(user, name, image=IMG, limits=LIMITS, extra=(), cmd=("sleep", "infinity"), env=(), entry=""):
    """Returns (ok, message, facts). Until the check passes, only `sleep` runs in the hive."""
    e = [x for kv in env for x in ("-e", kv)]
    ent = ["--entrypoint", json.dumps(list(cmd))] if entry == "" else []
    rc, out = as_user(user, ["podman", "run", "-d", *flags(name, limits, extra), *e, *ent, image])
    if rc: as_user(user, ["podman", "rm", "-f", name]); return False, out.strip()[-300:], None
    rc, out = as_user(user, ["podman", "exec", "-i", name, "python3", "-"], inp=CHECK)
    try: got = json.loads(out)
    except ValueError: got = None
    bad = problems(got, limits) if got else ["check did not run: " + out[-200:]]
    if bad: as_user(user, ["podman", "rm", "-f", "-t", "0", name]); return False, "not started, missing: " + ", ".join(bad), got
    return True, "ok", got

def ex(user, name, cmd, timeout=60, inp=None, opt=()):
    return as_user(user, ["podman", "exec", *(["-i"] if inp is not None else []), *opt, name, "bash", "-c", cmd], timeout, inp)

def remove(user, *names):
    for n in names: as_user(user, ["podman", "rm", "-f", "-t", "0", n]); as_user(user, ["podman", "volume", "rm", "-f", n + "-state"])

def say(id, ok, note="", **kw):
    print(json.dumps({"id": id, "ok": ok, "note": str(note)[-500:], **kw}), flush=True)

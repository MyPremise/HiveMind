#!/usr/bin/env python3
"""How long one agent step takes: from the model asking for a tool until its result comes back.
Usage (inside the hive): python3 /tests/perf.py e2e|parts|files [label]"""
import json, os, statistics as st, subprocess, sys, time
sys.path.insert(0, os.path.dirname(__file__))
import mock_api, stage1

def summary(xs):
    xs = sorted(xs)
    return {"median": round(st.median(xs)), "p95": round(xs[int(len(xs) * .95) - 1]), "n": len(xs)}

def rx(way="rx"):
    return int(open(f"/sys/class/net/eth0/statistics/{way}_bytes").read())

def steps(name, step, n=22, warm=2, raw=False):
    """step: one step to repeat, or a list of steps"""
    marker = f"HMP{name}"
    if isinstance(step, list):
        n = len(step)
    before = len(mock_api.REQUESTS)
    r = stage1.agent(marker, step if isinstance(step, list) else [step] * n, timeout=100, extra=["--allowedTools", "Bash"])
    if any(x[1] for x in r):
        raise SystemExit(f"{name} failed: {[x[0] for x in r if x[1]][0][:300]}")
    mine = [mock_api.TIMES[i] for i in range(before, len(mock_api.REQUESTS)) if marker in json.dumps(mock_api.REQUESTS[i]["messages"])
            and mock_api.REQUESTS[i].get("tools")]
    ms = [(b[0] - a[1]) * 1000 for a, b in zip(mine, mine[1:])]
    return [round(x) for x in ms] if raw else summary(ms[warm:])

def timed(cmd, n=20, inp=b""):
    xs = []
    for _ in range(n):
        t = time.perf_counter(); subprocess.run(cmd, input=inp, capture_output=True); xs.append((time.perf_counter() - t) * 1000)
    return summary(xs)

def e2e(label):
    out = {}
    if label == "plain":  # hooks off (see run-perf.sh): what the runtime itself and plain ssh cost
        subprocess.run(["ssh", "-MNf", "-o", "ControlPersist=yes", "vm1"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        out["hive command"] = steps("a", stage1.bash("true"))
        out["ssh vm1, new connection"] = steps("b", stage1.bash("ssh -S none vm1 true"))
        out["ssh vm1, shared connection"] = steps("c", stage1.bash("ssh vm1 true"))
        open("/tmp/f.txt", "w").write("x\n" * 100)
        out["read local file"] = steps("d", ("Read", {"file_path": "/tmp/f.txt"}))
    else:
        out["hive command"] = steps("a", stage1.bash("cd -- /tmp && true"))
        out["node command"] = steps("b", stage1.bash("cat /nod/vm1/srv/lb/lb.cfg > /dev/null"))
        out["node command with cd"] = steps("c", stage1.bash("cd -- /nod/vm1/srv && true"))  # plain `cd <cwd> &&` would be stripped
        out["read node file"] = steps("d", ("Read", {"file_path": "/nod/vm1/srv/lb/lb.cfg"}))
    return out

def files():
    """File tools of the current variant. Every read is of a file not read before."""
    stage1.node("vm1", """mkdir -p /srv/perf; for i in $(seq 0 16); do seq 1 100 > /srv/perf/r$i-%d.txt; done; echo x=0 > /srv/perf/e.txt
[ -f /srv/perf/big.log ] || seq -f 'line %%010.0f some ordinary log text to make it longer' 1 400000 > /srv/perf/big.log""" % os.getpid())
    out = {"read a new file": steps("r", [stage1.rd(f"/nod/vm1/srv/perf/r{i}-{os.getpid()}.txt") for i in range(17)])}
    e = "/nod/vm1/srv/perf/e.txt"
    out["edit a file"] = steps("e", [stage1.rd(e)] + [stage1.ed(e, f"x={i}\n", f"x={i + 1}\n") for i in range(16)])
    before = rx()
    out["100 lines of a 24 MB log, five places (each)"] = steps("b", [stage1.rd("/nod/vm1/srv/perf/big.log", offset=1000 + 70000 * i, limit=100) for i in range(5)], raw=True)
    out["MB received for those five reads"] = round((rx() - before) / 1e6, 2)
    # Another program adds a line before each edit, so no copy of the file stays current
    before, sent = rx(), rx("tx")
    def big(i):
        def f():
            stage1.node("vm1", "echo more >> /srv/perf/big.log")
            n = f"{1000 + i:010}"
            return stage1.ed("/nod/vm1/srv/perf/big.log", f"line {n} some", f"line {n} SOME")
        return f
    stage1.node("vm1", "sed -i 's/SOME/some/' /srv/perf/big.log")
    out["edit a 24 MB log that keeps growing (each)"] = steps("g", [stage1.rd("/nod/vm1/srv/perf/big.log", offset=1000, limit=10)] + [big(i) for i in range(4)], raw=True)[1:]
    out["MB received, sent for those"] = [round((rx() - before) / 1e6, 2), round((rx("tx") - sent) / 1e6, 2)]
    return out

def parts():
    sys.path.insert(0, "/opt/hm")
    import hm
    hm.link("vm1")
    hook = json.dumps({"tool_name": "Bash", "cwd": "/nod/vm1", "tool_input": {"command": "true"}}).encode()
    out = {"python start (empty program)": timed(["python3", "-c", "0"]), "hook-pre, Bash": timed(["/opt/hm/hm.py", "hook-pre"], inp=hook),
           "ssh true, shared connection": timed(["ssh", "vm1", "true"]), "ssh + node helper start": timed(["ssh", "vm1", "python3 -c 0"])}
    xs = []
    for i in range(20):
        n = f"{i:032x}"; open(f"/var/lib/hm/pass/{n}", "w").close()
        t = time.perf_counter(); subprocess.run(["/opt/hm/gate.sh", f"true\n# hm-pass={n}"], check=True); xs.append((time.perf_counter() - t) * 1000)
    out["gate, including the shell it starts"] = summary(xs)
    out["bash -c true"] = timed(["bash", "-c", "true"])
    arg = hm.b64({"node": "vm1", "cwd": "/nod/vm1/srv", "cmd": "true"})
    out["hm run"] = timed(["/opt/hm/hm.py", "run", arg, "/tmp/hm-perf-cwd"])
    arg = hm.b64({"node": "vm1", "cwd": "/nod/vm1/srv", "cmd": "cd ."})
    out["hm run, then ask for the directory"] = timed(["/opt/hm/hm.py", "run", arg, "/tmp/hm-perf-cwd"])
    return out

res = parts() if sys.argv[1] == "parts" else files() if sys.argv[1] == "files" else e2e(sys.argv[2])
print(json.dumps(res))

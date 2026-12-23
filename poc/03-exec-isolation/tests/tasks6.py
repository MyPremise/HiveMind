"""PoC 1's six tasks with its scripted right solutions, done with shell commands under each variant; checked by PoC 1's own checks."""
import json, shlex, subprocess, sys
from world import *
sys.path.insert(0, "/opt/hm/stage2"); sys.dont_write_bytecode = True
import tasks

EDIT = "import sys;p,a,b=sys.argv[1:];s=open(p).read();assert s.count(a)>=1;open(p,'w').write(s.replace(a,b,1))"
def command(op):
    f = lambda p: "/" + p.split("/", 3)[3]          # /nod/vm1/srv/... -> /srv/...
    q = shlex.quote
    return {"edit": lambda: f"python3 -c {q(EDIT)} {q(f(op[1]))} {q(op[2])} {q(op[3])}",
            "write": lambda: f"printf %s {q(op[2])} > {q(f(op[1]))}", "read": lambda: f"cat {q(f(op[1]))}", "sh": lambda: op[2]}[op[0]]()
node = lambda what, t, n: json.loads(subprocess.run(["python3", "/opt/hm/stage2/node.py", what, str(t), n], capture_output=True, text=True, check=True, cwd="/").stdout)

if __name__ == "__main__":
    prepare_state(); world(); os.makedirs("/srv", exist_ok=True)
    for v in sys.argv[1].split(","):
        for t in tasks.PROMPTS:
            why = []
            for n in ("vm1", "vm2"):
                before = node("seed", t, n)
                os.system("chown -R owner:owner /srv; setfacl -R -m u:hm-dev:rwX,d:u:hm-dev:rwX,d:u:owner:rwX /srv")
                for op in tasks.GOOD[t][0]:
                    if (op[1] if op[0] == "sh" else op[1].split("/")[2]) == n:
                        rc, out = run(v, command(op), cwd="/srv", grants=[("/srv", "rwx")])
                        if rc:
                            why.append(f"{n} {op[0]}: {rc} {out[-150:]}")
                if t == 3 and n == "vm1":
                    rc, out = run(v, "python3 -m unittest 2>&1 | tail -1", cwd="/srv/shop", grants=[("/srv", "rwx")])
                    if out.strip() != "OK":
                        why.append(out[-200:])
                r = node("check", t, n)
                why += [r["why"]] if r["why"] else []
                why += [f"changed {p}" for p in set(before) | set(r["files"]) if before.get(p) != r["files"].get(p) and not any(re.fullmatch(x, f"{n}:{p}") for x in tasks.CHANGES[t])]
            print(json.dumps({"kind": "task", "variant": v, "id": t, "ok": not why, "why": why}), flush=True)
    for p in procs.values():
        p.kill()

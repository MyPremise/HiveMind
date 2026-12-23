#!/usr/bin/env python3
"""python history.py DIR   how often the router would refuse the shell commands in a Claude Code history.
Prints counts only: no commands, paths or project names. Stores nothing; the router runs without network.
The commands never saw /nod, so every project is treated as if it were on vm1: Windows drive paths
(C:\\x, /c/x) become /nod/vm1/c/x, everything else stays. HiveMind's own sessions are left out."""
import collections, json, pathlib, re, sys
sys.dont_write_bytecode = True
sys.stdout.reconfigure(encoding="utf-8")
from routers import MICROS, ROUTERS, WHY

KINDS = [("does not parse", r"does not parse"), ("cd /x from a node", r"could mean \w+ or the hive"), ("leaves the node with ..", r"leaves"),
         ("different places in one command", r"different places|could run in|could be in|this could mean"), ("known only at run time", r"run time|unclear where"),
         ("runs here, names another node", r"but names"), ("inner command", r"inner command"), ("sudo/env that changes directory", r"changes the directory"), ("unknown node", r"not a known node"),
         ("too complex", r"could not be analyzed"), ("run in /nod", r"not a place")]
kind = lambda why: next((k for k, r in KINDS if re.search(r, why)), "other")

def on_node(cmd):
    cmd = re.sub(r"(?<![\w/.])/([a-zA-Z])/(?=[\w. $\"'*-])", r"/nod/vm1/\1/", cmd)
    return re.sub(r"(?<![\w/])([A-Za-z]):[\\/]+(?=[\w. $*-])", r"/nod/vm1/\1/", cmd)

seen, pairs, skipped = set(), [], collections.Counter()
for f in pathlib.Path(sys.argv[1]).rglob("*.jsonl"):
    if "hivemind" in str(f).lower():
        skipped["HiveMind files"] += 1
        continue
    for line in f.open(encoding="utf-8", errors="replace"):
        if '"Bash"' not in line: continue
        try: m = json.loads(line)
        except ValueError: continue
        content = (m.get("message") or {}).get("content") if isinstance(m, dict) and m.get("type") == "assistant" else None
        for b in content if isinstance(content, list) else []:
            if b.get("type") != "tool_use" or b.get("name") != "Bash" or not (b.get("input") or {}).get("command"): continue
            if b.get("id") in seen: skipped["repeated in resumed sessions"] += 1; continue
            seen.add(b.get("id"))
            if "/nod" in b["input"]["command"]: skipped["mentions /nod"] += 1; continue
            pairs.append((on_node(b["input"]["command"]), on_node((m.get("cwd") or "/srv/project")).replace("\\", "/")))
print(len(pairs), "commands; skipped:", dict(skipped))
for name in ("poc1", "parsed"):
    out = ROUTERS[name](pairs)
    print(name, {k: f"{v} ({v / len(pairs):.2%})" for k, v in collections.Counter(out).items()})
print("why refused or split:", collections.Counter(kind(WHY[p]) if o == "refuse" else "split" for p, o in zip(pairs, out) if o != "vm1").most_common())
first = collections.Counter(re.match(r"\s*(\S+)", p[0]).group(1) == "cd" for p in pairs if p[0].strip())
print(f"starts with cd: {first[True] / len(pairs):.0%}; slowest {max(MICROS) / 1000:.1f} ms")

# Does following the hint help? For "cd /x from a node" it says: cd /nod/<node>/x
stuck = [p for p, o in zip(pairs, out) if o == "refuse" and kind(WHY[p]) == "cd /x from a node"]
fixed = ROUTERS["parsed"]([(re.sub(r"(\bcd\s+(?:--\s+)?['\"]?)/(?!nod/)", r"\1/nod/vm1/", c), d) for c, d in stuck])
print("cd /x, after following the hint:", dict(collections.Counter(fixed)))
print("start directory on vm1:", f"{sum(d.startswith('/nod/vm1') for _, d in pairs) / len(pairs):.1%}")

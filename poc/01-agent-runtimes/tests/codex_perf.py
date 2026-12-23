#!/usr/bin/env python3
"""Step times with Codex, from the model asking for a tool until its result is back. Median of 14, in ms."""
import json, os, statistics, sys
sys.path.insert(0, os.path.dirname(__file__))
sys.argv = [sys.argv[0], "code"]
from codex_stage1 import agent, cat, ed, failed, fresh, mock, sh

def steps(name, xs):
    r = agent(name, xs, timeout=50)
    if any(failed(x) for x in r):
        raise SystemExit(f"{name}: {[x for x in r if failed(x)][0][:300]}")
    t = [x for x in mock.TIMES if x[0] == name]
    return round(statistics.median([(b[1] - a[2]) * 1000 for a, b in zip(t, t[1:])][2:]))

fresh("/srv/xp.txt", "x=0\nsecond\n")
print(json.dumps({"hive command": steps("P1", [sh("cd -- /tmp && true")] * 16), "node command": steps("P2", [sh("true", "/nod/vm1/srv")] * 16),
                  "edit a small file": steps("P3", [ed("/nod/vm1/srv/xp.txt", f"x={i}", f"x={i + 1}") for i in range(16)])}))

"""Added time per command: `true` started directly and through each variant, interleaved. perf.py VARIANTS [N]"""
import json, statistics, sys, time
from world import *
prepare_state(); project(); mkdir(D)
vs = sys.argv[1].split(","); n = int(sys.argv[2]) if len(sys.argv) > 2 else 200
if not os.path.exists(f"{H}/.bash_history"):
    put(f"{H}/.bash_history", "x\n")
t = {v: [] for v in vs}
for i in range(n + 5):
    for v in vs:
        a = time.perf_counter(); rc, out = run(v, "true"); b = time.perf_counter()
        assert rc == 0, (v, rc, out)
        if i >= 5:
            t[v].append((b - a) * 1000)
for v in vs:
    q = sorted(t[v]); base = statistics.median(t["N" + v[1]])
    print(json.dumps({"kind": "perf", "variant": v, "n": n, "median_ms": round(statistics.median(q), 1), "p95_ms": round(q[int(n * .95)], 1), "added_ms": round(statistics.median(q) - base, 1)}))

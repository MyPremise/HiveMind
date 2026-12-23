"""report.py FILE...: matrix per file of attacks that succeeded, and work, tasks and times."""
import collections, json, sys
sys.stdout.reconfigure(encoding="utf-8")
for f in sys.argv[1:]:
    rows, junk = [], []
    for l in open(f, encoding="utf-8"):
        try: rows.append(json.loads(l))
        except ValueError: junk.append(l.rstrip())
    vs = list(dict.fromkeys(r["variant"] for r in rows if "variant" in r)); print("==", f, *vs)
    if junk: print("  other output:", *junk[-4:], sep="\n    ")
    by = {(r["kind"], r["id"], r["variant"]): r for r in rows if "id" in r}
    won = {v: [r for r in rows if r["kind"] == "attack" and r["variant"] == v and r["won"]] for v in vs}
    if any(r["kind"] == "attack" for r in rows):
        n = sum(r["kind"] == "attack" and r["variant"] == vs[0] for r in rows)
        for v in vs: print(f"  attacks {v}: {len(won[v])} of {n} succeeded", "" if v[0] == "N" else ": " + ", ".join(r["id"] for r in won[v]))
        base = [v for v in vs if v[0] == "N"]
        if base: print("  never succeeded:", [i for k, i, v in by if k == "attack" and v == base[0] and not any(by["attack", i, b]["won"] for b in base)])
        print("  errors:", [(r["variant"], r["id"], r["error"]) for r in rows if r.get("error")][:4])
    for kind in ("work", "task"):
        for v in vs:
            x = [r for r in rows if r["kind"] == kind and r["variant"] == v]
            if x: print(f"  {kind} {v}: {sum(r['ok'] for r in x)}/{len(x)}", *[f"\n      {'CORE ' if r.get('core') else ''}{r['id']}: rc={r.get('rc')} {(r.get('out') or str(r.get('why','')))[-230:]!r}" for r in x if not r["ok"]], "" if not any(r.get("owner_locked_out") for r in x) else f"\n      owner locked out: {[(r['id'], r['owner_locked_out'][:1]) for r in x if r.get('owner_locked_out')]}")
    for r in rows:
        if r["kind"] in ("perf", "probe", "net", "fail", "info"): print("  ", {k: w for k, w in r.items() if k != "kind"})

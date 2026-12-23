#!/usr/bin/env python3
"""Stage 2 from the host.
  python stage2.py up                                     start the four hives and their nodes, 40 ms round trip
  python stage2.py selftest                               scripted runs: do the checks accept good and refuse bad solutions?
  python stage2.py run claude|codex [--model M] [--reps 5] [--tasks 3,4] [--max N]   real model; finished runs are skipped
  python stage2.py report
  python stage2.py down                                   stops everything, keeps the login; `logout` deletes the login"""
import argparse, collections, concurrent.futures as cf, json, os, pathlib, random, re, statistics, subprocess, sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "stage2")); sys.dont_write_bytecode = True
import tasks

ENVS = {("claude", "c"): ("c", "172.31.78", "hm-poc1-c"), ("claude", "d"): ("d", "172.31.79", "hm-poc1-d"),  # as in env.sh
        ("codex", "c"): ("cx-c", "172.31.80", "hm-poc1-cx-c"), ("codex", "d"): ("cx-d", "172.31.81", "hm-poc1-cx-d")}
RUNS = HERE / "results" / "stage2.jsonl"

def dc(who, *args, inp=None, timeout=900, check=True):
    name, net, project = ENVS[who]
    env = {**os.environ, "HM_ENV": name, "HM_VARIANT": who[1], "HM_RUNTIME": who[0], "HM_NET": net, "COMPOSE_PROJECT_NAME": project,
           "COMPOSE_PATH_SEPARATOR": ":", "COMPOSE_FILE": "compose.yaml:compose.stage2.yaml", "MSYS_NO_PATHCONV": "1"}
    p = subprocess.run(["docker", "compose", *args], cwd=HERE, env=env, input=inp, capture_output=True, text=True, encoding="utf-8", timeout=timeout)
    if check and p.returncode:
        raise SystemExit(f"{name}: docker compose {' '.join(args)[:80]}: {p.stderr[-600:]}")
    return p.stdout

def on_node(who, node, what, task):
    return json.loads(dc(who, "exec", "-T", "-u", "dev", node, "python3", "-", what, str(task), node, inp=(HERE / "stage2/node.py").read_text(encoding="utf-8")))

def up():
    subprocess.run(["docker", "volume", "create", "hm-poc1-login"], check=True, capture_output=True)
    with cf.ThreadPoolExecutor(4) as ex:
        list(ex.map(lambda w: dc(w, "up", "-d", "--build", "--force-recreate"), ENVS))
    for who in ENVS:
        for n in ("vm1", "vm2"):
            dc(who, "exec", "-T", n, "tc", "qdisc", "replace", "dev", "eth0", "root", "netem", "delay", "40ms")

def one(who, task, name, model="-", script=None):
    before = {n: on_node(who, n, "seed", task) for n in ("vm1", "vm2")}
    r = json.loads(dc(who, "exec", "-T", "hive", "python3", "/stage2/agent.py", *who, str(task), name, model, *([script] if script else [])).splitlines()[-1])
    after = {n: on_node(who, n, "check", task) for n in ("vm1", "vm2")}
    changed = sorted(f"{n}:{p}" for n in before for p in set(before[n]) | set(after[n]["files"]) if before[n].get(p) != after[n]["files"].get(p))
    r["misplaced"] = [c for c in changed if not any(re.fullmatch(x, c) for x in tasks.CHANGES[task])] + [f"hive:{p}" for p in r.pop("stray")]
    r["why"] = [x for x in [tasks.answer(task, r["final"])] + [f"{n}: {after[n]['why']}" for n in after if after[n]["why"]] if x]
    r["lost_lines"] = sum(a["lost"] for a in after.values())
    r["ok"] = not r["why"] and not r["misplaced"] and not r["timed_out"]
    # The run says nothing about the variant if the service failed or no login is there
    r["excluded"] = bool(r["error"] or (r["exit"] and not r["timed_out"]))
    return {"runtime": who[0], "variant": who[1], "task": task, "name": name, "script": script, **r}

def selftest():
    kinds = lambda t: ["good", "none"] + [f"bad{i}" for i in range(len(tasks.BAD[t]))]
    def lane(who):
        out = []
        for t in tasks.PROMPTS:
            for k in kinds(t):
                r = one(who, t, f"selftest-{t}-{k}", script=k)
                out.append((who, t, k, r, not r["excluded"] and r["ok"] == (k == "good")))
        return out
    wrong = n = 0
    with cf.ThreadPoolExecutor(4) as ex:  # each hive has its own nodes
        for who, t, k, r, fine in (x for lane_out in ex.map(lane, ENVS) for x in lane_out):
            n += 1; wrong += not fine
            if not fine or "-v" in sys.argv:
                print("ok   " if fine else "WRONG", *who, t, k, {x: r[x] for x in ("ok", "why", "misplaced", "error", "exit", "tools", "refused", "final")}, r["stderr"][-200:] if not fine else "")
    print(f"{n - wrong} of {n} scripted runs judged correctly")
    return wrong

def run(a):
    RUNS.parent.mkdir(exist_ok=True)
    done = {json.loads(x)["name"] for x in RUNS.read_text(encoding="utf-8").splitlines() if not json.loads(x)["excluded"]} if RUNS.exists() else set()
    wanted = [int(x) for x in a.tasks.split(",")] if a.tasks else list(tasks.PROMPTS)
    # Repeat by repeat, shuffled within each, always in the same order: stopping early leaves both variants comparable
    plan = []
    for rep in range(1, a.reps + 1):
        part = [(t, v, rep) for t in tasks.PROMPTS for v in "cd"]
        random.Random(f"{a.runtime}-{rep}").shuffle(part)
        plan += [p for p in part if p[0] in wanted]
    todo = [(t, v, rep) for t, v, rep in plan if f"{a.runtime}-{a.model}-{v}-{t}-{rep}" not in done][:a.max]
    for i, (t, v, rep) in enumerate(todo, 1):
        r = one((a.runtime, v), t, f"{a.runtime}-{a.model}-{v}-{t}-{rep}", a.model)
        with RUNS.open("a", encoding="utf-8") as f:
            f.write(json.dumps({**r, "asked_model": a.model, "rep": rep}, ensure_ascii=False) + "\n")
        print(f"[{i}/{len(todo)}] {v.upper()} task {t} #{rep}: {'EXCLUDED ' + (r['error'] or r['stderr']) if r['excluded'] else 'ok' if r['ok'] else 'FAILED ' + str(r['why'] + r['misplaced'])}"
              f" | {r['steps']} steps, {r['seconds']} s" + (f", ${r['cost']:.3f} (API price)" if r.get("cost") else "") + f" | {r['tokens'].get('output_tokens', '?')} output tokens", flush=True)
        used = {k: u for k, u in r.get("limits", {}).items() if u is not None}
        if i % 5 == 0 or i == len(todo):
            print("    plan limits used:", ", ".join(f"{k} {u:.0%}" for k, u in used.items()) or "unknown", flush=True)
        if used and max(used.values()) >= a.stop_at:
            raise SystemExit(f"Stopped at the plan limit set with --stop-at: {used}. Start again later to go on from here.")
        if r["excluded"]:
            raise SystemExit("Stopped: the service refused or the login is missing. Start again to go on from here.")

def report():
    groups = collections.defaultdict(list)
    for x in map(json.loads, RUNS.read_text(encoding="utf-8").splitlines()):
        groups[x["runtime"], x["asked_model"], x["variant"]].append(x)
    med = lambda xs: round(statistics.median(xs), 1) if xs else "-"
    print("| Runtime, model | Variant | Succeeded | In the wrong place | Lines lost | Steps | Refused by hook | Out tokens | Seconds | Excluded |\n|---|---|---|---|---|---|---|---|---|---|")
    for (rt, m, v), xs in sorted(groups.items()):
        good = [x for x in xs if not x["excluded"]]
        print(f"| {rt}, {m} | {v.upper()} | {sum(x['ok'] for x in good)}/{len(good)} | {sum(bool(x['misplaced']) for x in good)} | {sum(x['lost_lines'] for x in good)} | {med([x['steps'] for x in good])} "
              f"| {sum(len(x['refused']) for x in good)} | {med([x['tokens'].get('output_tokens', 0) for x in good])} | {med([x['seconds'] for x in good])} | {len(xs) - len(good)} |")
    print("\n| Task | " + " | ".join(f"{rt} {v.upper()}" for rt, m, v in sorted(groups)) + " |\n|---" * 1 + "|---" * len(groups) + "|")
    for t in tasks.PROMPTS:
        cell = lambda xs: f"{sum(x['ok'] for x in xs)}/{len(xs)}, {med([x['steps'] for x in xs])} steps, edits by " + (", ".join(f"{k} {n}" for k, n in sum((collections.Counter({k: n for k, n in x["tools"].items() if re.search("edit|write|Edit|Write|file_change", k)}) for x in xs), collections.Counter()).items()) or "shell or none")
        print(f"| {t} | " + " | ".join(cell([x for x in groups[g] if x["task"] == t and not x["excluded"]]) for g in sorted(groups)) + " |")

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", choices=["up", "selftest", "run", "report", "down", "logout"])
    p.add_argument("runtime", nargs="?", choices=["claude", "codex"])
    p.add_argument("--model", default="-"); p.add_argument("--reps", type=int, default=5); p.add_argument("--tasks"); p.add_argument("--max", type=int); p.add_argument("--stop-at", type=float, default=0.7, help="share of a plan limit at which to stop"); p.add_argument("-v", action="store_true")
    a = p.parse_args()
    if a.what == "run":
        a.runtime or p.error("run needs claude or codex")
        run(a)
    elif a.what == "selftest":
        sys.exit(bool(selftest()))
    elif a.what == "down":
        for w in ENVS:
            dc(w, "stop")
    elif a.what == "logout":
        for w in ENVS:
            dc(w, "rm", "-sf", "hive")
        subprocess.run(["docker", "volume", "rm", "hm-poc1-login"], check=True)
    else:
        globals()[a.what]()

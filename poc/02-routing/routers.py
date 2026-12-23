"""The rules under test: (command, cwd) -> "vm1", "vm2", "hive", "split" or "refuse"."""
import importlib.util, json, pathlib, re, subprocess

def first_nod(cmd, cwd):
    """The rule in the overview, read literally: the leading cd, else the cwd, else the first /nod/<node>."""
    m = re.match(r"\s*cd\s+(?:--\s+)?['\"]?(/[^\s'\";|&]*)", cmd)
    where = m.group(1) if m else cwd
    for text in (where, cmd):
        n = re.search(r"/nod/(\w+)", text)
        if n:
            return n.group(1) if n.group(1) in ("vm1", "vm2") else "refuse"
    return "hive"

spec = importlib.util.spec_from_file_location("hm", pathlib.Path(__file__).parents[1] / "01-agent-runtimes/hive/hm.py")
hm = importlib.util.module_from_spec(spec); spec.loader.exec_module(hm)

def poc1(cmd, cwd):
    """What PoC 1 used: every /nod/<node> in the text must agree with the cwd, else refuse."""
    try:
        return hm.route(cmd, cwd)[0] or "hive"
    except hm.Refuse:
        return "refuse"

WHY, MICROS = {}, []

def parsed(pairs):
    """The Go router, all commands in one process."""
    here = str(pathlib.Path(__file__).parent).replace("\\", "/")
    p = subprocess.run(["docker", "run", "--rm", "-i", "--network", "none", "-v", f"{here}/bin:/b:ro", "golang:1-alpine", "/b/route"],
                       input="".join(json.dumps({"cmd": c, "cwd": d}) + "\n" for c, d in pairs), capture_output=True, text=True, encoding="utf-8")
    if p.returncode: raise SystemExit(p.stderr[-2000:])
    out = [json.loads(x) for x in p.stdout.splitlines()]
    WHY.update({pair: o["why"] for pair, o in zip(pairs, out)}); MICROS.extend(o["us"] for o in out)
    return [o["place"] for o in out]

each = lambda f: lambda pairs: [f(c, d) for c, d in pairs]
ROUTERS = {"first-nod": each(first_nod), "poc1": each(poc1), "parsed": parsed}  # lists of (command, cwd) in, places out

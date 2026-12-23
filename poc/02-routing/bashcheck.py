#!/usr/bin/env python3
"""Runs inside a container: python3 bashcheck.py COUNT SEED [-v]
Generates commands, runs them in real bash with stand-ins that only report where they ran,
and compares with the router. Assumes `cd` to a named node directory works, unless `||` handles it."""
import collections, concurrent.futures as cf, json, os, posixpath, random, re, subprocess, sys

N, SEED = int(sys.argv[1]), int(sys.argv[2])
ROOT = "/tmp/bc"
R = random.Random(SEED)
PROGRAMS, FILES, FILTERS = ["make", "deploy"], ["cat", "rm", "ls", "cp", "touch"], ["head", "sort"]
HIVE_DIR = "/home/dev/work"

def dirs():
    return R.choice(["/nod/vm1/srv/api", "/nod/vm1/srv/web", "/nod/vm2/srv/api", "/nod/vm1", "/nod/vm1/tmp", "/tmp", "/home/dev/work", "..", "../..", "api", "../web", "sub", "$D", '"$D"', '"$D/sub"', "$E", "~", "-", ""])
def path():
    return R.choice(["/nod/vm1/etc/a", "/nod/vm1/srv/b", "/nod/vm2/etc/a", "/etc/a", "x", "./x", "../x", "sub/x", '"$D/x"', "$D/*", "/nod/{vm1,vm2}/etc/a", "/nod/vm1/etc/{a,b}", '"$F"', "$(pwd)/x"])
def simple():
    k = R.random()
    if k < .28: return "cd " + dirs()
    if k < .34: return R.choice(["pushd " + R.choice(["/nod/vm1/srv/api", "/nod/vm2/srv/api", "sub"]) + " > /dev/null", "popd > /dev/null"])
    if k < .46: return R.choice(PROGRAMS)
    if k < .72: return " ".join([R.choice(FILES)] + [path() for _ in range(R.choice([0, 1, 1, 1, 2]))])
    if k < .80: return R.choice(["D=", "E=", "export D="]) + R.choice(["/nod/vm1/srv/api", "/nod/vm2/srv", "sub", "/tmp", "$(pwd)", "$D/sub", '"${D%/*}"', "${E:-/nod/vm1/srv}"])
    if k < .86: return R.choice(["echo hi", "true", "false", "echo /nod/vm2/x", "# /nod/vm2", "echo hi > " + path()])
    if k < .90: return R.choice(["bash -c '%s'", "eval '%s'"]) % R.choice(["cd /nod/vm1/srv/api && make", "make", "cat /nod/vm2/etc/a", "cd sub; make", 'cat "$D"'])
    if k < .93: return f"find {R.choice(['.', '/nod/vm1/srv', 'sub'])} -name '*.x' | xargs {R.choice(['rm', 'make', 'cat'])}"
    return f"{R.choice(['cat', 'ls'])} {path()} | {R.choice(FILTERS + PROGRAMS)}"
def stmt(d=0):
    k = R.random()
    if d > 2 or k < .55: return simple()
    if k < .68: return f"{stmt(d+1)}\n" .rstrip("\n") + R.choice([" && ", "; ", " || "]) + stmt(d+1)
    if k < .76: return f"( {stmt(d+1)}\n)"
    if k < .80: return f"{{ {stmt(d+1)}\n}}"
    if k < .85: return f"if {stmt(d+1)}\nthen {stmt(d+1)}\n" + (f"else {stmt(d+1)}\n" if R.random() < .5 else "") + "fi"
    if k < .91: return f"for F in {R.choice(['a b', '/nod/vm1/etc/a /nod/vm1/etc/b', '/nod/vm1/etc/a /nod/vm2/etc/a', '1 2 3'])}\ndo {stmt(d+1)}\ndone"
    if k < .94: return f"case $D in *vm1*) {stmt(d+1)}\n;; *) {stmt(d+1)}\n;; esac"
    if k < .97: return f"f() {{ {stmt(d+1)}\n}}\nf {path()}"
    return f"x=$( {stmt(d+1)}\n)"
def command():
    head = R.choice(["", "", "cd /nod/vm1/srv/api && ", "cd -- /nod/vm2/srv/api\n", "cd /nod/vm1/missing || ", "D=/nod/vm1/srv; "])
    return head + "\n".join(stmt() for _ in range(R.choice([1, 1, 2, 2, 3])))

STUB = r'''#!/bin/dash
n=$(/bin/cat "$T.n" 2>/dev/null || echo 0); echo $((n+1)) > "$T.n"
us=$(printf '\037'); l="${0##*/}$us$PWD"; for a; do l="$l$us$a"; done; printf '%s\036' "$l" >> "$T"
[ ! -t 0 ] && /bin/cat > /dev/null
case "${0##*/}" in find) echo "$1/found.x" ;; esac
exit $(( (S >> n) & 1 ))
'''
# While on a node, /x is that node's /x
PRELUDE = r'''
set -f
__to() { local a="$1"; case "$PWD/" in /nod/vm?/*) case "$a/" in /nod/*) ;; /*) a="${PWD%"${PWD#/nod/vm?}"}$a" ;; esac ;; esac; REPLY="$a"; }
__go() { case "$REPLY" in *missing*) ;; *) /bin/mkdir -p "$REPLY" ;; esac; local was="$PWD"; builtin cd "$REPLY" || return; case "$REPLY" in /*) ;; *) case "$was/" in /nod/vm?/*) case "$PWD/" in "${was%"${was#/nod/vm?}"}"/*) ;; *) builtin cd "${was%"${was#/nod/vm?}"}"; OLDPWD="$was" ;; esac ;; esac ;; esac; }
cd() { [ "$1" = -- ] && shift; if [ $# = 0 ]; then __to "$HOME"; __go; elif [ "$1" = - ]; then builtin cd - > /dev/null; elif [ -z "$1" ]; then OLDPWD="$PWD"; else __to "$1"; __go; fi; } 2> /dev/null
pushd() { __to "$1"; /bin/mkdir -p "$REPLY"; builtin pushd "$REPLY"; } 2> /dev/null
'''

def place(p):
    m = re.match(r"/nod(?:/([^/]*))?(?:/|$)", p)
    return "hive" if not m else m.group(1) if m.group(1) in ("vm1", "vm2") else "every"

def truth(job):
    i, cwd, cmd, bits = job
    t = f"{ROOT}/t{i}"
    env = {"PATH": f"{ROOT}/bin:/usr/bin:/bin", "HOME": "/home/dev", "T": t, "S": str(bits), "BASH_ENV": f"{ROOT}/prelude"}
    try:
        subprocess.run(["/bin/bash", "-c", cmd], cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
    except subprocess.TimeoutExpired:
        print('TIMEOUT', repr(cmd)[:300], flush=True)
        return None
    seen = set()
    for rec in (open(t, errors="replace").read().split("\x1e")[:-1] if os.path.exists(t) else []):
        name, pwd, *args = rec.split("\x1f")
        here = place(pwd)
        paths = []
        if name == "find": args = args[:1]
        for a in args if name not in PROGRAMS else []:
            if a.startswith("/dev/") or not a: continue
            absolute = a if a.startswith("/") else posixpath.join(pwd, a)
            if a.startswith("/") and not a.startswith("/nod") and here.startswith("vm"): absolute = pwd
            at = place(posixpath.normpath(absolute))
            if here.startswith("vm") and not a.startswith("/"): at = here  # nothing is above a node's root
            paths.append(at)
        seen |= set(paths)
        if name in PROGRAMS or here.startswith("vm") or (not paths and name not in FILTERS): seen.add(here)
    # Files made by redirects
    for f in (t, t + ".n"):
        if os.path.exists(f): os.unlink(f)
    return seen

os.makedirs(f"{ROOT}/bin", exist_ok=True)
open(f"{ROOT}/prelude", "w").write(PRELUDE)
for n in PROGRAMS + FILES + FILTERS + ["find"]:
    open(f"{ROOT}/bin/{n}", "w").write(STUB); os.chmod(f"{ROOT}/bin/{n}", 0o755)
for base in ("/nod/vm1", "/nod/vm2", ""):
    for d in ("srv/api/sub", "srv/web/sub", "tmp/sub", "etc", "home/dev/work/sub"):
        os.makedirs(f"{base}/{d}", exist_ok=True)
jobs = [(i, R.choice([HIVE_DIR] * 3 + ["/nod/vm1/srv/api"] * 2 + ["/nod"]), command(), R.getrandbits(40) & R.getrandbits(40)) for i in range(N)]
with cf.ThreadPoolExecutor(os.cpu_count()) as ex:
    seen = list(ex.map(truth, jobs))
p = subprocess.run(["/b/route"], input="".join(json.dumps({"cmd": c, "cwd": d}) + "\n" for _, d, c, _ in jobs), capture_output=True, text=True)
if p.returncode: sys.exit(p.stderr[-3000:])
count, wrong, needless, reasons = collections.Counter(), [], [], collections.Counter()
for (i, cwd, cmd, bits), real, line in zip(jobs, seen, p.stdout.splitlines()):
    got = json.loads(line)
    if not real: count["nothing ran"] += 1; continue
    one = len(real) == 1 and real != {"every"}
    if got["place"] in ("refuse", "split"):
        count["not run, several places" if not one else "not run, though this time only one place was touched"] += 1
        if one: needless.append((cwd, cmd, real, got["why"])); reasons[re.sub(r"vm\d|/\S+", "_", got["why"])[:70]] += 1
    elif real == {got["place"]}: count["right"] += 1
    else: count["WRONG"] += 1; wrong.append((cwd, cmd, real, got["place"]))
print(f"{N} commands, seed {SEED}:", dict(count))
for w in sorted(wrong, key=lambda w: len(w[1]))[:12 if "-v" in sys.argv else 3]: print("WRONG", w)
if "-v" in sys.argv:
    print(reasons.most_common(12))
    for w in sorted(needless, key=lambda w: len(w[1]))[:25]: print("needless", w)

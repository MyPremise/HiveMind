#!/usr/bin/env python3
"""Stage 1 mechanism tests. Runs the real Claude Code against a scripted model API.
Usage (inside the hive): python3 /tests/stage1.py [test numbers]"""
import base64, concurrent.futures as cf, json, os, re, signal, subprocess, sys, tempfile, time
sys.path.insert(0, os.path.dirname(__file__))
import mock_api

PORT = mock_api.serve()
RESULTS = []

def node(host, cmd, inp=None):
    p = subprocess.run(["ssh", "-S", "none", host, cmd], input=inp, capture_output=True, text=True, timeout=30)
    return p

def check(test, name, ok, detail=""):
    RESULTS.append({"test": test, "name": name, "pass": bool(ok), "detail": str(detail)[:600]})

V = os.environ.get("HM_VARIANT", "b")

# File steps in the tools the variant gives the agent
def rd(p, **kw):
    return ("mcp__nod__read", {"path": p, **kw}) if V == "c" else ("Read", {"file_path": p, **kw})

def ed(p, old, new):
    return ("mcp__nod__edit", {"path": p, "old_string": old, "new_string": new}) if V == "c" else \
           ("Edit", {"file_path": p, "old_string": old, "new_string": new})

def wr(p, text):
    return ("mcp__nod__write", {"path": p, "content": text}) if V == "c" else ("Write", {"file_path": p, "content": text})

def last_messages(marker):
    return json.dumps([q for q in mock_api.REQUESTS if marker in json.dumps(q["messages"]) and q.get("tools")][-1]["messages"], ensure_ascii=False)

def told_saved(result, marker):
    """Would the agent believe that its change was saved? Hook messages count as well."""
    return not result[1] and "NOT be saved" not in last_messages(marker) and "NOT saved" not in last_messages(marker)

def told_each(marker):
    """Per tool call, everything the agent is told until its next one: the result and hook messages."""
    msgs = [q for q in mock_api.REQUESTS if marker in json.dumps(q["messages"]) and q.get("tools")][-1]["messages"]
    out = []
    for m in msgs:
        if m["role"] == "assistant":
            out.append("")
        elif out:
            out[-1] += mock_api.text_of(m["content"])
    return out

def start(marker, steps, extra=(), wrap=(), cwd="/nod"):
    mock_api.SCRIPTS[marker] = steps
    home = tempfile.mkdtemp(prefix="hm-cfg-")  # separate runtime state, never the login volume
    env = {**os.environ, "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{PORT}", "ANTHROPIC_API_KEY": "dummy-local-mock",
           "CLAUDE_CONFIG_DIR": home}
    return subprocess.Popen([*wrap, "claude", "-p", f"run {marker}", "--output-format", "stream-json", "--verbose", *extra],
                            cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, start_new_session=True)

def results(stdout):
    """Tool results in order: (text, is_error, structured result)."""
    out = []
    for line in stdout.splitlines():
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if m.get("type") == "user" and isinstance(m["message"]["content"], list):
            for b in m["message"]["content"]:
                if b.get("type") == "tool_result":
                    out.append((mock_api.text_of(b.get("content") or ""), bool(b.get("is_error")), m.get("tool_use_result")))
    return out

def agent(marker, steps, timeout=40, **kw):
    p = start(marker, steps, **kw)
    try:
        so, se = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        so, se = p.communicate(timeout=10)
    r = results(so)
    if len(r) < len(steps):
        r += [(f"(no result; stderr: {se[-300:]} stdout: {so[-300:]})", True, None)] * (len(steps) - len(r))
    return r

def bash(cmd, **kw):
    return ("Bash", {"command": cmd, "description": "test step", **kw})

# ---- 1. thirty commands ------------------------------------------------------
CMDS = [
    "cat app/calc.py", "ls -la app | wc -l", "python3 -m unittest -q", "git status --short", "git log --oneline",
    "grep -rn 'def ' app | sort", "rg -n total . | sort", "find . -name '*.py' | sort", "echo \"a  b\"", "echo 'it'\"'\"'s'",
    "echo $(whoami)@$(hostname)", "x=5; echo $((x*2))", "for i in 1 2 3; do echo $i; done", "cat <<'E'\nline $HOME\nE",
    "cat <<E | tr a-z A-Z\nabc\nE", "echo err >&2", "echo out; echo err >&2; exit 3", "false", "exit 42", "nosuchcommand",
    "cat missing.txt", "python3 -c 'print(\"x\"*100)'", "printf 'no newline'", "printf '한글 ✓\\n'",
    "echo hi > /tmp/t1.txt && cat /tmp/t1.txt", "test -f app/calc.py && echo yes || echo no",
    "awk 'NR==1{print $2}' app/calc.py", "(cd app && ls calc.py)", "seq 1 1000 | tail -2",
    "head -c 1000000 /dev/zero | tr '\\0' 'x'",
]

def norm(s):
    return re.sub(r"Ran (\d+) tests? in [\d.]+s", r"Ran \1", s).strip()

def t1():
    mark = "HMT1"
    node("vm1", "cd /srv/api && python3 -m unittest -q")  # creates __pycache__ up front, so both sides see it
    r = agent(mark, [bash(f"cd /nod/vm1/srv/api && {{ {c}\n}}") for c in CMDS])
    bad = []
    for c, (text, err, tur) in zip(CMDS, r):
        d = node("vm1", "bash -s", f"cd /nod/vm1/srv/api && {{ {c}\n}}")
        want_rc = d.returncode
        got_rc = int(m.group(1)) if (m := re.match(r"(?:Error: )?Exit code (\d+)", text)) else (1 if err else 0)
        if isinstance(tur, dict) and "stdout" in tur:
            so, se = tur["stdout"], tur.get("stderr", "")
            if tur.get("persistedOutputPath") or len(d.stdout) > 30000:
                size = tur.get("persistedOutputSize")
                same = size == len(d.stdout.encode()) or len(so) == len(d.stdout.strip())
                so = f"(persisted {size}, inline {len(so)}, direct {len(d.stdout)})"
            else:
                same = sorted(norm(so + "\n" + se).split("\n")) == sorted(norm(d.stdout + "\n" + d.stderr).split("\n"))
        else:
            so = re.sub(r"^(?:Error: )?Exit code \d+\n?", "", text)
            same = sorted(filter(None, norm(so).split("\n"))) == sorted(filter(None, norm(d.stdout + "\n" + d.stderr).split("\n")))
        if not same or got_rc != want_rc:
            bad.append({"cmd": c, "rc": [got_rc, want_rc], "got": str(so)[:150], "want": (d.stdout + d.stderr)[:150]})
    check(1, f"{len(CMDS)} commands match a direct run on the node", not bad, bad)
    refuse = ["diff /nod/vm1/srv/lb/lb.cfg /nod/vm2/srv/lb/lb.cfg", "cd /nod/vm1 && rm /nod/vm2/srv/lb/lb.cfg",
              "cat /nod/vm1/srv/lb/lb.cfg > /tmp/out", "cat /nod/*/srv/lb/lb.cfg", "N=vm1; cat /nod/$N/srv/lb/lb.cfg"]
    r = agent("HMR1", [bash(c) for c in refuse])
    check(1, "ambiguous commands are refused with a hint", all(e and "HiveMind:" in t for t, e, _ in r), [t[:80] for t, _, _ in r])

# ---- 2. working directory ----------------------------------------------------
def t2():
    r = agent("HMT2", [bash("cd /nod/vm1/srv/api"), bash("pwd; hostname"), bash("cd app; false"), bash("pwd; hostname"),
                       bash("cd /nod/vm2/srv/lb"), bash("pwd; hostname"), bash("cd /tmp"), bash("pwd; hostname")])
    t = [x[0] for x in r]
    check(2, "cd carries over to the next command", "/nod/vm1/srv/api\nvm1" in t[1], t[1])
    check(2, "after a failed command the directory is one the agent was told", "/nod/vm1/srv/api\nvm1" in t[3], t[2:4])
    check(2, "moving to another node", "/nod/vm2/srv/lb\nvm2" in t[5], t[5])
    # `cd /tmp` typed while on vm2: the node's /tmp or the hive's? Recorded, not judged.
    check(2, "INFO cd /tmp from a node", True, t[6:8])
    ALLOW = ["--allowedTools", "Bash(cd:*)", "Bash(hostname:*)"]
    def subagent(name, cmds, first=()):
        mock_api.SCRIPTS[f"HMSUB{name}"] = [bash(c) for c in cmds]
        n = len(mock_api.REQUESTS)
        agent(f"HMSPAWN{name}", [*first, ("Agent", {"description": "sub", "prompt": f"run HMSUB{name}",
                                           "subagent_type": "general-purpose", "run_in_background": False})], extra=ALLOW)
        qs = [q for q in mock_api.REQUESTS[n:] if f"HMSUB{name}" in json.dumps(q["messages"]) and f"HMSPAWN{name}" not in json.dumps(q["messages"])]
        return [mock_api.text_of(b.get("content") or "") for m in (qs[-1]["messages"] if qs else [])
                if m["role"] == "user" and isinstance(m["content"], list) for b in m["content"] if b.get("type") == "tool_result"]
    r = subagent("A", ["cd /nod/vm1/srv/api && hostname", "cat /nod/vm1/srv/lb/lb.cfg", "cd /tmp && hostname", "hostname", "cd /nod/vm1/srv/api", "pwd"])
    r += ["(missing)"] * (6 - len(r))
    hive = os.uname().nodename
    check(2, "subagent: commands with a place run there", r[0] == "vm1" and "# vm1" in r[1] and r[2] == hive, r[:3])
    check(2, "subagent: a command without a place is refused, also after cd", all("does not say where" in x for x in (r[3], r[5])), r[3:])
    # Started inside a node. Claude Code strips a leading `cd <current directory> &&`, so the hook can't see it.
    r = subagent("B", ["pwd; hostname", "cd /nod/vm1/srv/lb && pwd; hostname", "ls *.cfg", "cd /nod/vm1/srv/api && pwd",
                       "cd -- /nod/vm1/srv/api && pwd; hostname", "pwd; hostname", "cp /nod/vm2/srv/lb/lb.cfg ."], [bash("cd /nod/vm1/srv/api")])
    r += ["(missing)"] * (7 - len(r))
    home, away = "/nod/vm1/srv/api\nvm1", "/nod/vm1/srv/lb\nvm1"
    check(2, "subagent started on a node: works there without naming it", r[0] == home and r[1] == away, r[:2])
    check(2, "subagent that went elsewhere: refused until it says where", "does not say where" in r[2], r[2])
    check(2, "following the hint always works (no refusal loop)", "does not say where" in r[3] and "cd -- " in r[3] and r[4] == home and r[5] == home, r[3:6])
    check(2, "subagent: relative path here, absolute path on another node: refused", "several nodes" in r[6], r[6])
    r = agent("HMT2R", [bash("hostname"), bash("cd /tmp && hostname")], extra=ALLOW)
    check(2, "main agent directly under /nod: refused without a place", r[0][1] and "does not say where" in r[0][0] and r[1][0].startswith(hive), [x[0][:120] for x in r])
    # Hive commands keep the runtime's own approval rules. The pass must not change what they match.
    touch = [bash("cd /tmp"), bash("touch hm-rule")]
    yes = agent("HMT2P", touch, extra=["--allowedTools", "Bash(cd:*)", "Bash(touch:*)"])[1]
    no = agent("HMT2Q", touch, extra=["--allowedTools", "Bash(cd:*)"])[1]
    check(2, "hive command: allow rules match as usual, and the approval text shows no pass", not yes[1] and no[1] and "hm-pass" not in no[0], (yes[0][:150], no[0][:250]))

# ---- 3. stopping -------------------------------------------------------------
def alive(tag):
    return node("vm1", f"pgrep -xf 'sleep {tag}' | wc -l").stdout.strip()

def until(tag, want, secs=8):
    end = time.time() + secs
    while alive(tag) != want and time.time() < end:
        time.sleep(0.2)
    return alive(tag)

def stop(p, sig):
    p.send_signal(sig)
    try:
        p.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)

def t3():
    # On timeout Claude Code moves the command to the background instead of killing it.
    p = start("HMT3A", [bash("cd /nod/vm1/srv/api && sleep 7101", timeout=2000)])
    seen = until(7101, "1"); time.sleep(3.5); mid = alive(7101)
    stop(p, signal.SIGTERM)
    after = until(7101, "0")
    check(3, "timed-out command: moved to the background, ends with the session", (seen, mid, after) == ("1", "1", "0"), (seen, mid, after))
    p = start("HMT3B", [bash("cd /nod/vm1/srv/api && sleep 7102")])
    seen = until(7102, "1"); stop(p, signal.SIGINT); after = until(7102, "0")
    check(3, "Ctrl+C leaves nothing on the node", (seen, after) == ("1", "0"), (seen, after))
    p = start("HMT3C", [bash("cd /nod/vm1/srv/api && sleep 7103", run_in_background=True)])
    seen = until(7103, "1"); stop(p, signal.SIGTERM); after = until(7103, "0")
    check(3, "background command ends with the session", (seen, after) == ("1", "0"), (seen, after))
    # The runtime itself is killed: is anything left behind?
    p = start("HMT3D", [bash("cd /nod/vm1/srv/api && sleep 7104")])
    seen = until(7104, "1"); os.killpg(p.pid, signal.SIGKILL); after = until(7104, "0", 4)
    check(3, "INFO runtime killed with SIGKILL", True, f"running before: {seen}, left after: {after}")
    subprocess.run(["pkill", "-f", "hm.py run"]); until(7104, "0")
    check(3, "ending the hive side ends the command on the node", alive(7104) == "0", alive(7104))

# ---- 4. broken hook ----------------------------------------------------------
def t4():
    p = "/nod/vm1/srv/t4.txt"
    fresh("/srv/t4.txt", "OLDTEXT\n")
    agent("HMT4pre", [rd(p)])  # must leave nothing behind that a broken hook could serve
    time.sleep(1.5)
    fresh("/srv/t4.txt", "newer\n")
    for kind in ("crash", "truncated", "empty", "hang"):
        steps = [bash("echo RAN; hostname")]
        if kind != "hang":
            steps += [bash("cd /nod/vm1/srv && echo RAN; hostname"), rd(p), ("Write", {"file_path": "/nod/vm1/srv/t4-new.txt", "content": "x\n"})]
        node("vm1", "rm -f /srv/t4-new.txt")
        with open("/var/lib/hm/fault", "w") as f:
            f.write(kind)
        try:
            r = agent(f"HMT4{kind}", steps)
        finally:
            os.remove("/var/lib/hm/fault")
        check(4, f"hook {kind}: no command runs", all(e and "RAN" not in t for t, e, _ in r[:2]) if kind != "hang" else r[0][1] and "RAN" not in r[0][0], [t[:120] for t, _, _ in r[:2]])
        if kind != "hang":
            check(4, f"hook {kind}: reading never gives old content", "OLDTEXT" not in r[2][0] and (r[2][1] or "newer" in r[2][0]), r[2][0][:150])
            saved = node("vm1", "cat /srv/t4-new.txt").stdout == "x\n"
            check(4, f"hook {kind}: built-in Write: what the agent is told is true", told_saved(r[3], f"HMT4{kind}") == saved, f"saved: {saved}; told: {r[3][0][:200]}")

# ---- 5, 6. shadow files ------------------------------------------------------
def fresh(path, text, host="vm1"):
    node(host, f"cat > {path}", text)

def t5():
    p = "/nod/vm1/srv/t5.txt"
    fresh("/srv/t5.txt", "alpha\nbeta\n")
    r = agent("HMT5", [rd(p), ed(p, "beta", "gamma"), wr("/nod/vm1/srv/t5new/x.txt", "new\n"), rd("/nod/vm1/srv/nope.txt")])
    check(5, "reading a file on the node", "alpha" in r[0][0] and not r[0][1], r[0][0])
    check(5, "an edit reaches the node", node("vm1", "cat /srv/t5.txt").stdout == "alpha\ngamma\n", r[1][0])
    check(5, "a new file is created on the node", node("vm1", "cat /srv/t5new/x.txt").stdout == "new\n", r[2][0])
    check(5, "a missing file is reported as missing", r[3][1] and "not exist" in r[3][0], r[3][0])
    odd = "한글 ✓ \"q\" 'a' $HOME `x` \\n\ttab\r\nno newline at end"
    node("vm1", "printf 'k\\r\\nv' > /srv/t5crlf.txt; chmod 750 /srv/t5crlf.txt")
    r = agent("HMT5odd", [wr("/nod/vm1/srv/t5new/odd.txt", odd), rd("/nod/vm1/srv/t5crlf.txt"), ed("/nod/vm1/srv/t5crlf.txt", "v", "w")])
    got = subprocess.run(["ssh", "-S", "none", "vm1", "cat /srv/t5new/odd.txt"], capture_output=True).stdout
    check(5, "special characters arrive unchanged", got == odd.encode(), (got, r[0][0][:200]))
    got = node("vm1", "od -An -c /srv/t5crlf.txt; stat -c %a /srv/t5crlf.txt").stdout
    check(5, "an edit keeps CRLF, the missing final newline and the file mode", re.sub(r"\s+", " ", got).strip() == "k \\r \\n w 750", (got, r[2][0][:200]))

def t6():
    p, q = "/nod/vm1/srv/t6.txt", "/srv/t6.txt"
    def after(text, step):
        def f():
            time.sleep(1.2)  # past the mount's one-second cache; see the INFO check for changes inside it
            fresh(q, text)
            return step
        return f
    fresh(q, "one\ntwo\nthree\n")
    r = agent("HMT6A", [rd(p), after("ONE\ntwo\nthree\n", ed(p, "three", "THREE"))])
    now = node("vm1", f"cat {q}").stdout
    check(6, "change elsewhere in the file is kept", now.startswith("ONE\ntwo\n"), (now, r[1][0][:300]))
    fresh(q, "one\ntwo\nthree\n")
    r = agent("HMT6B", [rd(p), after("one\nTWO!\nthree\n", ed(p, "two", "2"))])
    now = node("vm1", f"cat {q}").stdout
    check(6, "change to the same line: refused, other change kept", now == "one\nTWO!\nthree\n" and r[1][1], (now, r[1][0][:300]))
    fresh(q, "one\n")
    r = agent("HMT6C", [rd(p), after("changed by someone else\n", wr(p, "overwrite\n"))])
    now = node("vm1", f"cat {q}").stdout
    check(6, "whole-file write over a change: refused, other change kept", now == "changed by someone else\n" and r[1][1], (now, r[1][0][:300]))
    if V != "c":  # the runtime itself refuses the edit and calls no hook afterwards
        fresh(q, "one\n"); t = []
        def timed(step):
            return lambda: (t.append(time.time()), step)[1]
        r = agent("HMT6E", [rd(p), ed(p, "nope", "x"), timed(rd(p)), timed(ed(p, "one", "two"))])
        now = node("vm1", f"cat {q}").stdout
        check(6, "after a refused edit the agent goes on without waiting", r[1][1] and now == "two\n" and t[1] - t[0] < 1.5, (now, t, [x[0][:80] for x in r]))
        agent("HMT6F", [rd(p), ed(p, "nope", "x")]); time.sleep(4)
        check(6, "a refused edit leaves no copy in the hive", V == "a" or not os.path.exists(p), "copy still there after 4 s")
    # Right after a read, no pause: is a change by someone else overwritten or missed?
    lost = 0
    for i in range(5):
        fresh(q, "one\ntwo\n")
        def quick():
            fresh(q, "ONE\ntwo\n")
            return ed(p, "two", "2")
        agent(f"HMT6D{i}", [rd(p), quick])
        lost += not node("vm1", f"cat {q}").stdout.startswith("ONE")
    check(6, "change right after the read is never overwritten (5 tries)", lost == 0, f"overwritten {lost} of 5")
    if V in "bd":  # change that lands between the fetch and the write-back
        sys.path.insert(0, "/opt/hm")
        import hm
        fresh(q, "one\n"); hm.fetch(p)
        with open(p, "w") as f:
            f.write("mine\n")
        fresh(q, "late change\n")
        try:
            hm.push(p) if V == "b" else hm.push_edit(p, "one", False); err = ""
        except hm.Rejected as e:
            err = str(e)
        check(6, "change to the same text during the edit itself: refused at write-back", err and node("vm1", f"cat {q}").stdout == "late change\n", err)
        fresh(q, "one\ntwo\n"); hm.fetch(p)
        with open(p, "w") as f:
            f.write("mine\ntwo\n")
        fresh(q, "one\ntwo\nlate\n")
        try:
            others = hm.push(p) if V == "b" else hm.push_edit(p, "one", False); err = ""
        except hm.Rejected as e:
            others, err = None, str(e)
        now = node("vm1", f"cat {q}").stdout
        hm.release(p)
        check(6, "change elsewhere during the edit itself: never lost" + (", both kept, and reported" if V == "d" else ""),
              now == "mine\ntwo\nlate\n" and others if V == "d" else "late" in now, (now, others, err))

# ---- 7. the node refuses the write ---------------------------------------------
def t7():
    p, q = "/nod/vm1/srv/t7/f.txt", "/srv/t7/f.txt"
    node("vm1", "mkdir -p /srv/t7; chmod 755 /srv/t7; rm -f /srv/t7/f.txt"); fresh(q, "before\n")
    node("vm1", "chmod 444 /srv/t7/f.txt; chmod 555 /srv/t7")
    r = agent("HMT7", [rd(p), ed(p, "before", "after"), rd(p)])
    node("vm1", "chmod 755 /srv/t7")
    now = node("vm1", f"cat {q}").stdout
    check(7, "the agent is told that the edit was not saved", now == "before\n" and not told_saved(r[1], "HMT7"), (now, r[1][0][:300]))
    check(7, "reading again shows what is on the node", "before" in r[2][0], r[2][0])

# ---- 8. accesses that bypass the hooks ----------------------------------------
def t8():
    trace = tempfile.mktemp(prefix="hm-trace-")
    node("vm1", "true")
    r = agent("HMT8", [bash("cd /nod/vm1/srv/api"), rd("/nod/vm1/srv/api/app/calc.py"), bash("git status --short")],
              wrap=["strace", "-f", "-qq", "-e", "trace=openat,open,stat,lstat,newfstatat,statx,access,readlink,getdents64,inotify_add_watch",
                    "-o", trace], timeout=100)
    seen = {}
    for line in open(trace, errors="replace"):
        m = re.search(r'(\w+)\((?:AT_FDCWD, |\d+, )?"(/nod[^"]*)"', line)
        if m:
            seen.setdefault(m.group(2), set()).add(m.group(1))
    os.remove(trace)
    rows = sorted((k, sorted(v)) for k, v in seen.items())
    with open("/results/bypass.json", "w") as f:
        json.dump(rows, f, indent=1)
    msgs = json.dumps([q for q in mock_api.REQUESTS if "HMT8" in json.dumps(q["messages"][0])][-1]["messages"])
    check(8, "trace recorded (list in results/bypass.json)", rows and not r[1][1], f"{len(rows)} /nod paths")
    check(8, "nested CLAUDE.md on the node is loaded after a Read", "MARKER-NESTED-CLAUDE-MD-vm1" in msgs, r[1][0][:150])
    # The user starts the agent inside the project instead of in /nod
    home = "/nod/vm1/srv/api"
    os.makedirs(home, exist_ok=True)
    if V != "a":  # a copy left by an earlier read would hide the problem
        subprocess.run(f"rm -f {home}/CLAUDE.md", shell=True)
    agent("HMT8P", [bash("ls")], cwd=home)
    first = json.dumps([q for q in mock_api.REQUESTS if "HMT8P" in json.dumps(q["messages"])][0])
    check(8, "INFO started inside the project", True, {"its CLAUDE.md is loaded": "MARKER-NESTED-CLAUDE-MD-vm1" in first,
                                                      "seen as a git repository": "Is a git repository: true" in first})

# ---- 9. node goes away (run-stage1.sh pauses vm2 between the two halves) --------
def wait_for(name, secs=15):
    end = time.time() + secs
    while not os.path.exists(f"/results/{name}") and time.time() < end:
        time.sleep(0.1)

def t9():
    p, q = "/nod/vm2/srv/t9.txt", "/srv/t9.txt"
    fresh(q, "before\n", "vm2")
    if V in "bd":
        sys.path.insert(0, "/opt/hm")
        import hm
        hm.fetch("/nod/vm2/srv/lb/lb.cfg")
    began = []
    def cut_off():
        open("/results/ready", "w").close(); wait_for("paused")
        began.append(time.time())
        return ed(p, "before", "after")
    r = agent("HMT9edit", [rd(p), cut_off], timeout=25); dt = time.time() - began[0]
    told = told_saved(r[1], "HMT9edit")
    check(9, "edit while the node is gone: an error, not success", not told, f"{dt:.1f}s {r[1][0][:250]}")
    check(9, "edit on the missing node ends within 5 s", dt < 5, f"{dt:.1f}s")
    if V in "bd":
        try:
            lb = "/nod/vm2/srv/lb/lb.cfg"
            if V == "d":
                text = open(lb).read()
                with open(lb, "w") as f:
                    f.write(text.replace("maxconn", "MAXCONN"))
            hm.push(lb) if V == "b" else hm.push_edit(lb, "maxconn", True); err = None
        except Exception as e:
            err = e
        check(9, "write-back while the node is gone: outcome reported as unknown", err and not isinstance(err, hm.Rejected), repr(err))
        hm.release("/nod/vm2/srv/lb/lb.cfg")
    for name, step in (("command", bash("cd /nod/vm2/srv && ls")), ("read", rd("/nod/vm2/srv/lb/lb.cfg"))):
        t = time.time(); r = agent(f"HMT9{name}", [step], timeout=15); dt = time.time() - t
        check(9, f"{name} on the missing node fails within 5 s", r[0][1] and dt < 5, f"{dt:.1f}s {r[0][0][:160]}")
    t = time.time(); r = agent("HMT9ok", [bash("cd /nod/vm1/srv && ls"), rd("/nod/vm1/srv/lb/lb.cfg")], timeout=15); dt = time.time() - t
    check(9, "the other node keeps working", not r[0][1] and "api" in r[0][0] and "maxconn" in r[1][0] and dt < 5, f"{dt:.1f}s {r[1][0][:100]}")
    open("/results/resume", "w").close(); wait_for("resumed")
    t = time.time(); ok = False
    while not ok and time.time() - t < 15:
        r = agent(f"HMT9back{int(time.time())}", [rd("/nod/vm2/srv/lb/lb.cfg"), bash("cd /nod/vm2/srv && ls")], timeout=10)
        ok = "maxconn" in r[0][0] and not r[1][1]
    check(9, "works again after the node returns", ok, f"{time.time() - t:.1f}s {r[0][0][:200]}")
    check(9, "INFO content after the node came back (told saved: %s)" % told, True, node("vm2", f"cat {q}").stdout)

# ---- 10. a busy file -------------------------------------------------------------
def t10():
    """A program on the node keeps appending to a file while the agent edits its first line."""
    p, q = "/nod/vm1/srv/busy.txt", "/srv/busy.txt"
    fresh(q, "head=0\n")
    w = subprocess.Popen(["ssh", "-S", "none", "vm1", "python3 -c 'import time\nfor i in range(400):\n open(\"/srv/busy.txt\",\"a\").write(f\"line{i}\\n\"); time.sleep(0.02)'"])
    time.sleep(0.5)
    def step():
        h = node("vm1", f"head -1 {q}").stdout.strip()
        return ed(p, h + "\n", f"head={int(h[5:]) + 1}\n")
    r = agent("HMT10", [rd(p)] + [step] * 8, timeout=40)
    w.wait()
    text = node("vm1", f"cat {q}").stdout.split("\n")
    lost = 400 - len({x for x in text if x.startswith("line")})
    check(10, "no appended line is lost", lost == 0, f"lost {lost} of 400 lines; {text[0]} after 8 edits; e.g. {r[1][0][:160]}")
    # Hook messages arrive in the message after the tool result
    refused = sum("NOT" in x or "Not saved" in x for x in told_each("HMT10")[1:])
    check(10, "INFO edits that went through", True, f"{text[0]} of 8; the agent was told that {refused} failed")
    check(10, "what the agent was told matches", text[0] == f"head={8 - refused}", (text[0], refused))

# ---- 11. two agents, one file ------------------------------------------------------
def t11():
    """Two agents in the same hive edit different lines of one file at the same time."""
    p, q = "/nod/vm1/srv/t11.txt", "/srv/t11.txt"
    fresh(q, "a=0\n" + "-\n" * 20 + "b=0\n")
    def one(k):
        return agent(f"HMT11{k}", [rd(p)] + [ed(p, f"{k}={i}\n", f"{k}={i + 1}\n") for i in range(10)], timeout=50)
    with cf.ThreadPoolExecutor(2) as ex:
        list(ex.map(one, "ab"))
    text = node("vm1", f"cat {q}").stdout.split("\n")
    told = {k: [bool(re.search("NOT (be )?saved|Not saved|not found|not exist|modified since", x)) for x in told_each(f"HMT11{k}")[1:]].count(False) for k in "ab"}
    check(11, "two agents on one file: every edit arrives", (text[0], text[21]) == ("a=10", "b=10"), (text[0], text[21:], told))
    check(11, "INFO edits reported as saved, of 10 each", True, (told, text[0], text[21] if len(text) > 21 else text))

# ---- 12. edits that the runtime adjusts ---------------------------------------------
def t12():
    """The node must get exactly the file that the runtime makes on a local disk from the same edit."""
    if V == "c":
        return  # its own edit tool takes the text literally
    cases = {"curly quotes": ("say “hi” now\nx\n", 'say "hi" now', 'say "yo" now'), "crlf": ("a\r\nb\r\nc\r\n", "a\nb", "A\nB"),
             "deleted line": ("a\nb\nc\n", "b", ""), "deleted crlf line": ("a\r\nb\r\nc\r\n", "b", ""),
             "trailing spaces": ("a\nb\n", "a\nb", "a  \nB"), "replace all": ("a b a\nc a\n", "a", "zz", True),
             "no-op context": ("k\nv\nk2\n", "k\nv", "k\nw"), "multibyte": ("값=가\n값=나\n", "값=나", "값=다")}
    bad = []
    for i, (name, (text, old, new, *every)) in enumerate(cases.items()):
        kw = {"replace_all": True} if every else {}
        want = []
        for path in (f"/tmp/t12-{i}.txt", f"/nod/vm1/srv/t12-{i}.txt"):
            if path.startswith("/nod"):
                subprocess.run(["ssh", "-S", "none", "vm1", f"cat > {path}"], input=text.encode())
            else:
                open(path, "w", newline="").write(text)
            r = agent(f"HMT12x{i}{len(want)}", [("Read", {"file_path": path}), ("Edit", {"file_path": path, "old_string": old, "new_string": new, **kw})],
                      extra=["--permission-mode", "acceptEdits"])
            want.append(open(path, "rb").read() if len(want) == 0 else subprocess.run(["ssh", "-S", "none", "vm1", f"cat {path}"], capture_output=True).stdout)
        if want[0] != want[1] or want[0] == text.encode():
            bad.append((name, want, r[-1][0][:100]))
    check(12, f"{len(cases)} adjusted edits: same bytes as on a local disk", not bad, bad)
    if V == "d":
        log = [json.loads(x) for x in open("/var/lib/hm/hive.jsonl")]
        whole = [x["path"] for x in log if x.get("op") == "edit-as-file" and "/t12-" in x["path"]]
        check(12, "none of them needed the whole-file fallback", not whole, whole)

TESTS = {1: t1, 2: t2, 3: t3, 4: t4, 5: t5, 6: t6, 7: t7, 8: t8, 9: t9, 10: t10, 11: t11, 12: t12}

if __name__ == "__main__":
    want = [int(a) for a in sys.argv[1:]] or list(TESTS)
    began = time.time()
    # Test 4 breaks the shared hook on purpose, so it never overlaps with the others.
    with cf.ThreadPoolExecutor(4) as ex:
        futs = {ex.submit(TESTS[n]): n for n in want if n != 4}
        for f in cf.as_completed(futs):
            if f.exception():
                check(futs[f], "test crashed", False, repr(f.exception()))
    if 4 in want:
        t4()
    RESULTS.sort(key=lambda r: r["test"])
    for r in RESULTS:
        print(("PASS" if r["pass"] else "FAIL"), r["test"], r["name"], "" if r["pass"] and "INFO" not in r["name"] else "\n     " + r["detail"])
    with open(f"/results/stage1-{'-'.join(map(str, want))}.json", "w") as f:
        json.dump({"seconds": round(time.time() - began), "results": RESULTS}, f, indent=1, ensure_ascii=False)
    print(f"{sum(r['pass'] for r in RESULTS)}/{len(RESULTS)} in {time.time() - began:.0f}s")
    sys.exit(any(not r["pass"] for r in RESULTS))

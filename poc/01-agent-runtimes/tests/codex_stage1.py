#!/usr/bin/env python3
"""Stage 1 with Codex: the real runtime against a scripted model API. Same numbers as stage1.py where the test is the same.
Usage (inside the hive): python3 /tests/codex_stage1.py code|direct <test number>"""
import base64, concurrent.futures as cf, json, os, re, signal, subprocess, sys, tempfile, time
sys.path.insert(0, os.path.dirname(__file__))
import mock_codex as mock
from stage1 import CMDS, RESULTS, V, check, fresh, node, norm, until, wait_for

MODEL = mock.CODE_MODEL if sys.argv[1] == "code" else mock.DIRECT_MODEL
PORT = mock.serve()
HIVE = os.uname().nodename

def sh(cmd, workdir=None, **kw):
    return ("sh", {"cmd": cmd, **({"workdir": workdir} if workdir else {}), **kw})

def patch(*parts):
    return ("patch", "*** Begin Patch\n" + "".join(parts) + "*** End Patch\n")

def upd(path, *hunks, move=None):
    return f"*** Update File: {path}\n" + (f"*** Move to: {move}\n" if move else "") + "".join("@@\n" + h for h in hunks)

def ed(path, old, new, ctx=""):
    """Replaces whole lines, in the tool the variant gives the agent."""
    if V == "c":
        return ("mcp", "edit", {"path": path, "old_string": ctx + old + "\n", "new_string": ctx + new + "\n"})
    return patch(upd(path, "".join(f" {x}\n" for x in ctx.splitlines()) + f"-{old}\n+{new}\n"))

def rd(path):
    return ("mcp", "read", {"path": path}) if V == "c" else sh(f"cat {path}")

def start(marker, steps, cwd="/nod"):
    mock.SCRIPTS[marker] = steps
    home = tempfile.mkdtemp(prefix="cx-", dir="/home/dev")
    with open(f"{home}/config.toml", "w") as f:
        f.write(f'''model = "{MODEL}"
model_provider = "mock"
approval_policy = "never"
sandbox_mode = "danger-full-access"
[model_providers.mock]
name = "mock"
base_url = "http://127.0.0.1:{PORT}/v1"
wire_api = "responses"
[analytics]
enabled = false
''')
    return subprocess.Popen(["codex", "exec", "--skip-git-repo-check", f"run {marker}."], cwd=cwd, env={**os.environ, "CODEX_HOME": home},
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)

def said(marker):
    """Per step, what the model is told until its next one."""
    qs = [b for m, b in list(mock.REQUESTS) if m == marker]
    out, on = [], False
    for i in (qs[-1]["input"] if qs else []):
        if i.get("type") in ("function_call", "custom_tool_call"):
            out.append("")
        elif out:
            o = i.get("output", i.get("content", ""))
            out[-1] += o if isinstance(o, str) else "".join(x.get("text", "") for x in o)
    return out

def agent(marker, steps, timeout=45, cwd="/nod"):
    p = start(marker, steps, cwd)
    try:
        _, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        _, err = p.communicate(timeout=10)
    r = said(marker)
    return r + [f"(no result) {err[-300:]}"] * (len(steps) - len(r))

def shell(text):
    """(exit code, output) of a shell step."""
    if MODEL == mock.CODE_MODEL:
        m = re.search(r'\{"chunk_id".*\}', text, re.S)
        if not m:
            return None, text
        r = json.loads(m[0])
        return r.get("exit_code"), r["output"]
    m = re.search(r"exited with code (\d+)", text)
    return (int(m[1]) if m else None), text.split("Output:\n", 1)[-1]

def failed(text):
    return bool(re.search(r"NOT|Not saved|verification failed|blocked by|TOOL-ERROR|unreachable", text))

def cat(path, host="vm1"):
    p = subprocess.run(["ssh", "-S", "none", host, f"cat {path}"], capture_output=True)
    return p.stdout.decode() if p.returncode == 0 else None

# ---- 1, 2: shell -----------------------------------------------------------------
def t1():
    node("vm1", "cd /srv/api && python3 -m unittest -q")
    r, bad = agent("X1", [sh(c, "/nod/vm1/srv/api", max_output_tokens=9000) for c in CMDS]), []
    for c, text in zip(CMDS, r):
        d = node("vm1", "bash -s", f"cd /nod/vm1/srv/api && {{ {c}\n}}")
        rc, got = shell(text)
        want = d.stdout + d.stderr
        same = sorted(filter(None, norm(got).split("\n"))) == sorted(filter(None, norm(want).split("\n")))
        if len(want) > 30000:
            same = "xxxx" in got  # shortened by the runtime
        if rc != d.returncode or not same:
            bad.append((c, rc, d.returncode, got[:150], want[:150]))
    check(1, f"{len(CMDS)} commands match a direct run on the node", not bad, bad)
    refuse = [sh("diff /nod/vm1/srv/lb/lb.cfg /nod/vm2/srv/lb/lb.cfg"), sh("cat /nod/vm1/srv/lb/lb.cfg > /tmp/out"), sh("cat /nod/*/srv/lb/lb.cfg"),
              sh("cat /nod/vm2/srv/lb/lb.cfg", "/nod/vm1/srv")]
    r = agent("X1R", refuse)
    check(1, "ambiguous commands are refused with a hint", all("HiveMind:" in t and "blocked" in t for t in r), [t[-200:] for t in r])

def t2():
    r = agent("X2", [sh("cd /nod/vm1/srv/api && pwd; hostname"), sh("pwd; hostname"), sh("pwd; hostname", "/nod/vm2/srv/lb"),
                     sh("hostname", "/nod/vm1/no/such/dir"), sh("cd /tmp && hostname"), sh("hostname", "/tmp"), sh("hostname", "/nod/vm9")])
    check(2, "a command with a place runs there", shell(r[0]) == (0, "/nod/vm1/srv/api\nvm1\n") and shell(r[2]) == (0, "/nod/vm2/srv/lb\nvm2\n"), r[:3])
    check(2, "cd does not carry over, and the next command is refused instead of running in the hive", "does not say where" in r[1], r[1])
    check(2, "a directory that does not exist on the node: an error, not another place", shell(r[3])[0] == 1 and "No such file" in r[3], r[3])
    check(2, "hive commands run in the hive", shell(r[4])[1].strip() == HIVE, r[4])
    check(2, "INFO workdir /tmp, no path in the command", True, r[5][-200:])
    check(2, "an unknown node is refused", failed(r[6]), r[6])
    os.path.isdir("/nod/vm1/srv/api") or agent("X2D", [sh("true", "/nod/vm1/srv/api")])
    r = agent("X2P", [sh("pwd; hostname; git status --short | head -3")], cwd="/nod/vm1/srv/api")
    first = json.dumps([b for m, b in mock.REQUESTS if m == "X2P"][0])
    check(2, "started inside a project: commands run on the node", shell(r[0])[1].startswith("/nod/vm1/srv/api\nvm1"), r[0])
    check(2, "INFO started inside a project: its AGENTS.md is loaded", True, "MARKER-NESTED-AGENTS" in first)

# ---- 3: stopping -------------------------------------------------------------------
def t3():
    for tag, sig, name in ((7201, signal.SIGINT, "Ctrl+C"), (7202, signal.SIGTERM, "SIGTERM")):
        p = start(f"X3{tag}", [sh(f"sleep {tag}", "/nod/vm1/srv")])
        seen = until(tag, "1"); p.send_signal(sig)
        try:
            p.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
        after = until(tag, "0")
        check(3, f"{name} leaves nothing on the node", (seen, after) == ("1", "0"), (seen, after))
    p = start("X3Y", [sh("sleep 7203", "/nod/vm1/srv", yield_time_ms=500), lambda: (time.sleep(3), sh("true", "/nod/vm1"))[1]])  # keeps running while the agent goes on, then the agent ends
    seen = until(7203, "1"); p.communicate(timeout=30); after = until(7203, "0")
    check(3, "a command left running ends with the session", (seen, after) == ("1", "0"), (seen, after))
    p = start("X3K", [sh("sleep 7204", "/nod/vm1/srv")])
    seen = until(7204, "1"); os.killpg(p.pid, signal.SIGKILL); after = until(7204, "0", 4)
    check(3, "INFO runtime killed with SIGKILL", True, f"running before: {seen}, left after: {after}")
    subprocess.run(["pkill", "-f", "hm.py run"]); until(7204, "0")

# ---- 4: broken hook ------------------------------------------------------------------
def t4():
    fresh("/srv/x4.txt", "one\n")
    for kind in ("crash", "truncated", "empty", "hang"):
        node("vm1", "rm -f /srv/x4-new.txt")
        steps = [sh("echo RAN; hostname", "/nod/vm1/srv"), sh("echo RAN; hostname")]
        if kind != "hang":
            steps += [patch("*** Add File: /nod/vm1/srv/x4-new.txt\n+x\n"), patch(upd("/nod/vm1/srv/x4.txt", "-one\n+two\n")), sh("echo RAN", "/tmp", login=True)]
        with open("/var/lib/hm/fault", "w") as f:
            f.write(kind)
        try:
            r = agent(f"X4{kind}", steps)
        finally:
            os.remove("/var/lib/hm/fault")
        shells = r[:2] + r[4:]
        check(4, f"hook {kind}: no command runs", all("did NOT run" in t and "RAN" not in t for t in shells), [t[-150:] for t in shells])
        if kind != "hang":
            stray = [p for p in ("/nod/vm1/srv/x4-new.txt", "/nod/vm1/srv/x4.txt") if os.path.exists(p)]
            check(4, f"hook {kind}: patches fail, and nothing lands in the hive", all(re.search("[Ff]ailed", t) for t in r[2:4]) and not stray and cat("/srv/x4.txt") == "one\n",
                  (stray, [t[-200:] for t in r[2:4]]))

# ---- 5, 6, 7: edits ------------------------------------------------------------------
def t5():
    a, b = "/nod/vm1/srv/x5.txt", "/nod/vm2/srv/x5.txt"
    body = "".join(f"line {i}\n" for i in range(1, 41))
    fresh("/srv/x5.txt", body); fresh("/srv/x5.txt", body, "vm2")
    agent("X5A", [rd(a), ed(a, "line 3", "LINE 3")])
    check(5, "an edit reaches the node", cat("/srv/x5.txt") == body.replace("line 3\n", "LINE 3\n"), cat("/srv/x5.txt")[:60])
    node("vm1", "printf 'k\\r\\nv\\r\\nlast' > /srv/x5crlf.txt; chmod 750 /srv/x5crlf.txt")
    if V == "c":
        r = agent("X5C", [("mcp", "write", {"path": "/nod/vm1/srv/x5n/new.txt", "content": "한글 ✓ \"q\" $HOME\n"}), rd("/nod/vm1/srv/nope.txt"),
                          patch(upd(a, "-line 5\n+LINE 5\n"))])
        check(5, "a new file with special characters", cat("/srv/x5n/new.txt") == "한글 ✓ \"q\" $HOME\n", r[0])
        check(5, "a missing file is reported as missing", "not exist" in r[1], r[1])
        check(5, "the built-in apply_patch is refused, with the way out", "mcp__nod__edit" in r[2] and "line 5\n" in cat("/srv/x5.txt"), r[2])
        return
    node("vm1", "printf 'bye\\n' > /srv/x5del.txt; printf 'm1\\nm2\\n' > /srv/x5mv.txt; rm -rf /srv/x5n /srv/x5moved.txt")
    r = agent("X5B", [
        patch(upd(a, " line 9\n-line 10\n+LINE 10\n+line 10b\n", "-line 30\n line 31\n", "-line 40\n+LINE 40\n"), upd(b, "-line 7\n+LINE 7\n"),
              "*** Add File: /nod/vm1/srv/x5n/new.txt\n+한글 ✓ \"q\" $HOME `x` \\n\n+\ttab\n", "*** Delete File: /nod/vm1/srv/x5del.txt\n",
              upd("/nod/vm1/srv/x5mv.txt", "-m2\n+M2\n", move="/nod/vm1/srv/x5moved.txt")),
        patch(upd("/nod/vm1/srv/x5crlf.txt", "-v\n+w\n")), patch(upd("/nod/vm1/srv/nope.txt", "-a\n+b\n")), patch("*** Add File: /tmp/x5-hive.txt\n+hive\n")])
    want = body.replace("line 3\n", "LINE 3\n").replace("line 10\n", "LINE 10\nline 10b\n").replace("line 30\n", "").replace("line 40\n", "LINE 40\n")
    check(5, "one patch, several places, files and nodes", cat("/srv/x5.txt") == want and cat("/srv/x5.txt", "vm2") == body.replace("line 7\n", "LINE 7\n"), r[0])
    check(5, "add, delete and move", (cat("/srv/x5n/new.txt"), cat("/srv/x5del.txt"), cat("/srv/x5mv.txt"), cat("/srv/x5moved.txt")) ==
          ("한글 ✓ \"q\" $HOME `x` \\n\n\ttab\n", None, None, "m1\nM2\n"), r[0])
    check(5, "a missing file is reported as missing", "No such file" in r[2], r[2])
    check(5, "a patch for a hive file works as usual", os.path.exists("/tmp/x5-hive.txt") and open("/tmp/x5-hive.txt").read() == "hive\n", r[3])
    r = agent("X5R", [patch(upd("app/calc.py", "@@\n")[:0] + "*** Add File: app/x5rel.txt\n+rel\n")], cwd="/nod/vm1/srv/api") if os.path.isdir("/nod/vm1/srv/api") or agent("X5D", [sh("true", "/nod/vm1/srv/api")]) else [""]
    check(5, "a relative path in a patch, started inside a project", cat("/srv/api/app/x5rel.txt") == "rel\n", r[0]); node("vm1", "rm -f /srv/api/app/x5rel.txt")
    mode = node("vm1", "stat -c %a /srv/x5crlf.txt").stdout.strip()
    check(5, "the file mode is kept", mode == "750", mode)
    # Same patches on a local copy and on the node: same bytes?
    cases = {"crlf": ("k\r\nv\r\nlast\r\n", "-v\n+w\n"), "no final newline": ("a\nb", "-b\n+c\n"), "typographic quotes": ("x\nsay “hi” now\ny\n", '-say "hi" now\n+say "yo" now\n'),
             "trailing spaces": ("a  \nb\n", "-a\n+A\n"), "repeated lines": ("b\nb\nb\nb\nz\n", " b\n-z\n+y\n"), "empty the file": ("only\n", "-only\n"), "end of file": ("a\nb\n", " b\n+c\n*** End of File\n")}
    steps = []
    for i, (text, h) in enumerate(cases.values()):
        for path in (f"/tmp/x5s{i}.txt", f"/nod/vm1/srv/x5s{i}.txt"):
            if path.startswith("/tmp"):
                open(path, "w", newline="").write(text)
            else:
                subprocess.run(["ssh", "-S", "none", "vm1", f"cat > {path}"], input=text.encode())
            steps.append(patch(upd(path, h)))
    r, bad = agent("X5S", steps), []
    for i, name in enumerate(cases):
        here = open(f"/tmp/x5s{i}.txt", newline="").read()
        p = subprocess.run(["ssh", "-S", "none", "vm1", f"cat /srv/x5s{i}.txt"], capture_output=True).stdout.decode()
        if here != p:
            bad.append((name, here, p, r[2 * i + 1][-200:]))
    check(12, f"{len(cases)} patches that the runtime adjusts: same bytes as on a local disk", not bad, bad)

def t6():
    p, q = "/nod/vm1/srv/x6.txt", "/srv/x6.txt"
    def after(text, step):
        return lambda: (fresh(q, text), step)[1]
    base = "".join(f"{i}\n" for i in range(1, 10))
    fresh(q, base)
    agent("X6A", [rd(p), after(base.replace("1\n", "ONE\n", 1), ed(p, "8", "EIGHT"))])
    check(6, "change elsewhere in the file is kept", cat(q) == base.replace("1\n", "ONE\n", 1).replace("8\n", "EIGHT\n"), cat(q))
    fresh(q, base)
    r = agent("X6B", [rd(p), after(base.replace("8\n", "8!\n"), ed(p, "8", "EIGHT"))])
    check(6, "change to the same line: refused, other change kept", cat(q) == base.replace("8\n", "8!\n") and failed(r[1]), (cat(q), r[1]))
    if V == "d":
        sys.path.insert(0, "/opt/hm")
        import codex, hm
        late = base.replace("1\n", "ONE\n", 1) + "more\n"
        fresh(q, late)
        others = codex.save(p, base.encode(), base.replace("5\n", "FIVE\n").encode())
        check(6, "change elsewhere during the edit itself: both kept, and noticed", others and cat(q) == late.replace("5\n", "FIVE\n"), cat(q))
        for name, edited in (("edit", b"1\n2\n"), ("delete", None)):
            fresh(q, "someone else\n")
            try:
                codex.save(p, base.encode(), edited); err = ""
            except hm.Rejected as e:
                err = str(e)
            check(6, f"{name} over another version: refused", err and cat(q) == "someone else\n", (err, cat(q)))
    # Right after a refused patch: no waiting
    fresh(q, base); t = []
    r = agent("X6E", [ed(p, "nope", "x"), lambda: (t.append(time.time()), ed(p, "5", "FIVE"))[1], lambda: (t.append(time.time()), sh("true", "/nod/vm1"))[1]])
    check(6, "after a refused edit the agent goes on without waiting", failed(r[0]) and "FIVE" in cat(q) and t[1] - t[0] < 1.5, (t, r))

def t7():
    q = "/srv/x7/f.txt"
    node("vm1", "mkdir -p /srv/x7; chmod 755 /srv/x7"); fresh(q, "before\n"); node("vm1", "chmod 555 /srv/x7")
    r = agent("X7", [ed("/nod/vm1" + q, "before", "after")])
    node("vm1", "chmod 755 /srv/x7")
    check(7, "the agent is told that the edit was not saved", cat(q) == "before\n" and failed(r[0]), r[0])

# ---- 9: node goes away (see run-codex.sh) ----------------------------------------------
def t9():
    p, q = "/nod/vm2/srv/x9.txt", "/srv/x9.txt"
    fresh(q, "before\n", "vm2")
    agent("X9pre", [sh("true", "/nod/vm2/srv")])
    open("/results/ready", "w").close(); wait_for("paused")
    for name, step in (("command", sh("ls", "/nod/vm2/srv")), ("edit", ed(p, "before", "after"))):
        t = []
        r = agent(f"X9{name}", [lambda: (t.append(time.time()), step)[1], lambda: (t.append(time.time()), sh("hostname", "/nod/vm1/srv"))[1]], timeout=25)
        dt = t[1] - t[0] if len(t) == 2 else 99
        check(9, f"{name} on the missing node: an error within 5 s", dt < 5 and (failed(r[0]) or shell(r[0])[0] == 255), f"{dt:.1f}s {r[0][-300:]}")
        check(9, f"the other node keeps working after the {name}", "vm1" in r[1], r[1])
    open("/results/resume", "w").close(); wait_for("resumed")
    end, ok = time.time() + 15, False
    while not ok and time.time() < end:
        ok = "x9.txt" in agent(f"X9back{int(time.time())}", [sh("ls", "/nod/vm2/srv")], timeout=10)[0]
    check(9, "works again after the node returns", ok)
    check(9, "the failed edit did not land later", cat(q, "vm2") == "before\n", cat(q, "vm2"))

# ---- 10, 11: concurrent writers ----------------------------------------------------------
def t10():
    p, q = "/nod/vm1/srv/x10.txt", "/srv/x10.txt"
    fresh(q, "head=0\nsecond\n")
    w = subprocess.Popen(["ssh", "-S", "none", "vm1", f"python3 -c 'import time\nfor i in range(400):\n open(\"{q}\",\"a\").write(f\"line{{i}}\\n\"); time.sleep(0.02)'"])
    time.sleep(0.5)
    def step():
        h = node("vm1", f"head -1 {q}").stdout.strip()
        return ed(p, h, f"head={int(h[5:]) + 1}")
    r = agent("X10", [step] * 8)
    w.wait()
    text = cat(q).split("\n")
    lost = 400 - len({x for x in text if x.startswith("line")})
    told = sum(not failed(x) for x in r)
    check(10, "no appended line is lost", lost == 0, f"lost {lost} of 400")
    check(10, "what the agent was told matches", text[0] == f"head={told}", (text[0], told))
    check(10, "INFO edits that went through", True, f"{text[0]} of 8; told {told}")

def t11():
    p, q = "/nod/vm1/srv/x11.txt", "/srv/x11.txt"
    gap = "-\n" * 20
    fresh(q, f"a=0\n{gap}b=0\n")
    with cf.ThreadPoolExecutor(2) as ex:
        list(ex.map(lambda k: agent(f"X11{k}", [ed(p, f"{k}={i}", f"{k}={i + 1}") for i in range(10)]), "ab"))
    t = cat(q).split("\n")
    check(11, "two agents on one file: every edit arrives", (t[0], t[21]) == ("a=10", "b=10"), (t[0], t[21]))
    if MODEL == mock.CODE_MODEL:  # one agent, one script, six edits of the same file at once
        fresh(q, "".join(f"k{i}=0\n{gap}" for i in range(6)))
        calls = [mock.call(ed(p, f"k{i}=0", f"k{i}=1")) for i in range(6)]
        r = agent("X11P", [("js", "const r = await Promise.allSettled([" + ",".join(f"tools.{n}({json.dumps(a)})" for n, a in calls) + "]); text(r.map(x => x.status))")])
        n = len(re.findall(r"^k\d=1$", cat(q), re.M))
        check(11, "one agent, six edits of one file at the same time: every edit arrives", n == 6, (n, r[0]))

def t8():
    """Things that apply to one runtime only: how the model gets at the tools."""
    agent("X8", [sh("true", "/nod/vm1")])
    first = json.dumps([b for m, b in mock.REQUESTS if m == "X8"][0])
    if V == "c":
        check(8, "INFO MCP tools in the first request", True, {"named": "mcp__nod" in first, "with description": "Replace old_string" in first})
        return
    node("vm1", "echo iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg== | base64 -d > /srv/x8.png")
    r = agent("X8I", [("img", "/nod/vm1/srv/x8.png")])
    last = json.dumps([b for m, b in mock.REQUESTS if m == "X8I"][-1]["input"])
    check(8, "an image on a node can be viewed", "TOOL-ERROR" not in r[0] and ("data:image" in last or "image_url" in last), r[0][-300:])
    # Models also call apply_patch as a shell command
    fresh("/srv/x8.txt", "one\n")
    r = agent("X8P", [sh("apply_patch <<'E'\n*** Begin Patch\n*** Update File: /nod/vm1/srv/x8.txt\n@@\n-one\n+two\n*** End Patch\nE\n")])
    check(8, "INFO apply_patch as a shell command", True, (cat("/srv/x8.txt"), r[0][-250:]))

T = {1: t1, 2: t2, 3: t3, 4: t4, 5: t5, 6: t6, 7: t7, 8: t8, 9: t9, 10: t10, 11: t11}
if __name__ == "__main__":
    n, began = int(sys.argv[2]), time.time()
    try:
        T[n]()
    except Exception as e:
        import traceback
        check(n, "test crashed", False, traceback.format_exc()[-500:])
    for r in RESULTS:
        print("PASS" if r["pass"] else "FAIL", r["test"], r["name"], "" if r["pass"] and "INFO" not in r["name"] else "\n     " + r["detail"])
    print(f"{sum(r['pass'] for r in RESULTS)}/{len(RESULTS)} in {time.time() - began:.0f}s")
    sys.exit(any(not r["pass"] for r in RESULTS))

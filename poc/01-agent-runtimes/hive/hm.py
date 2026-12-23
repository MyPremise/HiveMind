#!/usr/bin/env python3
"""Hive side of the PoC: hooks, routing, remote exec, shadow files. Throwaway code."""
import base64, hashlib, json, os, re, shlex, shutil, subprocess, sys, time, uuid

NODES = os.environ.get("HM_NODES", "vm1,vm2").split(",")
NET = os.environ.get("HM_NET", "172.31.77")
HOSTS = {"vm1": f"{NET}.11", "vm2": f"{NET}.12"}
VARIANT = os.environ.get("HM_VARIANT", "b")
STATE = "/var/lib/hm"

def log(**kw):
    with open(f"{STATE}/hive.jsonl", "a") as f:
        f.write(json.dumps({"t": time.time(), **kw}) + "\n")

def b64(obj):
    return base64.b64encode(json.dumps(obj).encode()).decode()

# ---- routing ----------------------------------------------------------------

class Refuse(Exception):
    pass

class Rejected(OSError):
    """The node answered and did not write. Any other failure leaves the outcome unknown."""

def node_of(path):
    m = re.match(r"/nod/([^/]+)(?:/|$)", path)
    return m.group(1) if m else None

LEAD = re.compile(r"\s*cd\s+(?:--\s+)?(['\"]?)(/[^\s'\";|&]*)\1\s*(?:&&|;|\n|$)")

def route(cmd, cwd, moved=None):
    """Returns (node or None for the hive, directory). Raises Refuse when unsure.

    moved: for a subagent, the other directory it went to earlier. The runtime put it back
    in cwd, which it may have forgotten. Claude Code also removes a leading `cd <cwd> &&`
    before the hook sees the command, so the hint uses `cd --`, which it leaves alone."""
    named = {n for n in re.findall(r"/nod/([^/\s'\";|&()<>]*)", cmd) if n}
    for n in named:
        if n not in NODES:
            raise Refuse(f"/nod/{n} is not a known node (nodes: {', '.join(NODES)}). Name one node explicitly.")
    here, lead = node_of(cwd), LEAD.match(cmd)
    in_hive = False
    if lead and node_of(lead.group(2)):
        here = node_of(lead.group(2))
        cwd = f"/nod/{here}"
    elif lead and (moved is not None or not here):
        here, in_hive = None, True  # `cd /tmp && ...` names the hive
    if len(named) > 1 or (here and named - {here}):
        raise Refuse("this command involves several nodes. Run one command per node, "
                     "each starting with `cd -- /nod/<node>/... &&`.")
    if named and in_hive:
        raise Refuse("this command starts in the hive but names a node. Start with `cd -- /nod/<node>/... &&`.")
    if not named and not lead and (moved or cwd == "/nod"):
        why = f"You are in {cwd}, not in {moved}: a subagent's directory is reset after every command. " if moved else ""
        raise Refuse(f"this command does not say where to run. {why}"
                     "Start with `cd -- /nod/<node>/... &&` for a node, or `cd -- /tmp &&` for the hive itself.")
    if here and here not in NODES:
        raise Refuse(f"/nod/{here} is not a known node (nodes: {', '.join(NODES)}).")
    if here:
        return here, cwd
    if named:
        if re.search(r">\s*(?!&|/dev/null|/nod/)\S", cmd):
            raise Refuse("this command reads a node but writes elsewhere. "
                         "Start with `cd -- /nod/<node>/... &&` to run all of it on the node.")
        node = named.pop()
        return node, f"/nod/{node}"
    return None, cwd

def subagent_moved(agent, cmd, cwd):
    """Where a subagent last went, "" if it never left cwd. Remembers where cmd goes."""
    f = f"{STATE}/agent-{re.sub(r'[^A-Za-z0-9_-]', '', agent)}"
    last = open(f).read() if os.path.exists(f) else ""
    lead = LEAD.match(cmd)
    if lead:
        with open(f, "w") as out_file:
            out_file.write(lead.group(2))
    return "" if last.rstrip("/") == cwd else last

# ---- transport --------------------------------------------------------------

def link(node):
    """Starts the shared connection on its own. If ssh started it on demand, it would
    inherit our output pipes and keep the runtime waiting for them to close."""
    if not os.path.exists(f"/tmp/hm-ssh-{HOSTS[node]}"):
        subprocess.run(["ssh", "-MNf", "-o", "ControlPersist=yes", node], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        if not os.path.exists(f"/tmp/hm-ssh-{HOSTS[node]}"):
            raise OSError(f"{node} is unreachable")

def call(node, req, stdin=b""):
    link(node)
    p = subprocess.run(["ssh", node, "hm-node", b64(req)], input=stdin, capture_output=True, timeout=6)
    if p.returncode:
        raise OSError(f"{node} is unreachable or refused the request: {p.stderr.decode().strip()}")
    return p.stdout.decode()

def run(payload, outfile):
    r = json.loads(base64.b64decode(payload))
    req = {"op": "exec", "id": uuid.uuid4().hex, "cwd": r["cwd"], "cmd": r["cmd"]}
    try:
        link(r["node"])
    except (OSError, subprocess.TimeoutExpired):
        print(f"hm: {r['node']} is unreachable. The command did not run.", file=sys.stderr)
        return 255
    # Our end of the pipe closes when we die, which tells the node to stop the command.
    p = subprocess.Popen(["ssh", r["node"], "hm-node", b64(req)], stdin=subprocess.PIPE)
    rc = p.wait()
    log(op="run", node=r["node"], cmd=r["cmd"], rc=rc)
    if rc == 255:
        print(f"hm: lost or could not reach {r['node']} (or the command itself returned 255). "
              "The command may or may not have run.", file=sys.stderr)
    elif outfile != "-" and re.search(r"\b(cd|pushd|popd)\b", r["cmd"]):
        d = call(r["node"], {"op": "cwd", "id": req["id"]}).strip()
        if d and not d.startswith("/nod/"):
            d = f"/nod/{r['node']}{d}"
        with open(outfile, "w") as f:
            f.write(d)
    return rc

# ---- shadow files -----------------------------------------------------------

def basefile(path):
    return f"{STATE}/base-{hashlib.sha256(path.encode()).hexdigest()}"

def sha_local(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except (FileNotFoundError, IsADirectoryError):
        return None

def drop(path):
    if os.path.isfile(path):
        os.remove(path)

def cachefile(path):
    return basefile(path).replace("/base-", "/cache-")

def release(path):
    """Ends one file operation. The copy never outlives it, so a broken hook can't
    lead the agent to an old copy, and an edit without a fetch can't be written back."""
    drop(path)
    drop(basefile(path))

def lockfile(path):
    return basefile(path).replace("/base-", "/lock-")

def acquire(path, who):
    """Variant d: agents in one hive share the copy's path, so one file operation at a time per file."""
    end = time.time() + 8
    while True:
        try:
            with open(lockfile(path), "x") as f:
                f.write(who)
            return
        except FileExistsError:
            pass
        try:
            with open(lockfile(path)) as f:
                holder = f.read()
            old = time.time() - os.path.getmtime(lockfile(path)) > 14  # its owner died; hooks end within 15 s
        except FileNotFoundError:
            continue
        # An agent's edits run one after another, so its own earlier edit is over: the runtime refused it
        # ("string not found") and calls no hook in that case.
        if old or (holder.split()[:1] == who.split()[:1] and holder.split()[1] != "Read"):
            finish(path, holder)
            continue
        if time.time() > end:
            raise OSError("another agent in this hive is working on this file. Nothing was done; try again")
        time.sleep(0.02)

def finish(path, who):
    """release, plus the lock in variant d. Does nothing if the file is someone else's by now."""
    if VARIANT == "d":
        try:
            with open(lockfile(path)) as f:
                if f.read() != who:
                    return
        except FileNotFoundError:
            return
    release(path)
    if VARIANT == "d":
        drop(lockfile(path))

def expire_later(path, who):
    """The runtime calls no hook after an edit it refuses itself, so the copy also ends by time."""
    subprocess.Popen(["sh", "-c", 'sleep 3; exec /opt/hm/hm.py expire "$0" "$1"', path, who], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def fetch(path):
    node = node_of(path)
    r = json.loads(call(node, {"op": "get", "path": path, "have": sha_local(cachefile(path))}))
    for p, data in r["context"].items():
        if p != path:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(base64.b64decode(data))
    if r["state"] == "dir":
        os.makedirs(path, exist_ok=True)
        return
    if r["state"] == "absent":
        drop(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if r["state"] == "file":
        with open(cachefile(path), "wb") as f:
            f.write(base64.b64decode(r["data"]))
    if r["state"] in ("file", "same"):
        shutil.copyfile(cachefile(path), path)
        os.utime(path, (r["mtime"], r["mtime"]))
    with open(basefile(path), "w") as f:
        f.write(r.get("sha", "absent"))

def push(path):
    with open(path, "rb") as f:
        data = f.read()
    with open(basefile(path)) as f:
        base = f.read()
    r = json.loads(call(node_of(path), {"op": "put", "path": path, "base": base,
                                        "sha": hashlib.sha256(data).hexdigest()}, base64.b64encode(data)))
    if r["state"] != "ok":
        raise Rejected(f"the file changed on {node_of(path)} in the meantime" if r["state"] == "conflict" else r["state"])

def change(base, edited, old):
    """What to replace with what, so that it turns base into edited exactly; None if unsure.

    The runtime adjusts edits: it matches curly quotes, keeps CRLF, removes the line break of a
    deleted line, trims trailing spaces. So the strings in the hook input are only a starting point."""
    for o in (old, old + "\n", old.replace("\n", "\r\n"), old.replace("\n", "\r\n") + "\r\n"):
        o = o.encode()
        n = base.count(o) if o else 0
        size = len(o) + (len(edited) - len(base)) // n if n else -1
        if size < 0:
            continue
        at = base.find(o)
        new = edited[at:at + size]
        if base.replace(o, new) == edited:
            return o, new
    return None

def push_edit(path, old, every):
    """Variant d: sends the change instead of the file. Returns True if others changed the file as well."""
    with open(path, "rb") as f:
        edited = f.read()
    with open(basefile(path)) as f:
        base = f.read()
    found = None
    if base != "absent":
        with open(cachefile(path), "rb") as f:
            before = f.read()
        found = change(before, edited, old)
    try:
        body = json.dumps({"old": found[0].decode(), "new": found[1].decode(), "all": every}).encode()
    except (TypeError, UnicodeDecodeError):  # not expressible as one replacement: whole file, version checked
        log(op="edit-as-file", path=path)
        push(path)
        return False
    r = json.loads(call(node_of(path), {"op": "edit", "path": path}, body))
    if r["state"] != "ok":
        raise Rejected(f"{r['state']} on {node_of(path)}")
    if r["sha"] == hashlib.sha256(edited).hexdigest():
        with open(cachefile(path), "wb") as f:
            f.write(edited)  # the next fetch has nothing to transfer
    return r["before"] != base

# ---- hooks ------------------------------------------------------------------

def owner(d):
    """<agent> <tool> <call>"""
    return f"{d['session_id']}/{d.get('agent_id', '')} {d['tool_name']} {d['tool_use_id']}"

def out(**kw):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", **kw}}))

def deny(reason):
    log(op="refuse", reason=reason)
    out(permissionDecision="deny", permissionDecisionReason=f"HiveMind: {reason}")

def file_path(inp, cwd):
    p = inp.get("file_path") or inp.get("notebook_path") or ""
    return os.path.normpath(os.path.join(cwd, p))

def fault():
    """Tests only: fails on purpose. True: stop without an answer."""
    if os.path.exists(f"{STATE}/fault"):
        kind = open(f"{STATE}/fault").read().strip()
        if kind == "crash":
            sys.exit(1)
        if kind == "hang":
            time.sleep(60)
        if kind == "truncated":
            print('{"hookSpecificOutput": {"hookEventName":')
        return kind in ("truncated", "empty")

def hook_pre():
    if fault():
        return
    d = json.load(sys.stdin)
    tool, inp, cwd = d["tool_name"], d["tool_input"], d["cwd"]
    log(op="pre", tool=tool, cwd=cwd, input=inp)
    if tool == "Bash":
        try:
            moved = subagent_moved(d["agent_id"], inp["command"], cwd) if "agent_id" in d else None
            node, where = route(inp["command"], cwd, moved)
        except Refuse as e:
            return deny(str(e))
        nonce = uuid.uuid4().hex
        open(f"{STATE}/pass/{nonce}", "w").close()
        if node:
            arg = shlex.quote(b64({"node": node, "cwd": where, "cmd": inp["command"]}))
            out(permissionDecision="allow", updatedInput={**inp, "command": f". /opt/hm/enter.sh {arg}\n# hm-pass={nonce}"})
        else:  # runs in the hive under the runtime's own permission rules
            out(updatedInput={**inp, "command": f"{inp['command']}\n# hm-pass={nonce}"})
        return
    if tool in ("Grep", "Glob"):
        return deny("search with grep, rg or find through Bash instead.")
    path = file_path(inp, cwd)
    node = node_of(path)
    if node is None:
        return
    if node not in NODES:
        return deny(f"{node} is not a known node.")
    if VARIANT == "c":
        return deny(f"use the {', '.join('mcp__nod__' + t for t in ('read', 'edit', 'write'))} tools for files on nodes.")
    try:
        if VARIANT == "d":
            acquire(path, owner(d))
    except OSError as e:
        return deny(str(e))
    try:
        fetch(path)
    except (OSError, subprocess.TimeoutExpired) as e:
        drop(path)
        finish(path, owner(d))
        return deny(str(e))
    if VARIANT == "d":
        expire_later(path, owner(d))
    out(permissionDecision="allow")

def hook_post():
    d = json.load(sys.stdin)
    path = file_path(d["tool_input"], d["cwd"])
    if node_of(path) not in NODES:
        return
    try:
        if d["tool_name"] == "Read":
            return
        if VARIANT == "d" and d["tool_name"] == "Edit":
            if push_edit(path, d["tool_response"]["oldString"], d["tool_response"]["replaceAll"]):
                print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext":
                      f"HiveMind: the edit was saved. {path} also has other changes, made on {node_of(path)} "
                      "during this edit; they were kept. Read the file again if they matter."}}))
        else:
            push(path)
        log(op="pushed", path=path)
    except Exception as e:
        log(op="push-failed", path=path, error=str(e))
        what = "was NOT saved" if isinstance(e, Rejected) else "may NOT be saved (no confirmation)"
        print(f"HiveMind: this edit {what} to {node_of(path)}: {e}. "
              "Read the file again before retrying.", file=sys.stderr)
        sys.exit(2)
    finally:
        finish(path, owner(d))

def hook_failed():
    d = json.load(sys.stdin)
    path = file_path(d["tool_input"], d["cwd"])
    if node_of(path) in NODES:
        finish(path, owner(d))

if __name__ == "__main__":
    what = sys.argv[1]
    if what == "hook-pre":
        hook_pre()
    elif what == "hook-post":
        hook_post()
    elif what == "hook-failed":
        hook_failed()
    elif what == "expire":
        finish(sys.argv[2], sys.argv[3])
    elif what == "run":
        sys.exit(run(sys.argv[2], sys.argv[3]))

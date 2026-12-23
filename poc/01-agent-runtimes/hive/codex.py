#!/usr/bin/env python3
"""Codex hooks: routing as in hm.py, and file edits. Throwaway code.

Codex reads files through shell commands, so only apply_patch (and view_image) touch files in the
hive. The hook can rewrite the paths in a patch, so each call works on private copies outside /nod:
nothing is shared between calls, which code mode really runs at the same time. /nod itself is
read-only in the hive: if the hook fails, a patch fails too instead of landing in the hive."""
import base64, difflib, fcntl, hashlib, json, os, re, shlex, shutil, subprocess, sys, uuid
sys.path.insert(0, "/opt/hm")
import hm

WORK = f"{hm.STATE}/work"
FILE = re.compile(r"^(\*\*\* (?:Add File|Update File|Delete File|Move to): )(.+?)[ \t\r]*$", re.M)

def allow(**new):
    hm.out(permissionDecision="allow", updatedInput=new)

def ensure_dir(path):
    """Codex needs the working directory to exist in the hive."""
    if os.path.isdir(path):
        return
    with open(f"{hm.STATE}/nod.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        done = "/nod"
        for part in path.split("/")[2:]:
            if not os.path.isdir(f"{done}/{part}"):
                os.chmod(done, 0o755)
                os.mkdir(f"{done}/{part}", 0o555)
                os.chmod(done, 0o555)
            done += f"/{part}"

def get(path):
    r = json.loads(hm.call(hm.node_of(path), {"op": "get", "path": path}))
    if r["state"] == "dir":
        raise OSError(f"{path} is a directory")
    return base64.b64decode(r["data"]) if r["state"] == "file" else None

def put_local(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if data is not None:
        with open(path, "wb") as f:
            f.write(data)

def sha(data):
    return "absent" if data is None else hashlib.sha256(data).hexdigest()

def copies(paths, call):
    """Fetches the files into this call's own directory and returns it."""
    work = f"{WORK}/{re.sub(r'[^A-Za-z0-9_-]', '', call)}-{uuid.uuid4().hex[:8]}"
    os.makedirs(work)
    # No hook runs after a patch that Codex refuses, so the copies also end by time.
    subprocess.Popen(["sh", "-c", 'sleep 20; rm -rf "$0"', work], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for p in paths:
        data = get(p)
        put_local(f"{work}/base{p}", data)
        put_local(f"{work}/edit{p}", data)
    return work

def pre():
    if hm.fault():
        return
    d = json.load(sys.stdin)
    tool, inp, cwd = d["tool_name"], d["tool_input"], d["cwd"]
    hm.log(op="pre", tool=tool, cwd=cwd, input=inp)
    if tool == "Bash":
        cmd = inp["command"]
        try:
            node, where = hm.route(cmd, cwd)
        except hm.Refuse as e:
            return hm.deny(f"{e} Or set workdir to a directory under /nod/<node>." if "does not say" in str(e) else str(e))
        nonce = uuid.uuid4().hex
        open(f"{hm.STATE}/pass/{nonce}", "w").close()
        if hm.node_of(cwd):
            ensure_dir(cwd)
        if node:
            arg = shlex.quote(hm.b64({"node": node, "cwd": where, "cmd": cmd}))
            cmd = f"exec /opt/hm/hm.py run {arg} -"
        return allow(command=f"{cmd}\n# hm-pass={nonce}")
    if tool == "view_image":
        path = os.path.normpath(os.path.join(cwd, inp["path"]))
        if hm.node_of(path) is None:
            return
        if hm.VARIANT == "c":
            return hm.deny("images on nodes can't be viewed.")
        try:
            return allow(**{**inp, "path": f"{copies([path], d['tool_use_id'])}/edit{path}"})
        except (OSError, subprocess.TimeoutExpired) as e:
            return hm.deny(str(e))
    if tool != "apply_patch":
        return
    patch = inp["command"]
    full = lambda p: os.path.normpath(os.path.join(cwd, p))
    paths = sorted({full(m[2]) for m in FILE.finditer(patch) if hm.node_of(full(m[2]))})
    if not paths:
        return
    if any(hm.node_of(p) not in hm.NODES for p in paths):
        return hm.deny(f"unknown node. Nodes: {', '.join(hm.NODES)}.")
    if hm.VARIANT == "c":
        return hm.deny("apply_patch can't change files on nodes. Use the MCP tools of the server `nod` "
                       "(mcp__nod__edit, mcp__nod__write, mcp__nod__read).")
    try:
        work = copies(paths, d["tool_use_id"])
    except (OSError, subprocess.TimeoutExpired) as e:
        return hm.deny(f"nothing was changed: {e}")
    allow(command=FILE.sub(lambda m: m[1] + (f"{work}/edit{full(m[2])}" if hm.node_of(full(m[2])) else full(m[2])), patch))

def once(data, part):
    """Does part occur exactly once? bytes.count misses occurrences that overlap."""
    at = data.find(part)
    return at >= 0 and data.find(part, at + 1) < 0

def hunks(base, edited):
    """The change as (old, new) pairs. Each old text is whole lines with at least one unchanged
    line around it, and occurs once in base."""
    a, b = base.splitlines(True), edited.splitlines(True)
    top = 0
    while top < min(len(a), len(b)) and a[top] == b[top]:
        top += 1
    end = 0
    while end < min(len(a), len(b)) - top and a[-1 - end] == b[-1 - end]:
        end += 1
    ma, mb = a[top:len(a) - end], b[top:len(b) - end]
    if len(ma) + len(mb) > 3000:
        ops = [(0, len(ma), 0, len(mb))]
    else:
        ops = [o[1:] for o in difflib.SequenceMatcher(None, ma, mb, autojunk=False).get_opcodes() if o[0] != "equal"]
    out = []
    for i1, i2, j1, j2 in ops:
        i1, i2, j1, j2 = i1 + top, i2 + top, j1 + top, j2 + top
        while True:
            up, down = i1 > 0 and j1 > 0, i2 < len(a) and j2 < len(b)
            i1, j1, i2, j2 = i1 - up, j1 - up, i2 + down, j2 + down
            if out and i1 < out[-1][1]:  # runs into the previous one: make them one
                i1, _, j1, _ = out.pop()
            if once(base, b"".join(a[i1:i2])) or not (up or down):
                break
        out.append((i1, i2, j1, j2))
    return [(b"".join(a[i1:i2]), b"".join(b[j1:j2])) for i1, i2, j1, j2 in out]

def save(path, base, edited):
    """Brings one file on the node from base to edited. Returns True if others changed it too."""
    node, req, body = hm.node_of(path), {"path": path, "base": sha(base)}, b""
    if edited is None:
        req["op"] = "del"
    else:
        pairs = hunks(base, edited) if base else []
        if pairs and all(old for old, _ in pairs):
            req["op"], body = "hunks", json.dumps([[base64.b64encode(x).decode() for x in p] for p in pairs]).encode()
        else:
            req.update(op="put", sha=sha(edited))
            body = base64.b64encode(edited)
    r = json.loads(hm.call(node, req, body))
    if r["state"] != "ok":
        raise hm.Rejected("the file changed in the meantime" if r["state"] == "conflict" else r["state"])
    return r.get("before", sha(base)) != sha(base)

def post():
    d = json.load(sys.stdin)
    m = re.search(rf"{WORK}/([^/]+)/edit/nod/", d["tool_input"].get("command", ""))
    if d["tool_name"] != "apply_patch" or not m:
        return
    work = f"{WORK}/{m[1]}"
    read = lambda p: open(p, "rb").read() if os.path.isfile(p) else None
    jobs = []
    for kind in ("base", "edit"):
        for top, _, names in os.walk(f"{work}/{kind}"):
            jobs += [f"{top}/{n}"[len(f"{work}/{kind}"):] for n in names]
    jobs = [(p, read(f"{work}/base{p}"), read(f"{work}/edit{p}")) for p in sorted(set(jobs))]
    shutil.rmtree(work, ignore_errors=True)
    saved, failed, notes = [], [], []
    for p, base, edited in sorted(jobs, key=lambda j: j[2] is None):  # deletions last, so a move can't lose the file
        if base == edited:
            continue
        if edited is None and failed:
            failed.append(f"{p} was NOT deleted, because of the other failure")
            continue
        try:
            if save(p, base, edited):
                notes.append(p)
            saved.append(p)
        except hm.Rejected as e:
            failed.append(f"{p} was NOT saved: {e}")
        except Exception as e:
            failed.append(f"{p} may NOT be saved (no confirmation): {e}")
    hm.log(op="patched", saved=saved, failed=failed)
    if failed:
        print("HiveMind: " + "; ".join(failed) + "." + (f" Saved: {', '.join(saved)}." if saved else "") +
              " Read the files again before retrying.", file=sys.stderr)
        sys.exit(2)
    if notes:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext":
              f"HiveMind: the patch was saved. Also changed by others during this edit, and kept: {', '.join(notes)}."}}))

if __name__ == "__main__":
    {"pre": pre, "post": post}[sys.argv[1]]()

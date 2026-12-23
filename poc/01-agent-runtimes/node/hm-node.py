#!/usr/bin/env python3
"""Node side of the PoC: exec, get, put. Called over ssh with one base64 JSON argument."""
import base64, fcntl, hashlib, json, os, select, signal, subprocess, sys, tempfile, time

def log(**kw):
    with open("/var/log/hm-node.jsonl", "a") as f:
        f.write(json.dumps({"t": time.time(), **kw}) + "\n")

def sha(data):
    return hashlib.sha256(data).hexdigest()

def read(path):
    try:
        with open(path, "rb") as f:
            return f.read(), os.fstat(f.fileno())
    except FileNotFoundError:
        return None, None

def do_exec(r):
    """Runs a command in its own process group; everything dies with it or with the link."""
    cwdfile = f"/tmp/hm-cwd-{r['id']}"
    script = f"cd -- \"$HM_CWD\" || exit 1; trap 'rc=$?; pwd > {cwdfile}; exit $rc' EXIT; eval \"$HM_CMD\""
    log(op="exec", id=r["id"], cwd=r["cwd"], cmd=r["cmd"])
    p = subprocess.Popen(["bash", "-c", script], stdin=subprocess.DEVNULL, start_new_session=True,
                         env={**os.environ, "HM_CWD": r["cwd"], "HM_CMD": r["cmd"]})
    done = os.pidfd_open(p.pid)  # readable as soon as the command ends
    killed = False
    while p.poll() is None:
        # stdin is held open by the hive; end of file means the caller is gone
        if 0 in select.select([0, done], [], [])[0] and not os.read(0, 4096):
            killed = True
            break
    try:
        os.killpg(p.pid, signal.SIGKILL)  # also ends what the command left in the background
    except ProcessLookupError:
        pass
    rc = p.wait()
    log(op="exit", id=r["id"], rc=rc, killed=killed)
    return 128 - rc if rc < 0 else rc

def do_cwd(r):
    data, _ = read(f"/tmp/hm-cwd-{r['id']}")
    print((data or b"").decode().strip())

def do_get(r):
    if os.path.isdir(r["path"]):
        out = {"state": "dir"}
    else:
        data, st = read(r["path"])
        if data is None:
            out = {"state": "absent"}
        elif sha(data) == r.get("have"):
            out = {"state": "same", "sha": sha(data), "mtime": st.st_mtime}
        else:
            out = {"state": "file", "sha": sha(data), "mtime": st.st_mtime,
                   "data": base64.b64encode(data).decode()}
    out["context"] = context(r["path"])
    log(op="get", path=r["path"], state=out["state"])
    print(json.dumps(out))

class Changed(Exception):
    pass

def same(path, st):
    """Is the file still the one we read?"""
    try:
        now = os.stat(path)
    except FileNotFoundError:
        return st is None
    return st is not None and (now.st_ino, now.st_size, now.st_mtime_ns) == (st.st_ino, st.st_size, st.st_mtime_ns)

def alone(real):
    """One HiveMind write at a time per file. Other programs don't take part, hence `same`."""
    f = open(f"/tmp/hm-lock-{sha(real.encode())}", "w")
    fcntl.flock(f, fcntl.LOCK_EX)
    return f  # released when closed or when we exit

def save(real, data, st):
    """Replaces the file unless it changed since st. A short window remains: see tests/window.py."""
    os.makedirs(os.path.dirname(real), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(real))
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.chmod(tmp, st.st_mode & 0o7777 if st else 0o644)
    if not same(real, st):
        os.remove(tmp)
        raise Changed
    os.replace(tmp, real)

def context(path):
    """Instruction files the runtime looks for by itself, outside any hook, next to and above the file."""
    found, d = {}, os.path.dirname(path)
    while d.startswith("/nod/"):
        for name in ("CLAUDE.md", "CLAUDE.local.md", ".claude/CLAUDE.md", "AGENTS.md"):
            data, _ = read(f"{d}/{name}")
            if data is not None:
                found[f"{d}/{name}"] = base64.b64encode(data).decode()
        d = os.path.dirname(d)
    return found

def do_lines(r):
    """Variant c: only the requested lines leave the node."""
    if os.path.isdir(r["path"]):
        out = {"state": "dir"}
    else:
        data, _ = read(r["path"])
        if data is None:
            out = {"state": "absent"}
        else:
            lines = data.decode(errors="replace").split("\n")
            first = max(1, r["offset"])
            part = lines[first - 1:first - 1 + r["limit"]]
            out = {"state": "file", "sha": sha(data), "total": len(lines), "last": first - 1 + len(part),
                   "text": "\n".join(f"{first + i}\t{x}" for i, x in enumerate(part)), "context": context(r["path"])}
    log(op="lines", path=r["path"], state=out["state"])
    print(json.dumps(out))

def do_edit(r):
    """Variants c and d: the edit happens on the node, against the current content."""
    want = json.loads(sys.stdin.buffer.read())
    real = os.path.realpath(r["path"])
    lock = alone(real)
    out = {"state": "the file keeps changing"}
    for tries in range(1, 21):
        data, st = read(real)
        n = data.count(want["old"].encode()) if data is not None else 0
        if data is None:
            out = {"state": "the file does not exist"}
        elif n != 1 and not (n and want.get("all")):
            out = {"state": f"old_string occurs {n} times in the current file"}
        else:
            new = data.replace(want["old"].encode(), want["new"].encode())
            try:
                save(real, new, st)
            except Changed:
                continue  # apply it to the newer content instead
            out = {"state": "ok", "before": sha(data), "sha": sha(new)}
        break
    log(op="edit", path=r["path"], state=out["state"], tries=tries)
    print(json.dumps(out))

def once(data, part):
    """Does part occur exactly once? bytes.count misses occurrences that overlap."""
    at = data.find(part)
    return at >= 0 and data.find(part, at + 1) < 0

def do_hunks(r):
    """Codex, variant d: several replacements in one file, all or none, against the current content."""
    pairs = [[base64.b64decode(x) for x in p] for p in json.loads(sys.stdin.buffer.read())]
    real = os.path.realpath(r["path"])
    lock = alone(real)
    out = {"state": "the file keeps changing"}
    for _ in range(20):
        data, st = read(real)
        if data is None:
            out = {"state": "the file does not exist"}
        elif any(not once(data, old) for old, _ in pairs):
            out = {"state": "the lines to change, or those next to them, are different now"}
        else:
            spots = sorted((data.find(old), old, new) for old, new in pairs)
            if any(x[0] + len(x[1]) > y[0] for x, y in zip(spots, spots[1:])):
                out = {"state": "the changes overlap in the current file"}
            else:
                parts, at = [], 0
                for i, old, new in spots:
                    parts += [data[at:i], new]
                    at = i + len(old)
                new = b"".join(parts) + data[at:]
                try:
                    save(real, new, st)
                except Changed:
                    continue
                out = {"state": "ok", "before": sha(data), "sha": sha(new)}
        break
    log(op="hunks", path=r["path"], n=len(pairs), state=out["state"])
    print(json.dumps(out))

def do_del(r):
    real = os.path.join(os.path.realpath(os.path.dirname(r["path"])), os.path.basename(r["path"]))
    lock = alone(real)
    data, _ = read(real)
    ok = data is not None and sha(data) == r["base"]
    if ok:
        os.remove(real)
    log(op="del", path=r["path"], ok=ok)
    print(json.dumps({"state": "ok" if ok else "conflict"}))

def do_put(r):
    """Writes only if the file is still the version the hive started from."""
    data = base64.b64decode(sys.stdin.buffer.read())
    if sha(data) != r["sha"]:
        out = {"state": "truncated"}
    else:
        real = os.path.realpath(r["path"])
        lock = alone(real)
        old, st = read(real)
        if (sha(old) if old is not None else "absent") != r["base"]:
            out = {"state": "conflict"}
        else:
            try:
                save(real, data, st)
                out = {"state": "ok"}
            except Changed:
                out = {"state": "conflict"}
    log(op="put", path=r["path"], state=out["state"])
    print(json.dumps(out))

req = json.loads(base64.b64decode(sys.argv[1]))
sys.exit({"exec": do_exec, "cwd": do_cwd, "get": do_get, "put": do_put, "lines": do_lines, "edit": do_edit,
          "hunks": do_hunks, "del": do_del}[req["op"]](req) or 0)

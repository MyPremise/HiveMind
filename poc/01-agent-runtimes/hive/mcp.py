#!/usr/bin/env python3
"""Variant c: a small MCP server (stdio) with read, edit and write for /nod paths."""
import base64, hashlib, json, subprocess, sys, threading
sys.path.insert(0, "/opt/hm")
import hm

P = {"path": {"type": "string", "description": "absolute path, /nod/<node>/..."}}
S = {"type": "string"}
TOOLS = [
    {"name": "read", "description": "Read a text file on a node, with line numbers.",
     "inputSchema": {"type": "object", "required": ["path"], "properties": {**P, "offset": {"type": "integer"}, "limit": {"type": "integer"}}}},
    {"name": "edit", "description": "Replace old_string, which must occur exactly once, with new_string in a file on a node.",
     "inputSchema": {"type": "object", "required": ["path", "old_string", "new_string"], "properties": {**P, "old_string": S, "new_string": S}}},
    {"name": "write", "description": "Create or replace a file on a node. Read an existing file first.",
     "inputSchema": {"type": "object", "required": ["path", "content"], "properties": {**P, "content": S}}},
]
seen, shown = {}, set()  # version last read per path; instruction files already passed on
lock = threading.Lock()

class Fail(Exception):
    pass

def tool(name, a):
    path = a["path"]
    node = hm.node_of(path)
    if node not in hm.NODES:
        raise Fail(f"{path} is not on a known node")
    if name == "read":
        r = json.loads(hm.call(node, {"op": "lines", "path": path, "offset": a.get("offset", 1), "limit": a.get("limit", 2000)}))
        if r["state"] != "file":
            raise Fail(f"File does not exist: {path}" if r["state"] == "absent" else f"{path} is a directory")
        seen[path] = r["sha"]
        text = r["text"] + ("" if r["last"] >= r["total"] else f"\n(lines up to {r['last']} of {r['total']})")
        for p, data in r["context"].items():
            if p not in shown and p != path:
                shown.add(p)
                text += f"\n\nInstructions from {p}:\n{base64.b64decode(data).decode(errors='replace')}"
        return text
    if name == "edit":
        body = json.dumps({"old": a["old_string"], "new": a["new_string"]}).encode()
        r = json.loads(hm.call(node, {"op": "edit", "path": path}, body))
        if r["state"] != "ok":
            raise Fail(f"Not saved: {r['state']}. Read the file again.")
        changed = path in seen and seen[path] != r["before"]
        seen[path] = r["sha"]
        return "Saved." + (" The file also has other changes made since you read it." if changed else "")
    data = a["content"].encode()
    sha = hashlib.sha256(data).hexdigest()
    r = json.loads(hm.call(node, {"op": "put", "path": path, "base": seen.get(path, "absent"), "sha": sha}, base64.b64encode(data)))
    if r["state"] != "ok":
        raise Fail("Not saved: the file exists and was not read, or changed since you read it. Read it first."
                   if r["state"] == "conflict" else f"Not saved: {r['state']}")
    seen[path] = sha
    return "Saved."

def answer(m):
    kind, a = m["method"], m.get("params", {})
    if kind == "initialize":
        res = {"protocolVersion": a.get("protocolVersion"), "capabilities": {"tools": {}}, "serverInfo": {"name": "nod", "version": "0"}}
    elif kind == "tools/list":
        res = {"tools": TOOLS}
    elif kind == "tools/call":
        try:
            text, err = tool(a["name"], a.get("arguments", {})), False
        except Fail as e:
            text, err = str(e), True
        except (OSError, subprocess.TimeoutExpired) as e:
            text, err = f"{hm.node_of(a['arguments']['path'])} is unreachable" + (
                "" if a["name"] == "read" else "; this change may NOT be saved (no confirmation)") + f": {e}", True
        res = {"content": [{"type": "text", "text": text}], "isError": err}
    else:
        res = {}
    with lock:
        print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": res}), flush=True)

if __name__ == "__main__":
    for line in sys.stdin:
        msg = json.loads(line)
        if "id" in msg and "method" in msg:
            threading.Thread(target=answer, args=(msg,)).start()

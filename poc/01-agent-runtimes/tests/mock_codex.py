"""A stand-in for the model API that Codex uses (Responses API). Replays fixed steps, like mock_api.py.
A step is ("sh", {...}), ("patch", text), ("mcp", tool, {...}), ("js", code) or a callable returning one."""
import json, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SCRIPTS, FINAL, REQUESTS, TIMES = {}, {}, [], []
CODE_MODEL, DIRECT_MODEL = "gpt-6.3-astra", "gpt-5.5"  # tools called from JavaScript / one by one

def call(step):
    kind = step[0]
    if kind == "sh":
        return "exec_command", step[1]
    if kind == "patch":
        return "apply_patch", step[1]
    if kind == "img":
        return "view_image", {"path": step[1]}
    return f"mcp__nod__{step[1]}", step[2]

def item(step, model, n):
    if model == DIRECT_MODEL:
        if step[0] == "mcp":  # MCP tools are deferred; a real model finds them with tool_search first
            return {"type": "function_call", "call_id": f"call_{n}", "namespace": "mcp__nod", "name": step[1], "arguments": json.dumps(step[2])}
        name, arg = call(step)
        base = {"call_id": f"call_{n}", "name": name}
        return {**base, "type": "custom_tool_call", "input": arg} if isinstance(arg, str) else {**base, "type": "function_call", "arguments": json.dumps(arg)}
    if step[0] == "js":
        code = step[1]
    else:
        name, arg = call(step)
        code = f"try {{ const r = await tools.{name}({json.dumps(arg)}); text(r) }} catch (e) {{ text('TOOL-ERROR ' + e) }}"
    return {"type": "custom_tool_call", "call_id": f"call_{n}", "name": "exec", "input": code}

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def reply(self, body, kind="application/json"):
        self.send_response(200)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.reply(b'{"models":[],"data":[]}')

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
        at = time.perf_counter()
        said = json.dumps([i for i in body.get("input", []) if i.get("role") == "user"])
        out = {"type": "message", "role": "assistant", "id": "m", "content": [{"type": "output_text", "text": "done"}]}
        hits = [k for k in SCRIPTS if f"run {k}." in said or k in FINAL and k in said]
        if hits:
            REQUESTS.append((hits[0], body))
            done = sum(i.get("type") in ("function_call", "custom_tool_call") for i in body["input"])
            if done < len(SCRIPTS[hits[0]]):
                step = SCRIPTS[hits[0]][done]
                out = item(step() if callable(step) else step, body["model"], done)
            else:
                out["content"][0]["text"] = FINAL.get(hits[0], "done")
        events = [{"type": "response.created", "response": {"id": "r"}},
                  {"type": "response.output_item.done", "output_index": 0, "item": out},
                  {"type": "response.completed", "response": {"id": "r", "usage": {
                      "input_tokens": 1, "input_tokens_details": None, "output_tokens": 1, "output_tokens_details": None, "total_tokens": 2}}}]
        if hits:
            TIMES.append((hits[0], at, time.perf_counter()))
        self.reply("".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode(), "text/event-stream")

def serve():
    s = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s.server_address[1]

"""A stand-in for the model API. It replays a fixed list of tool calls, so the real
agent runtime can be tested without a login, tokens or model randomness."""
import json, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SCRIPTS = {}   # marker in the first user message -> list of steps (tool, input) or callable
FINAL = {}     # marker -> last message, instead of "done"
REQUESTS = []  # every request body
TIMES = []     # (request arrived, reply sent), same order as REQUESTS

def text_of(content):
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") if b.get("type") == "text" else text_of(b.get("content") or "") for b in content)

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
        self.reply(b'{"data":[],"has_more":false}')

    do_HEAD = do_GET

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
        if "count_tokens" in self.path:
            return self.reply(b'{"input_tokens":10}')
        REQUESTS.append(body)
        TIMES.append([time.perf_counter(), None])
        me = len(TIMES) - 1
        msgs = body.get("messages", [])
        first = "".join(text_of(m["content"]) for m in msgs if m["role"] == "user")
        done = sum(b.get("type") == "tool_use" for m in msgs if m["role"] == "assistant"
                   and isinstance(m["content"], list) for b in m["content"])
        # the marker that appears first decides, so a subagent follows its own script
        hits = sorted((first.index(k), -len(k), k) for k in SCRIPTS if k in first)
        block = {"type": "text", "text": "done"}
        if hits and body.get("tools"):
            steps = SCRIPTS[hits[0][2]]
            if done < len(steps):
                step = steps[done]
                name, inp = step() if callable(step) else step
                block = {"type": "tool_use", "id": f"toolu_{len(REQUESTS):06}", "name": name, "input": inp}
            else:
                block["text"] = FINAL.get(hits[0][2], "done")
        self.send(body, block)
        TIMES[me][1] = time.perf_counter()

    def send(self, body, block):
        stop = "tool_use" if block["type"] == "tool_use" else "end_turn"
        msg = {"id": f"msg_{len(REQUESTS)}", "type": "message", "role": "assistant", "model": body.get("model"),
               "stop_reason": None, "stop_sequence": None, "content": [],
               "usage": {"input_tokens": 10, "output_tokens": 1}}
        if not body.get("stream"):
            return self.reply(json.dumps({**msg, "content": [block], "stop_reason": stop}).encode())
        if stop == "tool_use":
            start, delta = {**block, "input": {}}, {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
        else:
            start, delta = {"type": "text", "text": ""}, {"type": "text_delta", "text": block["text"]}
        events = [("message_start", {"message": msg}),
                  ("content_block_start", {"index": 0, "content_block": start}),
                  ("content_block_delta", {"index": 0, "delta": delta}),
                  ("content_block_stop", {"index": 0}),
                  ("message_delta", {"delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 5}}),
                  ("message_stop", {})]
        self.reply("".join(f"event: {n}\ndata: {json.dumps({'type': n, **d})}\n\n" for n, d in events).encode(),
                   "text/event-stream")

def serve():
    s = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s.server_address[1]

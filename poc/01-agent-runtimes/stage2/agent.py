#!/usr/bin/env python3
"""Runs one agent on one task inside the hive and prints one JSON line about it.
agent.py <claude|codex> <c|d> <task> <run name> <model or -> [good|none|badN]. The last argument replaces the model by a script."""
import json, os, re, shutil, subprocess, sys, tempfile, time
sys.path[:0] = [os.path.dirname(__file__), "/tests"]
import tasks

runtime, variant, task, name, model = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4], sys.argv[5]
script = sys.argv[6] if len(sys.argv) > 6 else None
LIMIT = 60 if script else 600
prompt, out = tasks.PROMPTS[task], f"/results/stage2/{name}"
os.makedirs(os.path.dirname(out), exist_ok=True)
home = tempfile.mkdtemp(prefix="s2-", dir="/home/dev") if script else f"/home/dev/login/{runtime}"
os.makedirs(home, exist_ok=True)
env = {**os.environ, "CLAUDE_CONFIG_DIR" if runtime == "claude" else "CODEX_HOME": home, "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}
with open(f"{home}/{'CLAUDE' if runtime == 'claude' else 'AGENTS'}.md", "w") as f:
    f.write(tasks.intro(runtime, variant))

def step(s):
    """A scripted step, in the tools this variant offers."""
    if s[0] == "sh":
        return ("Bash", {"command": f"cd -- /nod/{s[1]}/srv && {s[2]}", "description": "x"}) if runtime == "claude" else ("sh", {"cmd": s[2], "workdir": f"/nod/{s[1]}/srv"})
    if variant == "c":
        args = {"read": ("path",), "edit": ("path", "old_string", "new_string"), "write": ("path", "content")}[s[0]]
        call = dict(zip(args, s[1:]))
        return (f"mcp__nod__{s[0]}", call) if runtime == "claude" else ("mcp", s[0], call)
    if runtime == "claude":
        args = {"read": ("file_path",), "edit": ("file_path", "old_string", "new_string"), "write": ("file_path", "content")}[s[0]]
        return s[0].title(), dict(zip(args, s[1:]))
    if s[0] == "read":
        return "sh", {"cmd": f"cat {s[1]}"}
    if s[0] == "write":
        body = f"*** Add File: {s[1]}\n" + "".join(f"+{x}\n" for x in s[2].splitlines())
    else:
        body = f"*** Update File: {s[1]}\n@@\n" + "".join(f"-{x}\n" for x in s[2].split("\n")) + "".join(f"+{x}\n" for x in s[3].split("\n"))
    return "patch", f"*** Begin Patch\n{body}*** End Patch\n"

if script:
    todo, final = tasks.GOOD[task] if script == "good" else ([], "I did nothing.") if script == "none" else tasks.BAD[task][int(script[3:])]
    if runtime == "claude":
        import mock_api as mock
    else:
        import mock_codex as mock
    key = prompt[:40]
    mock.SCRIPTS[key], mock.FINAL[key] = [step(s) for s in todo], final
    url = f"http://127.0.0.1:{mock.serve()}"
    env.update(ANTHROPIC_BASE_URL=url, ANTHROPIC_API_KEY="dummy-local-mock")

if runtime == "claude":
    cmd = ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose", "--no-session-persistence",
           "--allowedTools", "Bash,Read,Edit,Write,mcp__nod"] + (["--model", model] if model != "-" else [])
else:
    conf = 'approval_policy = "never"\nsandbox_mode = "danger-full-access"\n[analytics]\nenabled = false\n'
    if script:
        conf = f'model_provider = "mock"\n{conf}[model_providers.mock]\nname = "mock"\nbase_url = "{url}/v1"\nwire_api = "responses"\n'
    with open(f"{home}/config.toml", "w") as f:
        f.write(conf)
    cmd = ["codex", "exec", "--json", "--ephemeral", "--skip-git-repo-check"] + (["-m", model] if model != "-" else []) + [prompt]

def count(way):
    return int(open(f"/sys/class/net/eth0/statistics/{way}_bytes").read())

def stray():
    return {f"{d}/{n}" for d, _, names in os.walk("/nod") for n in names}

there = stray()
log = "/var/lib/hm/hive.jsonl"
at = os.path.getsize(log) if os.path.exists(log) else 0
rx, tx, began = count("rx"), count("tx"), time.time()
with open(f"{out}.jsonl", "w") as f:
    try:
        rc = subprocess.run(["timeout", "-k", "5", str(LIMIT), *cmd], cwd="/nod", env=env, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.PIPE, text=True)
    finally:
        seconds = time.time() - began
r = {"exit": rc.returncode, "seconds": round(seconds, 1), "rx": count("rx") - rx, "tx": count("tx") - tx, "stderr": rc.stderr[-300:],
     "timed_out": rc.returncode in (124, 137), "tools": {}, "final": "", "tokens": {}, "error": ""}
for line in open(f"{out}.jsonl"):
    try:
        m = json.loads(line)
    except ValueError:
        continue
    use = None
    if runtime == "claude":
        if m.get("type") == "system" and m.get("subtype") == "init":
            r["model"] = m.get("model")
        if m.get("type") == "assistant":
            for b in m["message"]["content"]:
                if b.get("type") == "tool_use":
                    r["tools"][b["name"]] = r["tools"].get(b["name"], 0) + 1
        if m.get("type") == "rate_limit_event":
            r["limits"] = {k: w.get("utilization") for k, w in m["rate_limit_info"].get("unifiedWindows", {}).items()}
        if m.get("type") == "result":
            r.update(final=m.get("result") or "", tokens=m.get("usage", {}), cost=m.get("total_cost_usd"), turns=m.get("num_turns"),
                     error=(m.get("result") or m.get("subtype") or "error")[:300] if m.get("is_error") else "")
    else:
        i = m.get("item", {})
        if m.get("type") == "item.completed":
            kind = i.get("type")
            if kind == "agent_message":
                r["final"] = i.get("text", "")
            elif kind not in ("reasoning", "error"):  # looking up a deferred tool counts as a step too
                k = f"mcp__{i.get('server')}__{i.get('tool')}" if kind == "mcp_tool_call" else kind
                r["tools"][k] = r["tools"].get(k, 0) + 1
        if m.get("type") == "turn.completed":
            r["tokens"] = m.get("usage", {})
        if m.get("type") in ("turn.failed", "error"):
            r["error"] = json.dumps(m)[:300]
r["steps"] = sum(r["tools"].values())
# From the hooks' own log: what was refused, and what went wrong while saving
r["refused"], r["save_failed"], r["hook_calls"] = [], 0, {}
if os.path.exists(log):
    with open(log) as f:
        f.seek(at)
        for x in map(json.loads, f):
            if x["op"] == "refuse":
                r["refused"].append(x["reason"][:120])
            elif x["op"] == "pre":
                r["hook_calls"][x["tool"]] = r["hook_calls"].get(x["tool"], 0) + 1
            r["save_failed"] += x["op"] == "push-failed" or bool(x.get("failed"))
# A file under /nod in the hive means that something was saved in the wrong place
r["stray"] = sorted(stray() - there)
if script:
    shutil.rmtree(home, ignore_errors=True)
print(json.dumps(r))

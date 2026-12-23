# PoC 1 environment

Throwaway code for [PoC 1 — Agent runtimes](../../docs/poc/01-agent-runtimes.md). Not HiveMind code.

| Container | Contents |
|---|---|
| `hive` | Claude Code and Codex (pinned versions), managed hooks, `hm.py` (routing, remote exec, shadow files), `mcp.py` (variant c) |
| `vm1`, `vm2` | sshd, `hm-node`, a sample project, configs and logs |

No ports are published. SSH keys are generated inside the containers. Only `tests/` (read-only) and `results/` are shared with the host.

## Use

```bash
. ./env.sh b                     # variant: a = mount, b = shadow files, c = MCP tools, d = b with edits applied on the node
docker compose up -d --build     # HM_DELAY_MS=40 in front adds a 40 ms round trip
bash run-stage1.sh b             # about a minute; details in results/b
bash run-perf.sh                 # shell step times (variant b), about two minutes
bash run-perf-files.sh           # file step times; all variants must be up
bash run-busy.sh                 # lost writes at 0 and 40 ms, all variants at once, about two minutes
bash run-codex.sh cx-d           # Stage 1 with Codex (also cx-c); start it first with `. ./env.sh cx-d`
bash run-codex-40ms.sh           # Codex: lost writes and step times at 40 ms
docker compose down              # add -v to delete the login and keys as well
```

Stage 1 runs the real Claude Code against `tests/mock_api.py`, which replays fixed tool calls. It needs no login and uses no tokens.

To use a real model, sign in yourself. The login stays in the `claude-state` volume:

```bash
docker compose exec hive claude
```

## How it works

- **Shell:** the pre-hook picks a node and rewrites the command to `. /opt/hm/enter.sh <request>`, which runs it over SSH and then moves the agent's shell to the directory where the command ended.
- **Checks:** a command that doesn't say where to run is refused by the hook; a command without the hook's one-time pass is refused by `gate.sh`.
- **Files:** the pre-hook copies the named file from the node to the same `/nod/...` path in the hive; the post-hook writes an edit back only if the node's file is still the version that was copied. The copy is removed after each operation. Variant d sends the change instead of the file, and allows one operation at a time per file.
- **Paths:** each node has `/nod/<itself>` linked to `/`, so nothing is translated. This works for Linux nodes only.

Each variant is its own Compose project with its own nodes and network, so all of them can run at once.

- **Codex:** `codex.py` holds its hooks, `gate-env.sh` its second check, `tests/mock_codex.py` its scripted model API.

## Stage 2

Real models. `stage2/` holds the tasks, their hidden checks and the scripts that test the checks.

```bash
python stage2.py up              # four hives with their nodes, 40 ms round trip, about three minutes
python stage2.py selftest        # no model: right and wrong solutions, scripted, about three minutes
python stage2.py run claude --model claude-sonnet-5-6 --max 1   # one run, to see what it uses
python stage2.py run claude --model claude-sonnet-5-6           # the rest; can be stopped and started again
python stage2.py report
python stage2.py down            # `logout` also deletes the login
```

Sign in yourself, once per runtime. The login lives in the volume `hm-poc1-login`, shared by the four hives:

```bash
docker exec -it -e CLAUDE_CONFIG_DIR=/home/dev/login/claude hm-poc1-d-hive-1 claude auth login
docker exec -it -e CODEX_HOME=/home/dev/login/codex hm-poc1-cx-d-hive-1 codex login --device-auth
```

The agent under test can read this login and has internet access, as on any PC it runs on.

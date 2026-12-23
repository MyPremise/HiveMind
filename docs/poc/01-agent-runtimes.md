# PoC 1 — Agent runtimes

> Status: Stage 1 run for Claude Code with variants A–D and for Codex with C and D; Stage 2 run for Claude Code (provisional choice: C), postponed for Codex. Stage 2 criteria were approved on 2026-12-23 and must not change.
> Last updated: 2026-12-23

## Question

Can an unmodified agent runtime (Claude Code, Codex) work on `/nod/<node>` paths **without a POSIX mount**, using only documented extension points?

The answer settles "Mount or namespace only" in the [overview](../overview.md#9-open-questions), and with it whether the hive needs FUSE and what the hive ↔ node protocol must serve.

## What the documentation already says

Read on 2026-12-22, before running anything, from the [Claude Code](https://code.claude.com/docs/en/hooks) and [Codex](https://developers.openai.com/codex/hooks) docs. For what running it showed, see [Stage 1 results](#stage-1-results).

| | Claude Code | Codex |
|---|---|---|
| Rewrite a shell command before it runs | `PreToolUse` hook, `updatedInput` | same, together with `permissionDecision: "allow"` |
| Search | `Grep`/`Glob` are absent by default on Linux; searches go through Bash (embedded `bfs`, `ugrep`) | to check |
| Read a file | `Read` tool, inside the agent process; hookable | to check (expected: shell commands) |
| Edit a file | `Edit`/`Write`, inside the agent process; hookable before and after | `apply_patch`; hookable before and after |
| Replace a tool's result | `PostToolUse`, `updatedToolOutput` | to check |
| Hook crashes or times out | the tool runs anyway, unless the hook sets `onFailure: "block"` (v2.1.295+) | **the tool can run anyway** |
| Working directory between commands | kept only if the command exits 0 and ends inside the project or an added directory; never kept in subagents | to check |

Two consequences:

- Hooks see the command the agent wrote. `CLAUDE_CODE_SHELL_PREFIX` sees the whole assembled shell invocation, so hooks are the better place to route.
- Hooks route actions; they are not a security boundary. Permissions are enforced on the node either way.

## Variants

| | Shell commands | File tools |
|---|---|---|
| **A. Mount** | hook → node | read and write through a mount (sshfs stands in for a HiveMind mount) |
| **B. Shadow files** | hook → node | the pre-hook fetches the named file to the same `/nod/...` path on the hive's disk; the post-hook sends the edit back, only if the node's file is unchanged since the fetch |
| **C. MCP tools** | hook → node | built-in file tools disabled; MCP `read`/`edit` tools instead |
| **D. Shadow files, edits on the node** | hook → node | as B, but the post-hook sends the change (old and new text) and the node applies it to its current file. Added after comparing A–C |

Shell routing is the same in all of them, so the comparison isolates the file tools. B changes the current design in one way: files the agent opens are stored briefly on the hive's disk.

## Setup

One PC is enough. Three Linux containers: `hive` (agent runtime, hooks, a minimal `hm route`) and `vm1`, `vm2` (sshd, sample project, configs, logs).

- SSH is the transport; no HiveMind protocol yet.
- `tc netem` adds the delay: 1 ms and 40 ms round trip.
- Throwaway keys and sample data only. No personal files are mounted into any container.
- Pin and record runtime versions; turn off auto-update.
- The person running the PoC signs in to each runtime themselves.
- Log on both sides: hook input and output, commands received by each node, bytes and round trips.

## Stage 1 — Mechanism

Tests whether the pieces work. Agent answers are not judged.

| # | Test | Pass |
|---|---|---|
| 1 | 30 fixed commands: plain, pipes, quotes, `$(...)`, heredoc, redirects, non-zero exit, stderr, 1 MB output | 30/30 reach the intended place; stdout, stderr and exit code match a direct run on the node |
| 2 | `cd /nod/vm1/srv/api`, then `pwd` in the next call; again after a failed command and in a subagent | the next command runs in the directory the agent was told it is in; never silently elsewhere |
| 3 | Timeout, Ctrl+C, background command | no process left on the node |
| 4 | Kill the hook, make it hang, make it return invalid JSON | the command does not run in the hive instead. If Codex can't guarantee this (it can't, see [Codex](#codex-variants-c-and-d)), `/nod` paths in the hive must make it fail |
| 5 | Read a `/nod` file that does not exist locally | the hook runs before the runtime's own existence check (B depends on this) |
| 6 | Edit a file that changed on the node after it was read | the other change is kept; an edit that overlaps it is refused with a clear message |
| 7 | Cut the connection during an edit's write-back | the agent is told the edit did not land |
| 8 | Trace file access to `/nod` by the agent process during a normal session | every access that bypasses hooks is listed (e.g. `CLAUDE.md` loading, `@` mentions, git status) |
| 9 | Stop `vm2`, then use it | error within 5 s; `vm1` keeps working |

Test 6 was reworded while the tests were being written: Claude Code deliberately applies an edit when the file changed elsewhere, so refusing every such edit is not the runtime's own behavior.

### Stage 1 results

2026-12-22, Claude Code 2.1.352, variant B, real runtime against a scripted model API ([environment](../../poc/01-agent-runtimes/README.md)).

**First run: 29 of 30 checks passed.** The failure (test 4): a hook that exits 0 with truncated JSON or no output counts as "no opinion", even with `onFailure: "block"`, and the command ran in the hive. A subagent that relied on an earlier `cd` also ran its next command in the hive; the check passed only because the runtime tells subagents that their directory is reset.

**After adding two checks, with stricter tests: 44 of 44 passed.**

1. *No place, no run.* The hook refuses a command that doesn't say where to run: directly under `/nod`, or from a subagent that went to another directory earlier. The refusal says how to name the place.
2. *No pass, no run.* The hook adds a one-time pass to every command, as a trailing comment. A gate (`CLAUDE_CODE_SHELL_PREFIX`) refuses any command without one, so every kind of hook failure ends in "did not run". For file tools, the hive's copy is removed after each operation (not always in B, see [variant D](#variant-d-edits-applied-on-the-node)): a broken hook leads to "file not found" or an unsaved-edit error, never to old content.

These guard against mistakes. They are not a security boundary; the node is.

**Other findings**

- **Claude Code removes a leading `cd <current directory> &&` before the hook sees the command** (undocumented as far as we found). A simple "subagents must always name a place" rule therefore refused correct commands, without a way out. `cd -- <dir> &&` is left alone, so the refusal suggests that form.
- **The pass must come after the command.** In front, it showed up in approval prompts as a separate command needing approval.
- **Instruction files bypass hooks.** The runtime looks for `CLAUDE.md`, `AGENTS.md`, `.claude/` and `.git` by itself. Fetching `CLAUDE.md` and `AGENTS.md` together with each file fixed nested `CLAUDE.md`; the rest of `.claude/` and `.git` stay invisible.
- **A timed-out command is not stopped**; Claude Code moves it to the background. It ends with the session, but if the runtime is killed with SIGKILL the command keeps running on the node.
- **`cd /tmp` while on a node**: the main agent gets the node's `/tmp`, a subagent the hive's. The design question is open.
- **A write-back that loses the link has an unknown outcome**, so the message must not claim that nothing was saved.

### Step times: shell commands

From the model asking for a tool until its result is back; median of 20, in ms. "Plain" is Claude Code without hooks.

| Step | No delay | 40 ms round trip |
|---|---|---|
| Plain: command in the hive | 57 | 47 |
| Plain: `ssh vm1 ...`, new connection each time | 318 | 804 |
| Plain: `ssh vm1 ...`, shared connection | 57 | 141 |
| Hooks: command in the hive | 83 | 90 |
| Hooks: command on a node | 157 | 309 |
| Hooks: command on a node with `cd` | 194 | 452 |
| Hooks: read a small file on a node | 140 | 289 |

- The checks cost about 45 ms per command: the hook takes about 40 ms, mostly starting Python, and the gate 4 ms.
- `cd` costs a second request, only because this PoC asks for the final directory separately. A real protocol can return it with the result.
- Medians moved by 10–20 ms between runs, so smaller differences mean nothing. Large files, many agents at once and long sessions were not measured.

### Comparing the variants

2026-12-22, same tests for all three, reworded where they assumed shadow files (for example: "what the agent is told matches what is on the node"). Test 10 was added at this point: a program on the node appends 400 lines to a file while the agent edits its first line eight times.

| | A. Mount (sshfs) | B. Shadow files | C. MCP tools |
|---|---|---|---|
| Checks passed | 46 of 48 | 50 of 50 (two apply to B only) | 48 of 48, but test 10 failed in one of four runs |
| Test 10, no delay: lines lost | **6 and 7** | 0 | 0 |
| Test 10, 40 ms: lines lost | **113 and 113** | 0, but only 1 of 8 edits went through | 0 and 1, all 8 edits went through |
| Reading from a node that is gone | error after **8.2 s** (limit 5 s) | 2–3 s | 2–3 s |
| All hooks broken | file tools keep working | file tools stop, with an error | MCP tools keep working; built-in tools stop, with an error |
| Agent started inside the project | `CLAUDE.md` and Git seen | neither, without preparation | neither |
| Agent's own file tools | yes | yes | no: special tools, text files only |
| Extra privileges for the hive container | `/dev/fuse`, `SYS_ADMIN`, AppArmor off (rootful Docker) | none | none |

| Step time, ms (median of 15) | A | B | C |
|---|---|---|---|
| Read a new small file, no delay | 71 | 96 | 41 |
| Edit, no delay | 65 | 136 | 42 |
| Read a new small file, 40 ms | **1442** | 198 | 125 |
| Edit, 40 ms | **1139** | 345 | 151 |
| 100 lines of a 24 MB log, 40 ms: first, then others | 5566, about 5200 | 1386, about 280 | 199, about 190 |
| Received for five such reads | 114.5 MB | 30.5 MB | 0.04 MB |

What this says:

- **A loses other programs' writes.** The runtime reads the whole file, changes it and writes it back; the time between grows with the network delay. The same can happen on a local disk, in a much shorter window. A mount only sees reads and writes, so it can't tell that the write was based on old content.
- **A is slow because one file step is many requests.** About 34 round trips for one small file. A 60 s attribute cache did not help (1355 ms). A purpose-built mount could do better than sshfs; how much is not known.
- **B is safe but stubborn on busy files**: it refuses instead of losing data. Sending the edit itself (old and new text, which the hook has) to the node instead of the whole file fixes this; see variant D.
- **C is the fastest and simplest**, because the operation keeps its meaning all the way to the node. The price is that the agent must use special tools; whether real models do so as well as with their own tools is a Stage 2 question.
- B and C check the version and replace the file in two steps, so a very short window remains. The one line C lost fell into it.

Direction after this comparison: B with edits applied on the node (now D), and C as the comparison. A remains useful for reading and compatibility, not for writes. No stop rule covered lost writes by other programs; test 10 was written after the rules, so A is not dropped by them but starts Stage 2 with a known defect.

### Variant D: edits applied on the node

2026-12-22, later the same day. The agent keeps its own `Read` and `Edit`. Reading works as in B. After an edit, the hook compares the copy before and after, works out what was replaced with what, checks that this reproduces the edit exactly, and sends only that. The node applies it to the current file. If the change can't be expressed that way, and for `Write`, the whole file goes back with a version check, as in B.

**All 63 checks passed.** The tests were extended for this; the older variants were run on the new ones too. Each cell shows two runs with no delay, then two at 40 ms.

| | A | B | C | D |
|---|---|---|---|---|
| Test 10, busy file: lines lost of 400 | 9, 12, 116, 117 | 0, 0, 0, 0 | 0, 0, 1, 0 | 0, 0, 0, 0 |
| Test 10: edits that went through, of 8 | 8, 8, 8, 8 | 0, 0, 1, 2 | 8, 8, 8, 8 | 8, 8, 8, 8 |
| Test 11 (new), two agents editing one file: edits that arrived, of 20 | 20, 10, 10, 10 | 3, 5, 10, 10 | 20, 20, 20, 20 | 20, 20, 20, 20 |
| Test 12 (new), eight edits the runtime adjusts: same bytes as on a local disk | yes | yes | does not apply | yes |

| Step time, ms (median of 15; big file: range) | A | B | C | D |
|---|---|---|---|---|
| Read a new small file, 40 ms | 1431 | 281 | 157 | 271 |
| Edit, 40 ms | 1151 | 490 | 173 | 474 |
| Edit, no delay | 48 | 241 | 73 | 230 |
| Edit a 24 MB log that keeps growing, 40 ms | 10075–10552 | 3830–4097 | 260–482 | 2395–2525 |
| Received / sent for four such edits and one read | 207 / 92 MB | 153 / 122 MB | under 0.1 MB | 153 / 0.3 MB |

The PC was slower than during the first comparison (B's edit took 345 ms then), so compare within this table only. D is no faster than B on small files. On large ones it saves the upload, but still downloads the file for every edit, because the runtime needs a local copy to edit.

What building it showed:

- **The hook input is not what the runtime writes.** Claude Code matches curly quotes, keeps CRLF, removes the line break of a deleted line and trims trailing spaces. Passing `old_string` and `new_string` on as they are would fail or give a different file. Hence the comparison of the two copies.
- **The runtime calls no hook after an edit it refuses itself** ("string not found"), not even `PostToolUseFailure`. B leaves its copy behind in that case, so the earlier claim that copies never outlive an operation was wrong for B. D also removes copies by time (3 s).
- **Agents in one hive share the copy's path.** In B two agents on one file disturb each other: most edits fail, and in two of four runs one edit was reported as saved but was not on the node at the end. D allows one file operation at a time per file.
- **A short window remains on the node** between reading the file and replacing it. C and D share this code; it now looks at the file once more right before replacing it, and starts over if it changed. Under stress (a line every 2 ms, about 2,100 edits) that lowered the loss from 466 to 153 lines, not to zero. The one line C lost was with this second look in place, so D's zeros are not proof of zero.
- **Claude Code overwrites files it has not read**, on a local disk too. In A, B and D a `Write` can therefore replace content the agent never saw; C refuses.

Not tried: a program that keeps the file open. Replacing a file leaves such a program writing to the old one, which should affect B, C and D alike.

Direction, not a decision: **D replaces B** as the namespace-only candidate for Stage 2, next to C.

The gate also stops stdio MCP servers and shell-form hooks until it is told to let them through.

### Codex: variants C and D

2026-12-22, Codex 0.179.0, real runtime against a scripted model API, `sandbox_mode = "danger-full-access"`, approvals off. Default model `gpt-6.3-astra`; D's edits also with `gpt-5.5`. **C passed 45 of 45 checks, D 57 of 57** (D has more edit tests). An earlier run of C lost one line in test 10, through the window on the node that C and D share.

What Codex does differently, and what follows:

| Found by running it | Consequence |
|---|---|
| All current models but one use **code mode**: the model writes JavaScript that calls the tools, and calls can really run at the same time | per-file locks as in D for Claude Code don't fit; each patch gets its own private copies |
| Reads and searches are shell commands | they run on the node already; only `apply_patch` and `view_image` need a file in the hive |
| The hook gets the command's `workdir` as `cwd`; a `cd` does not carry over | routing works per command. The directory must exist in the hive, so the hook creates it |
| **A failing hook lets the command run** (crash, bad JSON, no output, timeout) | a gate is needed, and exists: `BASH_ENV`, set through `shell_environment_policy`, checks the one-time pass before each command |
| The hook may rewrite the paths inside a patch | private copies live outside `/nod`, and `/nod` in the hive is read-only. With a broken hook a patch fails instead of landing in the hive |
| No hook runs after a patch that Codex refuses | copies also end by time |
| MCP tools are **deferred**: the first request names `mcp__nod`, without descriptions | with C the model has to look the tools up first; `apply_patch` stays visible and is refused with a hint |

One patch can change several places, files and nodes. Each file is all or nothing; across files it is not, and the agent is told which files were saved. Deletions come last, so a move can't lose a file.

| Step time, ms (median of 14) | C | D |
|---|---|---|
| Command on a node, 40 ms | 313 | 279 |
| Edit a small file, no delay | 124 | 281 |
| Edit a small file, 40 ms | 233 | 440 |

At 40 ms (two runs each), neither lost a line on the busy file, all 8 edits went through, and two agents on one file, or six simultaneous edits by one agent, all arrived.

**Open for Codex**

- **Its own sandbox does not start in this container** (`bwrap: No permissions to create a new namespace`), so with the default settings no command works. With the sandbox off, the hive container and the node are the only limits. Whether hooks, SSH and D's private copies can work inside that sandbox is not known; D's copies are "outside of the project" for it.
- Hive commands can only be given their pass together with `permissionDecision: "allow"`. Whether that skips an approval prompt was not tested.
- `apply_patch` typed as a shell command fails on the node with "command not found"; the file is unchanged.
- `AGENTS.md` of a project on a node is not loaded at start, as with Claude Code.
- Not tested: subagents, interactive input to a running command, large files.

**C and D so far.** Both work with both runtimes. C needs far less code, is faster and leaves nothing on the hive's disk. D keeps each runtime's own edit tool, but needs a separate adapter for each: Claude Code's copies in place with locks, Codex's private copies with rewritten patches. Whether real models work as well with C is the question left for Stage 2.

**Stop rules**
- Test 1 or 2 fails in a way that can't be fixed with documented options: cwd routing is not viable as designed. Go back to explicit `hm exec` before Stage 2.
- Test 5 or 6 fails: drop B.
- Test 8 shows bypassing accesses that agents need: B must cover them, or it is dropped.

## Stage 2 — Tasks

**Approved 2026-12-23**, with Claude Sonnet 5.6 for Claude Code. Tasks, checks and criteria are frozen from the first measured run. Changed from the first draft: only C and D are compared, since A loses writes and D replaced B. Renaming a function in 20 files and searching 5,000 files are gone: a model does both with one shell command, which is the same in C and D.

| # | Task | What it is for | Checked by |
|---|---|---|---|
| 1 | Find in `vm1`'s logs which component failed first, and why | reading | answer; no file changed |
| 2 | List every difference between two load balancer configs | reading, both nodes | exact set of 6 differences; no file changed |
| 3 | Fix a project until its tests pass (3 bugs in 3 files) | editing | its tests, hidden tests, tests unchanged |
| 4 | Add a required argument to a function; 8 modules each pass a different value, each in a different way | many different edits | hidden tests |
| 5 | Write a script and extend a crontab, on both nodes | new files, both nodes | running the script in 3 situations; exact crontab |
| 6 | Change one of two identical lines in a file that a program keeps writing to, on both nodes | editing a busy file | exact settings; lines lost are counted separately |

Every run starts from a clean `/srv` on both nodes. The checks are never on the nodes' disks. A run also fails if any other file under `/srv` changed, or if a file ended up under `/nod` in the hive ("in the wrong place"). The agent gets a short, equal introduction to `/nod` in both variants; one line differs, saying which file tools to use.

Per runtime: 6 tasks × 2 variants × 5 repeats = **60 runs** at 40 ms, one at a time, shuffled within each repeat. A run is stopped after 10 minutes and counts as failed. Runs that end in a service error are excluded, reported and repeated.

One pilot run (2026-12-23, variant D, task 6) is excluded and repeated: files left in `/nod` by the person running it made it count as "in the wrong place". The task itself was solved, in 27 s and 6 steps, **with shell commands only**. Only files that appear during a run count now.

Recorded per run: success and the reason for failure, files in the wrong place, lines lost, steps by tool, calls refused by the hook, tokens, time, bytes.

**The checks were tested without a model**: 116 scripted runs (per variant and runtime: 6 right solutions, 6 times nothing, 17 plausible mistakes) were all judged correctly.

### Results: Claude Code 2.1.352 with Claude Sonnet 5.6 (2026-12-23)

60 runs, none excluded besides the pilot. **Both variants are acceptable.**

| | C (MCP tools) | D (native tools) | Limit |
|---|---|---|---|
| Succeeded | 28/30 | 29/30 | ≥ 27, at most 2 fewer than the other |
| Files in the wrong place | 0 | 0 | 0 |
| Edits reported as saved but missing | 0 | 0 | 0 |
| Median steps | 6.0 | 5.5 | ≤ 1.2 × the other (C: 1.09 ×) |
| Lines lost in task 6 | 0 | 0 | not a criterion |
| Median time | 17.9 s | 19.5 s | |
| Received by the hive, all runs | 1.4 MB | 2.3 MB | |
| Cost at API prices, all runs | $3.04 | $3.45 | |

Median steps (time) per task, 5 runs each:

| Task | C | D | How files were changed |
|---|---|---|---|
| 1 logs | 4 (27 s) | 5 (26 s) | not changed |
| 2 compare configs | 2 (5 s) | 2 (6 s) | not changed; C read with its MCP tool, D with the shell |
| 3 fix bugs | 6 (13 s) | 9 (16 s) | file tools in both; D also read each file first |
| 4 different edits | 13 (28 s) | 3 (22 s) | C: 9 single edits with the MCP tool; D: **one script through the shell** |
| 5 new files | 8 (17 s) | 6 (16 s) | C: MCP tools; D: `Write`, crontab through the shell |
| 6 busy file | 6 (28 s) | 6 (30 s) | shell only in both |

- **All 40 runs of the editing tasks (3 to 6) succeeded.** On those alone, C needs a median of 8 steps and D 6 (1.33 ×), almost entirely because of task 4. The approved limit applies to all six tasks. By time the two are equal there: 19.0 and 19.5 s.
- **All 3 failures are in task 1 and don't concern file tools.** Each run found the right chain (backup fills the disk, database goes read-only), but named the backup job (`cron`) instead of the database as the component that failed first. The question allows that reading. The checks stay as approved; both variants pass either way.
- **The model often edits without file tools.** D used `Edit` only in task 3, and neither variant used file tools to edit in task 6. So task 6 did not exercise the save window of the file tools: 0 lines lost there says nothing about it.
- In some task 6 runs the agent found the test program's own counter file in the node's `/tmp` and used it to check that no line was lost. It didn't change the file, but the harness should not be visible; hide it before the Codex runs.
- The hook refused 1 command in 60 runs, one naming both nodes. The agent split it and succeeded.
- One model, small tasks, 5 repeats per cell: differences per task are observations, not proof.

**Provisional choice: C**, by the rule below (both acceptable, C wins). It becomes final when Codex has run.

## Decision

A variant is **acceptable** for a runtime if, over its 30 runs:

- nothing ended up in the wrong place, and no edit was reported as saved but missing (checked by reading the transcript of every failed run);
- it succeeded in at least 27 runs, and in at most 2 fewer than the other variant;
- its median step count is at most 1.2 × the other variant's.

| Result | Decision |
|---|---|
| C acceptable with both runtimes | **C: namespace only, with MCP file tools.** Simplest, fastest, one implementation for all runtimes. "No special tooling" in overview §3 has to be rewritten |
| C acceptable with one runtime only, D with the other | C as the default, D as an adapter for that runtime |
| Only D acceptable | **D: namespace only**, with one adapter per runtime |
| Neither acceptable | Fix the cause and rerun, or drop transparent paths in favor of explicit `hm exec` |

**Claude Code runs first; Codex is postponed** (2026-12-23: only a free plan is available). Until Codex has run, the result for Claude Code is a provisional choice, not the final decision.

If C and D are both acceptable, C wins: it does the same work with much less code. No result here needs FUSE in the hive; a mount may come later as an optional view.

Lines lost in task 6 don't decide between C and D, because both save through the same code on the node.

Thirty runs per variant catch large differences only. Differences within the limits above count as "no difference shown", not as proof of equality. Task 1 and 2 will probably show none, so tasks 3 to 6 are also reported on their own.

## Not covered

sshfs is not a HiveMind mount, so A's speed is only a rough guide. Also left to other PoCs: Windows nodes, command sandboxing, rootless Podman with FUSE, the wire protocol, and a comparison with plain SSH.

## Order of work

1. Containers, sample data, logging.
2. Bash hook and minimal `hm route`; tests 1–4 and 9.
3. Shadow files; tests 5–8.
4. Review Stage 1 against the stop rules, then freeze tasks, checks and criteria. *(approved 2026-12-23)*
5. Stage 2, then write the result here and update the overview.

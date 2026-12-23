# HiveMind — Design Overview

> Status: design, pre-code. Living document: decisions marked **Decided**, the rest under [Open questions](#9-open-questions).
> Last updated: 2026-12-22

## 1. What it is

HiveMind groups your machines (desktops, laptops, VMs) into **hives**. A hive is a Linux environment where every member machine's root directory appears under `/nod/<node>` (whether as a POSIX mount or as a namespace only is still open; see [Open questions](#9-open-questions)). From one place you can browse, move files and run commands on any of them, and AI coding agents such as Claude Code or Codex running in the hive can work across all of them.

```
hive "dev"
└── /nod/
    ├── desktop/   ← desktop's file tree (Windows: C/, D/, ...)
    ├── laptop/    ← laptop's file tree
    └── vm1/       ← VM's file tree
```

You can run several hives side by side, e.g. one for monitoring VMs and one for proxy VMs.

## 2. Terms

| Term | Meaning |
|---|---|
| **HiveMind** | The program. CLI: `hm` |
| **hive** | A Linux environment grouping a set of nodes under `/nod/` |
| **node** | A machine attached to a hive, visible at `/nod/<node>` |
| **controller** | A device allowed to operate a hive (attach, add nodes, change settings) |
| **node agent** | The HiveMind daemon on each node (`hm agent`) that serves files, runs commands and enforces permissions. Not an AI agent |
| **ceiling** | The most a node may ever expose, set only on the node itself |
| **grant** | What one hive may do on a node, per path; signed by a controller and capped by the ceiling |
| **sub-hive** | A hive that received part of another hive's access by delegation; its parent is the **delegator** |

The metaphor stops at "hive": no bees or drones.

## 3. Goals

- **Humans and agents, equally.** One core, several thin views on top of it.
- **Work where the data is.** Commands run on the node that holds the files; only output travels.
- **Agents need no special tooling.** Remote files are ordinary paths under `/nod`, so an agent's ordinary file tools and shell commands work across machines. Whether this needs a POSIX mount is open (see "Mount or namespace only" in [Open questions](#9-open-questions)).
- **Mixed OSes.** Each node keeps its own native shell (bash, PowerShell, ...) for people; agent commands on Windows nodes run in a bash-compatible shell (see [Command routing](#command-routing)).
- **Nodes stay in charge.** A node decides what each hive may do on it; a compromised hive can't exceed that.

## 4. Architecture

```
                   ┌ interactive shell   (humans)
                   ├ file explorer       (humans)
                   ├ web dashboard       (humans)
core               ├ /nod mount          (humans + agents)
(node connection,  ├ hm CLI              (scripts + agents)
 files, exec,      └ MCP server          (agents)
 permissions)
```

**Core node operations** (the node interface):

| Op | Purpose |
|---|---|
| `list` / `stat` | directory listing, file metadata |
| `read` / `write` | file contents |
| `exec` | run one command, return stdout/stderr/exit code |
| `shell` | open an interactive PTY session |
| `info` | OS, shell type, online state |

A node is defined as *anything that implements this interface*. This keeps the door open for adapters (Docker, Kubernetes, agentless SSH) and, later, for a hive attaching to another hive as a node.

**Decided**
- Multiple hives per HiveMind install.
- A node may belong to several hives, with different permissions in each.
- No nested hives in v1. To get the same effect, create a wider hive that includes all the nodes directly. After v1, a hive may attach to another hive as a node and hand out parts of its work and access (see [Delegation](#delegation)); the grant format is designed for this from the start.

### Agents vs. the interactive shell

Agents don't use an interactive terminal: they run one-shot commands and use file tools. So agents rely on the `/nod` namespace plus non-interactive exec (`hm exec <node> -- <cmd>`) or MCP. The interactive shell, where `cd` into `/nod/<node>` switches to that node's native shell, is a human-facing view built later.

Searching a whole remote tree file by file costs one network round trip per file, so searches run on the node that holds the data (see "Large reads through the mount" in [Open questions](#9-open-questions)).

### Where an action runs

**Decided: what decides the place is who consumes the file contents.**

| Consumer | Examples | What crosses the network |
|---|---|---|
| The LLM | reading code, checking an edit | only the part it will see |
| A program | `grep`, `npm test`, `git status`, builds | the command and its output; files are read on the node |
| Nobody | `ls`, `mv`, `rm`, `cp` | metadata only (a copy between nodes is a transfer) |

| # | Action | Runs |
|---|---|---|
| 1 | Read, edit or list files | one request to the node: a read returns the needed range, an edit sends the change and returns a diff, a listing returns one directory with its metadata |
| 2 | A command about one node (search, test, git, build) | on that node |
| 3 | A search across several nodes | on each node in parallel, merged in the hive |
| 4 | A comparison across nodes (`diff`) | hashes first; only files that differ are fetched to the hive |
| 5 | A copy between nodes | directly node → node (0.1.0: through the hive) |
| 6 | A command that involves no node | in the hive |
| 7 | Anything else, or undecidable | refused, with a hint on how to name the place explicitly (`hm exec <node> -- ...`) |

When a command reads from a node and writes to the hive (`cat /nod/vm1/log > /tmp/out`), the read runs on the node and the output is saved in the hive.

Rule 1 depends on whether an agent's built-in file tools can be mapped to node requests; otherwise they go through the mount (see "Mount or namespace only" in [Open questions](#9-open-questions)).

### Command routing

**Decided: the hive's shell picks the node from the working directory (cwd), so an agent's ordinary Bash tool runs commands where the files are.**

```bash
cd /nod/desktop/C/proj && npm test   # runs on desktop, in C:\proj
cd /nod/vm1/srv/api && npm test      # runs on vm1
cd /tmp && npm test                  # runs in the hive itself
```

- Agents send whole command strings (`bash -c "cd /nod/... && ..."`), so the shell looks at the cwd **and** at the first `/nod/<node>` in the string. It doesn't try to fully parse shell syntax: the rules stay simple and predictable, and an ambiguous command is refused with a hint, never guessed (what exactly counts as ambiguous is open; see "Ambiguous routing" in [Open questions](#9-open-questions)).
- **Several nodes in one command** (`diff /nod/desktop/... /nod/vm1/...`): follows rules 3–5 in [Where an action runs](#where-an-action-runs).
- Paths are translated both ways: `/nod/desktop/C/x` → `C:\x` going out, and paths in the output (e.g. error locations) back to `/nod/...`, so the agent can open them.
- Windows nodes run agent commands in a bash-compatible shell (Git Bash or WSL), because agents write bash syntax.
- Environment, stdin, timeouts and Ctrl+C reach the remote process; background processes are tracked and cleaned up.

Network latency per command is one round trip, the same as SSH, and negligible next to the seconds an agent spends per step. What must be avoided is a single action turning into thousands of round trips through the mount (see "Large reads through the mount" in [Open questions](#9-open-questions)).

### The hive

**Decided: a hive is a small, disposable workbench.** Data stays on the nodes; reading through `/nod` streams it without storing it on the hive's disk.

- The hive's disk holds only the OS and tools (agents preinstalled in the image), the agents' own state (`~/.claude` etc., kept on a volume), hive config and scratch space. An on-disk file cache is optional, per hive.
- No distributed storage: nodes hold their data independently; `/nod` already gives the single view. Replication would bring consensus, conflicts and offline problems, and dilute "the node owns its data".
- Each controller may run its own local hive; several hives can mount the same nodes. Work data is then shared, agent sessions are not.
- Context follows where it is stored: agent sessions follow the hive; project context (CLAUDE.md, docs, git) follows the node. Keep important context in project files. To carry sessions across devices, run one shared hive on an always-on machine.

**Decided: a hive is location-independent.** 0.1.0 only runs it locally on the controller, but nothing may assume that:

- A hive is complete as **an image + one state volume + its config**. It talks to controllers only over the network (`hm attach`, signed commands), never through a shared disk. This also keeps controller keys out of the hive.
- The runtime sits behind an interface (Docker/Podman, lightweight VM such as Firecracker, WSL2 or Lima, or a plain process for development).
- The state location is configurable and may be a node path, so a hive can keep nothing of its own and moving it means starting it elsewhere.
- The write path leaves room for an overlay layer (see write staging in §9).
- A declarative `hive.yaml` defines a hive reproducibly:

```yaml
name: dev
runtime: podman
placement: labserver          # or local, auto
image: hivemind/base
tools: [python, node]         # for commands run in the hive itself; project tools live on the nodes
agents: [claude, codex]
state: /nod/labserver/hive-state/dev
nodes:
  desktop:   { "C:/proj": rw }
  gpu1:      { "/data/exp": r }
  labserver: { "/hive-state/dev": rw }
resources: { cpu: 4, mem: 8G }
```

**Where to run it.** Many file round trips flow between hive and nodes; only terminal I/O flows between a person and the hive. So a hive belongs **near the data**, not near the person (as with VS Code Remote).

| | Hive on the controller (laptop) | Hive on a server near the nodes |
|---|---|---|
| Setup | No extra machine | Needs an always-on host |
| Laptop closed | Agents stop | Agents keep working |
| Network | Laptop behind NAT and moving: needs a mesh (Tailscale) | Stable address: nodes can dial out to it |
| Sessions across devices | No | Yes |
| Hive ↔ node round trips | Long when nodes are remote | Short |
| Controller key | On the same machine as the agents (container isolation only) | On a different machine |

### File semantics across OSes

**Decided: Windows nodes follow WSL's DrvFs behavior** (how WSL shows `C:\` as `/mnt/c`), so users meet rules they already know.

| Case | Behavior |
|---|---|
| Line endings | Bytes pass through unchanged; never converted. Line endings are git's and the editor's concern. |
| Case-insensitive names | Listings show the real name. Creating a name that differs from an existing one only by case fails with `EEXIST`, never overwrites. |
| Execute bit | Synthesized by a fixed rule (Windows has none). |
| Reserved names / characters (`CON`, `NUL`, `:`, `?`, ...) | Fail with a clear error; names are never silently mangled. |
| Long paths | Node uses the `\\?\` prefix; no 260-character limit. |
| Symlinks and junctions | Shown as Linux symlinks with targets translated to `/nod/<node>/...`. Creating one fails with a clear error where Windows doesn't allow it. |
| File locked by a running program | Reported as `EBUSY`; can't be worked around. |

The work is mostly a test matrix across Windows, Linux and macOS nodes, not the rules themselves.

### File explorer

Main use: moving files between nodes. Copies between two nodes must go **node → node directly**, never through the PC that is showing the explorer window (see open questions).

### Dashboard

**Decided: a web dashboard is one more thin view** on the core, using the same API as the CLI; no dashboard-only logic. Its files are embedded in `hm` (`go:embed`), so it stays one binary.

**Decided: the dashboard served by a hive can view, browse, review and approve, but never change permissions.** Permission changes are sent to a controller, which signs them; controller keys never leave the controller. The dashboard listens only on localhost or the tailnet and always requires authentication.

```
hive dashboard (view, browse, review, approve)  ──request──▶  controller (signs)  ──▶  nodes
```

Planned screens:

| Screen | Shows | Ties to |
|---|---|---|
| Topology | hives, nodes, online state, RTT, hive location | latency-aware placement |
| File explorer | all nodes as one tree; drag to copy node → node directly | roadmap 0.3.0 |
| Agent activity | live commands per node, files touched, stop button | actor field on requests |
| Write staging review | changes across machines as a diff; apply or discard | write staging |
| Approval inbox | destructive commands awaiting a person | approval flow for agent actions |
| Permissions | effective permissions per node and hive, delegation tree | `hm policy show`, delegation |
| Audit log | who (person or agent) did what, where | audit logging |
| Web terminal | a node's native shell in the browser (xterm.js) | roadmap 0.4.0 |
| Resources | CPU, memory, transfer and caps per hive and node | pay for what you use |
| Hive management | move, sleep, scheduled and ephemeral hives | flexible hive features |

A read-only first version (topology, agent activity, staging diff) is enough to show agents working across machines and their changes being reviewed.

### Distribution

**Decided: one binary, `hm`.** The subcommand picks the role:

| Command | Role | Runs on |
|---|---|---|
| `hm agent` | node daemon: serves files, runs commands, enforces permissions | every node, as a system service |
| `hm hive serve` | hive runtime | inside the hive container image |
| `hm exec`, `hm attach`, `hm policy`, `hm join`, ... | CLI | controllers, and inside a hive |

Whether a device is a controller depends on holding a controller key, not on which binary it has. The agent code lives in its own package and doesn't depend on the CLI, so a slim `hm-agent` build can be shipped later if needed (tiny devices, hardened servers, distro packages).

### Implementation language

**Decided: Go.** Performance is bound by network round trips and protocol design, not by the language. Go cross-compiles to a single static binary for every target, including Windows and ARM. Goroutines suit holding many concurrent streams per node. The relevant ecosystem is in Go (tsnet, 9P libraries, u-root/cpu). A Rust node agent stays an option for very low-memory devices.

## 5. Permissions

**Decided.**

**Node side**: per hive, per path, Unix-style bits, plus the account commands run as:

| Bit | Allows |
|---|---|
| `r` | list, stat, read |
| `w` | create, modify, delete, move |
| `x` | run commands whose working directory is inside that path (the command is then sandboxed to the hive's paths; see [Command sandboxing](#command-sandboxing)) |

```yaml
# effective permissions on "desktop" (ceiling ∩ grants), as `hm policy show desktop` would print them
hives:
  dev:
    run_as: rim          # never root/Administrator
    paths:
      "C:/proj":      rwx
      "C:/Downloads": rw
  monitoring:
    paths:
      "C:/logs":      r
```

**Hive side**: a list of controller devices allowed to operate the hive.

**Two layers of node config**

| Layer | Where | Who can change it |
|---|---|---|
| **ceiling**: the most this node may ever expose (paths + bits) | local file on the node | only someone on the node itself |
| **grants**: what each hive gets, per path | pushed by a controller | controllers only, signed with the controller's key; the node verifies the signature |

The effective permission is the grant **∩** the ceiling. A compromised controller can't go past the ceiling.

**A hive can never change permissions.** Agents run inside a hive, and a prompt-injected agent must not be able to widen its own access. Controller keys never live inside a hive. `hm policy show <node>` prints the effective permissions per hive, and every permission change is audit-logged.

- Roles are combinations, not types. A laptop can be a controller and a node at the same time.
- Default is deny. Expose only the listed paths.
- Permissions are checked against the **real path after resolving symlinks**, on every OS. A link inside an allowed path that points outside it (e.g. `proj/evil → ~/.ssh`) gives no access. The check and the access must be atomic, so a link swapped in between can't slip through (no TOCTOU).
- The node's config is final. The hive can only request.

### Keys

**Decided: two kinds of keys with separate jobs.**

| | Controller key | Hive key |
|---|---|---|
| Job | signs permissions ("hive `dev` may `rw` on `C:/proj`") | connects to nodes ("I am hive `dev`") |
| Used | only when permissions change | on every connection |
| If stolen | the thief can issue any grant within the ceilings | the thief gets only what that hive was granted |
| Kept | outside every hive | inside the hive |

- One key pair per hive, made when the hive is created (never part of the image). A grant names the hive's public key, so a node needs no manual step for a new hive: it checks the controller's signature and stores the grant.
- Nodes store public keys only. Encryption keys for each connection are temporary and made by the transport.
- The network (e.g. Tailscale) identifies a device, not a hive, so hive and node always authenticate each other with their own keys.

### Command sandboxing

**Decided: commands a node runs are confined to the hive's allowed paths by an OS sandbox.**

Without it, file access and command execution follow different rules. File operations through `/nod` are checked by the node on every request. A command is only checked where it starts (the `x` bit on its working directory); once running, the process has everything its `run_as` account has:

```bash
cd /nod/desktop/C/proj          # allowed: rwx
cat C:/Users/rim/.ssh/id_rsa    # runs on the node as rim; the OS lets rim read it
```

The process opens the file through the OS directly, so the node never gets to check it. With a sandbox, the kernel refuses any path outside the hive's grant, for the command and every process it starts. Files and commands then obey the same path permissions.

| OS | Mechanism |
|---|---|
| Linux | Landlock (kernel 5.13+, no root needed; inherited by child processes, can't be lifted) |
| macOS | sandbox profile |
| Windows | AppContainer or a restricted token (hardest; needs ACL changes on allowed folders) |
| All | defense in depth: a dedicated low-privilege `run_as` account per hive |

Default rules, so ordinary tools keep working:

| Paths | Rule |
|---|---|
| Granted to the hive | as granted |
| System (executables, libraries) | read-only |
| Temporary files | a per-hive temp directory |
| Tool caches (`~/.npm`, ...) | redirected to a per-hive cache directory |
| Everything else in the home directory (`~/.ssh`, browser data, ...) | denied |

Performance cost is negligible: rules are set once per command (microseconds to about a millisecond) and checked when a file is opened, not on every read or write; one network round trip per command already costs far more. The real cost is compatibility: getting the default allow list right.

Nodes that can't sandbox (e.g. Linux older than 5.13, common on lab servers) fall back to namespace-based isolation such as bubblewrap, or are marked "command isolation unavailable" in `info` and shown with a warning.

### Delegation

**Decided: grants are delegable from the start; nested hives are built after v1.**

Goal: split one large project into work areas, each handled by its own sub-hive (and its agents) with only the access that area needs.

```
hive "project"            /proj        rwx   (granted by a controller)
├── hive "frontend"       /proj/web    rw    (delegated by "project")
├── hive "backend"        /proj/api    rwx   (delegated by "project")
└── hive "infra"          /etc         r     ✗ refused: "project" does not hold it
```

- A parent hive is a **delegator**, neither a controller nor a plain node. It can pass on only a subset of what it holds itself (attenuation). A prompt-injected agent in the parent therefore can't exceed the parent's own access. The rule "a hive can never change permissions" still holds: delegating narrows, it never widens.
- Effective permission at each level = delegated grant ∩ parent's effective permission, down to the node's ceiling.
- Giving `w` on a path to only one sub-hive keeps agents from editing the same files at the same time.
- Control and data are separate: the parent only delegates; a sub-hive talks to the nodes directly, so file traffic never passes through the parent.
- A sub-hive sees a flat `/nod/<node>/...`, not `/nod/<parent>/nod/<node>/...`.

Why decide now: the grant format and wire protocol freeze at 1.0. Grants therefore carry a signed delegation chain from v1, so nested hives can be added later without breaking compatibility.

### Requesting more access

**Decided: an agent may request more access, never grant it to itself.**

The narrower the grants (especially in delegated sub-hives), the more often an agent hits a wall: a shared library next door, another log directory, an output path. A denial therefore tells the agent the proper way forward, so it doesn't try workarounds:

```
agent:  Read /nod/vm1/var/log/nginx/error.log
node:   denied by HiveMind policy. If needed:
        hm request vm1:/var/log/nginx r --reason "..."
agent:  hm request vm1:/var/log/nginx r --reason "find the cause of the 502s"
inbox:  [vm1] /var/log/nginx  read  1h  reason: find the cause of the 502s   [Approve] [Deny]
person approves → the controller signs a grant → the node applies it (∩ ceiling)
```

- A request is not a grant. Only a person on a controller approves; the hive still can't change permissions.
- Requests beyond the node's ceiling are refused automatically, with a hint to ask whoever administers that node.
- Approvals are narrow and short: exactly the requested path and bits, with a time limit (e.g. 1 hour) by default.
- The approval screen shows the exact path and bits and warns on sensitive paths (`.ssh`, a whole home directory, ...): a prompt-injected agent may ask for `~/.ssh` with a plausible reason.
- Requests are rate-limited, so people aren't trained to approve without reading.
- Every request and decision is audit-logged.
- With delegation, a request from a sub-hive goes first to its parent, which may grant it **without a person** if it lies within the parent's own access (attenuation keeps this safe). Only requests that truly widen access reach a person.

## 6. Roadmap

SemVer. While on 0.x, a minor version bump may break compatibility.

| Version | Milestone |
|---|---|
| 0.0.x | PoCs for the design risks in [Open questions](#9-open-questions), then the core prototype: node agent ops, connection, basic permissions |
| **0.1.0** | `/nod` namespace + `hm exec` (with or without a mount, as the PoCs decide). Linux and Windows nodes. First public release: agent works across machines |
| 0.2.0 | Direct node → node copy |
| 0.3.0 | File explorer |
| 0.4.0 | Interactive shell (`cd` → node's native shell) |
| 0.5.0 | MCP server polish |
| 0.6–0.9 | Hardening |
| **1.0.0** | Stability criteria, not features: wire protocol and config format frozen with a compatibility promise, security reviewed, install verified on Linux/Windows/macOS |

**Decided: 0.1.0 supports Linux and Windows nodes; macOS nodes come later.** The macOS parts of this document describe that direction. How commands are isolated on Windows nodes in 0.1.0 is open (see [Open questions](#9-open-questions)).

**Decided: 0.1.0 supports Linux and Windows controllers.** The hive is a Linux environment on either; on Windows the container runtime runs it inside a Linux VM (WSL2 or Hyper-V). A controller can also be a node, so a Windows laptop can run a hive and expose its own files to it.

The **wire protocol has its own version**, separate from the app version. Nodes upgrade at different times, so the hive and the node check protocol compatibility when they connect.

## 7. Landscape

| Category | Examples | Difference |
|---|---|---|
| Agent → remote machine over SSH (MCP) | ssh-remote-mcp, MCP-SSH | agent must use special tools; no shared namespace |
| Resource layer for agents | Ridge | mediation API, no mount |
| Running agents on many machines | hyodar/hive, AI Maestro, HivemindOS | one agent per machine + task delegation, not one agent across machines |
| Agent IDE with remote runtimes | [Orca](https://github.com/stablyai/orca) | each worktree runs on one host (local, SSH, `orca serve`, per-workspace VM); agents run as you, no cross-machine namespace, no per-path permissions |
| Control plane for agents on many machines | [T3 Code](https://github.com/pingdotgg/t3code) | one server per machine; agents delegate whole tasks to agents on linked machines and get reports back; permissions are the agents' approval modes |
| Terminal runtime for agents | [herdr](https://github.com/herdrdev/herdr) | keeps agent terminals alive across detach, shows which agent is blocked, agents drive panes over a socket API; each SSH machine runs its own server, shown in one window; no permissions beyond SSH |
| Remote file access | sshfs, rclone mount | one remote at a time, no exec routing |
| Prior art: remote machines in your namespace | Plan 9 (`/n`, `cpu`), u-root `cpu` | the original idea HiveMind builds on; per-user, Unix-centric, no per-path permissions delegated to agents |

We haven't found a tool that combines a multi-machine namespace, running commands where the files are, native per-OS shells, and per-hive permissions set by the node.

### Why not just SSH?

For one person reaching one machine, SSH is enough. HiveMind doesn't replace SSH (SSH can even be its transport). It adds what sits on top:

| | SSH | HiveMind |
|---|---|---|
| Agent tools | Built-in Read/Edit/Grep don't reach remote files; every edit becomes `ssh host '...'` with nested quoting (bash inside PowerShell) | Remote files are ordinary paths under `/nod`; built-in tools work on them (through a mount, or mapped to node operations; see [Open questions](#9-open-questions)) |
| Several machines | One connection per machine; comparing or searching across them needs a script | `diff /nod/desktop/... /nod/vm1/...`, `grep ... /nod/*/var/log/...` |
| Permission unit | A whole account | Per hive, per path, r/w/x |
| Agent holding the key | Can do anything that account can | Only the granted paths |
| Prompt-injected agent | The whole account is exposed | Can't leave the ceiling or widen its own access |
| Splitting work | None | Delegate a subset of access to sub-hives ([Delegation](#delegation)) |

`authorized_keys` forced commands and chroot exist, but are too coarse to say "this agent gets `C:/proj` read-write and nothing else". sshfs mounts one remote at a time, still runs commands locally, and has no per-path policy. SSH MCP servers give the agent special tools instead of a shared namespace, and no permission model.

Fair objection: SSH is mature and audited; a new tool adds attack surface. So HiveMind leaves transport to proven layers (Tailscale, or SSH) and concentrates on the permission layer.

### Why not Orca or T3 Code?

Orca and T3 Code are the most popular tools in this space, and they are good at what they do: many agents in parallel, each in its own worktree, on your laptop, a remote host or a VM, steered from desktop, phone or (Orca) Slack. Both avoid command routing entirely by running the agent on the machine where the files are. T3 Code also links machines: an agent hands a whole task to an agent on another machine and gets a report back, and a thread can move to another machine with its Git state. HiveMind makes a different bet:

| | Orca | T3 Code | HiveMind |
|---|---|---|---|
| Unit of work | One worktree on one host | One thread on one machine (environment) | One hive over many nodes |
| Task spanning machines (compare configs on two LBs, grep logs on three VMs) | Not possible for one agent; split into per-host agents and merge by hand | Delegate a task per machine and read the reports; detail is lost in each summary | One agent, ordinary paths under `/nod/*` |
| What the agent can touch | Everything its user account can, on that host | Everything its user account can, on that machine | Granted paths only (ceiling ∩ grant), per hive |
| Enforcement | The agent's own approval mode (default Full access); rules given to the model, which its docs say are not guaranteed | The agent's own approval mode (default Full access); linked agents capped at the link's access level | Node-side path checks + OS sandbox on exec; a prompt-injected agent can't widen its own access |
| Splitting work | Coordinator starts workers in new worktrees, same access as you | Delegated agents can't exceed the parent thread's mode; links are one-way, don't chain, and expire | Sub-hives get a signed subset of the parent's access, checked by the node |

When each machine's task stands on its own, per-machine agents are the simpler choice. HiveMind is for tasks that need one agent to see several machines at once, and for machines whose owner is not the agent's user.

They can coexist: Orca and T3 Code are UIs and orchestrators for agents, HiveMind is the multi-machine namespace and permission layer those agents could run on top of (an Orca workspace or a T3 Code environment whose host is a hive). Likewise, herdr can run inside a hive to keep agent terminals and sessions alive, and its agents see `/nod/*` like any other process there.

### Related research

Mounting remote machines into one namespace, and moving computation to the data, are both well studied. HiveMind builds on them; it does not claim either idea.

| Line of work | Examples | What it established | What HiveMind takes |
|---|---|---|---|
| Remote resources as one namespace | Plan 9 and 9P; [v9fs, 9P under Linux](https://www.usenix.org/legacy/events/usenix05/tech/freenix/full_papers/hensbergen/hensbergen_html/index.html) (USENIX 2005); [XCPU](https://www.slideshare.net/slideshow/xcpu3-workload-distribution-and-aggregation/4455324) (LANL, cluster services and remote execution through a namespace); u-root `cpu` | Per-process namespaces built from local, synthetic and remote file servers; remote execution that imports the caller's namespace | The `/nod/<node>` namespace; synthetic files for machine state |
| Hiding remoteness, and why it breaks | Waldo et al., *A Note on Distributed Computing* (Sun Labs, 1994) | Treating remote operations as local ignores latency and partial failure, so it fails in exactly those cases | Remoteness stays visible: requests fail fast and clearly, never hang; cost shows in the interface |
| Cost of user-space file systems | [To FUSE or Not to FUSE](https://www.usenix.org/conference/fast17/technical-sessions/presentation/vangoor) (FAST 2017) | FUSE costs from negligible to −83% throughput and up to 4× latency, depending on workload | A FUSE mount is not free; metadata-heavy scans (search, glob) are the bad case |
| Moving computation to the data | Near-data processing: [Willow](https://usenix.org/conference/osdi14/technical-sessions/presentation/seshadri) (OSDI 2014), [Biscuit](https://ieeexplore.ieee.org/document/7551390) (ISCA 2016), earlier active disks | Running work where data lives avoids a host round trip per data-dependent operation | Run commands on the node that holds the files; push search down instead of reading through a mount |
| Distributed and network file systems | NFS, AFS, Ceph | Shared storage with caching and consistency protocols | Not adopted: data stays on its node, no distributed storage; sub-hives get one writer per path |
| Remote development | VS Code Remote, JetBrains Gateway | Put a server next to the files instead of mounting them | Same placement idea, across many machines at once |

Recent work on agents (2023–2026) adds a second set:

| Line of work | Examples | What it established | What HiveMind takes |
|---|---|---|---|
| Interfaces shape agent performance | [SWE-agent](https://arxiv.org/abs/2405.15793) (NeurIPS 2024); [CodeAct](https://arxiv.org/abs/2402.01030) (ICML 2024); [Is Bash All You Need?](https://arxiv.org/abs/2609.11999) (2026); [MCPWorld](https://arxiv.org/abs/2506.07672) (2025) | Interface design is a main factor in agent success; code and shell actions beat tool-only interfaces in success, steps or tokens | Files and shell as the agent interface, no special tools |
| Policy vs. mechanism for agents | [Rethinking OS Interfaces for LLM Agents](https://os-for-agent.github.io/papers/AgenticOS_2026_paper_9.pdf) (DMI; AgenticOS @ ASPLOS 2026, full paper EuroSys 2026) | Let the LLM declare intent and have the system do the deterministic navigation: on Office tasks, success 44% → 74%, steps −43%; failures shift from mechanism to policy | The agent names data and intent; HiveMind decides where it runs and how data moves. Evaluation splits failures into mechanism (wrong node, path, timeout, quoting) and policy |
| Files as the agent abstraction | [Files-Are-All-You-Need](https://arxiv.org/abs/2601.11672) (2026); [Everything is Context](https://arxiv.org/abs/2512.05470) (2025); [mcpfs](https://github.com/openai/mcpfs) (MCP servers as a FUSE file system); [Mirage](https://github.com/strukto-ai/mirage) (cloud services as one VFS); [AGFS](https://github.com/lyrictian/agfs) (Plan 9 style) | "Everything is a file" fits agents again; tools and services can be exposed as files | Machine state as files under `/nod/<node>`; tools as files is a later option. These assume one host |
| Workspace delegation between agents | [AWCP](https://arxiv.org/abs/2602.20493) (2026) | A missing agent–workspace layer between MCP (agent–tool) and A2A (agent–agent); projects a task's workspace to a remote agent | Same gap, but at machine scope with node-enforced permissions instead of per-task projection |
| Too many tools | [How Many Tools Should an LLM Agent See?](https://arxiv.org/abs/2605.24660) (2026); [The MCP Gateway](https://arxiv.org/abs/2607.15593) (2026); [ComplexMCP](https://arxiv.org/abs/2605.10787) (2026) | Accuracy drops and latency grows as the tool catalog grows | Keep one namespace and let agents discover on demand (`ls`), instead of N nodes × M tools in the prompt |
| Agents across devices | [UFO³](https://arxiv.org/abs/2511.11332) (Microsoft, 2025); [DevicesWorld](https://arxiv.org/abs/2607.13465) (2026, benchmark) | One agent per device plus an orchestrator; cross-device tasks remain hard for frontier systems | The alternative HiveMind compares against: one agent over many machines instead of agents per device |
| Containing agents | [Sandlock](https://arxiv.org/abs/2605.26298) (AgenticOS @ ASPLOS 2026); [Toward Securing AI Agents Like Operating Systems](https://arxiv.org/abs/2605.14932) (2026); [Separation of Duties for Privileged LLM Agents](https://arxiv.org/abs/2609.38224) (2026); [NVIDIA OpenShell](https://nvidia.github.io/OpenShell-Research/dev-notes/posts/2026-11-06-protecting-frontier-agent-workloads/) (2026) | Limit what an agent can do rather than watch what it does: unprivileged sandboxes, least privilege, trusted control vs. untrusted sandbox machines, approvals bound to the exact action | Landlock sandbox on nodes, controller keys outside the hive, access requests; approvals for outbound actions bound to the exact command |

**What is new is the consumer.** Earlier systems served people and ordinary programs. HiveMind serves LLM agents, a new class of OS user (as DMI puts it), which changes several assumptions:

| | Programs and people | LLM agents | What it enables |
|---|---|---|---|
| Intent | Arrives one system call at a time | A whole command or tool call is visible before it runs | Plan where to run it and check permissions before execution, much like a query planner |
| Latency budget | Microseconds to milliseconds | Seconds per step (10–120 s per LLM round trip, per DMI) | Room for planning, fetching only the named files, pushdown |
| Trust | The user is trusted | The agent may be prompt-injected | Per-path grants set by the node, attenuating delegation, access requests |
| Failure feedback | Error codes, or a hang | Error text is read and acted on | Errors that steer the agent to a cheaper or permitted action |
| Cost | Bytes and latency | Bytes, latency, tokens and steps | Output shaping and machine-state files as new things to optimize |

So the research question is not "a faster remote file system" but: **given an agent action that names data on several machines, where should it run to move the least data, within the permissions granted?** The agent-era work above assumes one host, one workspace per task, or one agent per device. We have not found work that measures agents on the roots of several machines joined in one namespace against MCP tools and per-device agents, that shows node availability (online, suspect, offline) through file semantics, or that defines where a remote tool runs and under whose permissions. Whether the core needs a POSIX mount at all, or only the namespace plus this placement, is an open question (see [Open questions](#9-open-questions)).

## 8. Non-goals

- Not a new OS or kernel. Everything runs in user space on stock OSes.
- No process migration or single-system-image clustering.
- No hive-of-hives in v1 (see §4 and [Delegation](#delegation)).

## 9. Open questions

**Design risks (check before code builds on them)**

What could make this design fail. Each risk names the proof of concept (PoC) that checks it.

| Risk | Why it matters | Checked by |
|---|---|---|
| The core promise is still an open question | §3 promises that ordinary file tools work on `/nod` paths, which is simplest with a real filesystem mount, while "Mount or namespace only" below questions that mount. The hive ↔ node protocol, the hive runtime (FUSE) and the scope of 0.1.0 all wait on it. | Agent runtime PoC + mount PoC: run the same tasks with and without the mount (bytes, round trips, tokens, steps) |
| cwd routing hides that environments differ | Changing directory changes the OS, installed tools, environment and shell. Likely breakages: scripts that `cd` or use relative paths, `$(...)`, pipes and subshells, a tool present in the hive but not on the node. Translating paths back in output can never be complete. | Routing PoC: replay real agent command logs; measure how many route correctly, are ambiguous, or route wrong |
| Dependence on agent runtime internals | Built-in file tools run inside the agent process, not through the shell. Redirecting them without a mount relies on runtime options and hooks (e.g. a system `rg` instead of the bundled one) that change every few weeks. | Agent runtime PoC on Claude Code and Codex; prefer mechanisms that survive runtime updates |
| Many decisions, no evidence | Permissions, delegation, access requests, sandboxing and hive features are marked **Decided** with no code behind them, and the scope is large for a small team. | Not a PoC: build only what the PoCs need; treat decisions past 0.1.0 as direction and revisit them after the PoCs |
| The landscape moves fast | Agent runtimes are adding remote execution, cloud sandboxes and SSH. Reaching several machines may become common on its own. | Not a PoC: keep the part others lack at the center (node-enforced permissions when the machine's owner is not the agent's user); re-check §7 at each release |

Not at risk, whichever way the mount question goes: the permission model (ceiling ∩ grant, attenuating delegation), the node interface, and running work where the data is.

**Big picture (settle before code)**
- **Mount or namespace only** (under review): does the core need a POSIX mount of `/nod`, or only the namespace plus action placement (run single-node actions on the node, agent file tools mapped to node operations, multi-node actions as explicit operations or by moving only the files a command names, unclear cases refused with guidance)? Without a mount the hive needs no FUSE, the large-read problem mostly disappears and failures stay per request; arbitrary tools on paths from several nodes stop working. A mount could stay as an optional compatibility view. To be decided by running the same tasks both ways (bytes, round trips, tokens, steps). See [Related research](#related-research).
- **Components and placement**: where `hm` runs, which machine hosts a hive. Recommended: a hive runs in a container or lightweight VM, which isolates agents. Direction (see [The hive](#the-hive)): support both; default local on the controller, recommended on a server near the nodes when nodes are remote.
  - *0.1.0 runtime (under discussion)*: when the hive runs on the controller, runtime isolation is the only wall between a possibly prompt-injected agent and the controller key, so this is a security choice. Mounting `/nod` inside a rootful Docker container needs `CAP_SYS_ADMIN` + `/dev/fuse`, which weakens exactly that isolation; a rootless container (Podman, or rootless Docker) can mount FUSE inside its user namespace with only `/dev/fuse`. On Windows/macOS both run inside a VM, so the host (and its key) sits behind a VM boundary (to verify for Podman on WSL2: if the VM itself mounts `C:\`, an agent that escapes the container may reach the key); on Linux the kernel is shared. A raw WSL2 distro is Windows-only and by default auto-mounts `C:\` and lets Linux run Windows executables (interop), both of which must be turned off. Leaning: rootless container first (Podman preferred; the Docker-compatible API covers both with one client), rootful Docker only with a warning, a lightweight VM runtime later, plain-process mode for development only. Constraint for the protocol choice: an unprivileged mount means a FUSE client in the hive, not the kernel 9P client.
- **Hive ↔ node protocol**: 9P vs. a custom protocol over gRPC/QUIC. The design must minimize round trips (batching, readahead, metadata caching).
- **Network**: recommended: Tailscale installed on each device (not embedded at first), transport behind an interface so Headscale or iroh can replace it.
- **Node enrollment and identity**: `hm join` flow.
- **Offline nodes**: a sleeping laptop must not hang the agent. Direction: short timeouts, fail fast, offline state in `info`.
- **Ambiguous routing**: ambiguous commands are refused with a hint (decided), but what counts as ambiguous is not. Proposed: the location candidates conflict, or a command involving a node has a path known only at run time (`cd $DIR`). Also open: when the working directory is on a node, does a path such as `/tmp/out` mean the node's or the hive's? The agent's built-in tools would look in the hive.
- **Host mode**: let an agent installed on the host (not in the hive) use `/nod` and `hm exec`? Convenient, but on a controller device the agent could reach the controller key and sign itself wider grants. Options: unsupported, or allowed only on non-controller devices / with a warning.
- **Paths outside the grant**: hidden entirely, or visible but `EACCES`? Recommended: hidden (reveals less).
- **Windows nodes in 0.1.0**: how commands are isolated (AppContainer, a dedicated low-privilege account with fixed folder permissions, or no isolation with a warning), which bash runs agent commands (Git Bash or WSL), and how far paths in output are translated back.
- **Credentials and network for commands on nodes**: commands under `/nod/<node>` run on the node, so tools such as `git` and `npm` must be installed there and use the node's credentials and network. The default sandbox denies most of the home directory, so `git push` or `gh pr create` fails without SSH keys or tokens. Options: (a) forward credentials from the hive, like SSH agent forwarding (no keys on the node, but a prompt-injected agent can use them too); (b) grant the credential paths (e.g. `~/.config/gh`) to a hive explicitly (simple, but hands the node owner's account to the agent); (c) actions that leave the machine (push, publish) run only after a person approves. Decide together with network egress: `npm install` needs the registry too. A missing tool on a node returns an error with a hint, never a silent fallback to the hive (slow through the mount, and native builds would target the wrong OS); node `info` lists installed tools so agents can check first.

**Can wait**
- Human vs. agent: an "actor" field on every request in v1, with an approval flow for agent writes and exec later?
- Windows drive mapping: recommended `/nod/<node>/C/...`, `/nod/<node>/D/...`.
- Interactive shell: the hive shell intercepts `cd` only, plus an escape key; remote cwd tracked via OSC 7.
- Audit logging, session reattach across devices.
- Nested hives: how revoking a parent's grant cascades to its sub-hives, and how the delegation chain is audit-logged.
- Node agent resource use. Direction: *pay for what you use*. An idle agent does almost nothing. Background features (session hold, change notification, metadata cache) are opt-in per hive. Optional resource caps per hive (CPU, memory, transfer rate, priority), unlimited by default.
- Flexible hive features (the design above keeps room for them):
  - **Move**: `hm hive move dev --to labserver` (save state, stop, copy, start; sessions continue).
  - **Hive on a node**: when the hive host is itself a node, `/nod/<that node>` uses the local disk directly instead of the network.
  - **Ephemeral hives**: `hm hive run --ephemeral -- <agent task>`, one isolated hive per task; with delegation, one sub-hive per task.
  - **Sleep and wake**: an idle hive stops and wakes on attach or a scheduled task.
  - **Scheduled agent runs**: e.g. a nightly log review across all nodes.
  - **Several people attached** to one hive at once, with the actor recorded on each request.
  - **Write staging**: agent writes go to an overlay in the hive; `hm diff` shows the changes across machines; `hm apply` / `hm discard`. A concrete form of the approval flow for agent writes. Covers file writes only, not side effects of commands run on nodes.
  - **Latency-aware placement** (`placement: auto`): measure RTT from candidate hosts to each node, weight by usage, place the hive where total latency is lowest, suggest a move when usage changes.
- **Large reads through the mount** (direction decided, mechanism later): one agent in the hive stays the model; per-node LLM agents talking to a top agent were considered and not adopted as the default (summaries lose detail for cross-machine work, prompt injection can spread between agents, agent logins and token cost on every node, slower and non-deterministic). Proposed: searches (`rg`, `grep -r`, `find`, the agent's Grep/Glob) are recognized by kind and pushed down to the nodes that hold the data, with results merged in the hive; no size threshold decides routing. The only thresholds are a cap on result output and detection of scans through the mount (logged, as a sign that something bypassed pushdown). How this is wired depends on "Mount or namespace only" above. Heavy multi-step local work can later go to a sub-hive on that node (delegation, hive on a node).
- **Optional AI agents on nodes** (undecided): one agent in the hive stays the default. An opt-in agent on a node could take over heavy local work and return a report. Trade-offs: less data crosses the network, but summaries lose detail, every such node needs an agent login and tokens, and prompt injection can spread between agents. It would have to run under the same grant and sandbox as the hive that called it. Alternative with one permission model: a sub-hive on that node.
- File explorer: recommended: the hive exports `/nod` over WebDAV/SMB (native explorers mount it as a network drive) and uses server-side copy for node → node transfers. The web UI is the dashboard's file explorer screen (see [Dashboard](#dashboard)).

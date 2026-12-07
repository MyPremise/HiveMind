# HiveMind — Design Overview

> Status: design, pre-code. Living document: decisions marked **Decided**, the rest under [Open questions](#9-open-questions).
> Last updated: 2026-12-07

## 1. What it is

HiveMind groups your machines (desktops, laptops, VMs) into **hives**. A hive is a Linux environment where every member machine's root directory is mounted under `/nod/<node>`. From one place you can browse, move files and run commands on any of them, and AI coding agents such as Claude Code or Codex running in the hive can work across all of them.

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

The metaphor stops at "hive": no bees or drones.

## 3. Goals

- **Humans and agents, equally.** One core, several thin views on top of it.
- **Work where the data is.** Commands run on the node that holds the files; only output travels.
- **Agents need no special tooling.** `/nod` is a real filesystem, so an agent's ordinary Read/Edit/Grep tools work across machines.
- **Mixed OSes.** Each node keeps its own native shell (bash, PowerShell, ...).
- **Nodes stay in charge.** A node decides what each hive may do on it; a compromised hive can't exceed that.

## 4. Architecture

```
                   ┌ interactive shell   (humans)
                   ├ file explorer       (humans)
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

Agents don't use an interactive terminal: they run one-shot commands and use file tools. So agents rely on the `/nod` mount plus non-interactive exec (`hm exec <node> -- <cmd>`) or MCP. The interactive shell, where `cd` into `/nod/<node>` switches to that node's native shell, is a human-facing view built later.

Note for agents: grepping a whole remote tree through the mount costs one network round trip per file. Running `rg` on the node via exec is much faster.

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
| `x` | run commands whose working directory is inside that path |

```yaml
# node agent config on "desktop"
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

## 6. Roadmap

SemVer. While on 0.x, a minor version bump may break compatibility.

| Version | Milestone |
|---|---|
| 0.0.x | Core prototype: node agent ops, connection, basic permissions |
| **0.1.0** | `/nod` mount + `hm exec`. First public release: agent works across machines |
| 0.2.0 | Direct node → node copy |
| 0.3.0 | File explorer |
| 0.4.0 | Interactive shell (`cd` → node's native shell) |
| 0.5.0 | MCP server polish |
| 0.6–0.9 | Hardening |
| **1.0.0** | Stability criteria, not features: wire protocol and config format frozen with a compatibility promise, security reviewed, install verified on Linux/Windows/macOS |

The **wire protocol has its own version**, separate from the app version. Nodes upgrade at different times, so the hive and the node check protocol compatibility when they connect.

## 7. Landscape

| Category | Examples | Difference |
|---|---|---|
| Agent → remote machine over SSH (MCP) | ssh-remote-mcp, MCP-SSH | agent must use special tools; no shared namespace |
| Resource layer for agents | Ridge | mediation API, no mount |
| Running agents on many machines | hyodar/hive, AI Maestro, HivemindOS | one agent per machine + task delegation, not one agent across machines |
| Remote file access | sshfs, rclone mount | one remote at a time, no exec routing |
| Prior art: remote machines in your namespace | Plan 9 (`/n`, `cpu`), u-root `cpu` | the original idea HiveMind builds on; per-user, Unix-centric, no per-path permissions delegated to agents |

We haven't found a tool that combines a mounted multi-machine namespace, running commands where the files are, native per-OS shells, and per-hive permissions set by the node.

### Why not just SSH?

For one person reaching one machine, SSH is enough. HiveMind doesn't replace SSH (SSH can even be its transport). It adds what sits on top:

| | SSH | HiveMind |
|---|---|---|
| Agent tools | Built-in Read/Edit/Grep don't reach remote files; every edit becomes `ssh host '...'` with nested quoting (bash inside PowerShell) | Remote files are ordinary paths; built-in tools just work |
| Several machines | One connection per machine; comparing or searching across them needs a script | `diff /nod/desktop/... /nod/vm1/...`, `grep ... /nod/*/var/log/...` |
| Permission unit | A whole account | Per hive, per path, r/w/x |
| Agent holding the key | Can do anything that account can | Only the granted paths |
| Prompt-injected agent | The whole account is exposed | Can't leave the ceiling or widen its own access |
| Splitting work | None | Delegate a subset of access to sub-hives ([Delegation](#delegation)) |

`authorized_keys` forced commands and chroot exist, but are too coarse to say "this agent gets `C:/proj` read-write and nothing else". sshfs mounts one remote at a time, still runs commands locally, and has no per-path policy. SSH MCP servers give the agent special tools instead of a shared namespace, and no permission model.

Fair objection: SSH is mature and audited; a new tool adds attack surface. So HiveMind leaves transport to proven layers (Tailscale, or SSH) and concentrates on the permission layer.

## 8. Non-goals

- Not a new OS or kernel. Everything runs in user space on stock OSes.
- No process migration or single-system-image clustering.
- No hive-of-hives in v1 (see §4 and [Delegation](#delegation)).

## 9. Open questions

**Big picture (settle before code)**
- **Components and placement**: where `hm` runs, which machine hosts a hive. Recommended: a hive runs in a container or lightweight VM, which isolates agents.
- **Hive ↔ node protocol**: 9P vs. a custom protocol over gRPC/QUIC. The design must minimize round trips (batching, readahead, metadata caching).
- **Network**: recommended: Tailscale installed on each device (not embedded at first), transport behind an interface so Headscale or iroh can replace it.
- **Node enrollment and identity**: `hm join` flow.

**Can wait**
- Human vs. agent: an "actor" field on every request in v1, with an approval flow for agent writes and exec later?
- Windows drive mapping: recommended `/nod/<node>/C/...`, `/nod/<node>/D/...`.
- Interactive shell: the hive shell intercepts `cd` only, plus an escape key; remote cwd tracked via OSC 7.
- Offline node behavior, audit logging, session reattach across devices.
- Nested hives: how revoking a parent's grant cascades to its sub-hives, and how the delegation chain is audit-logged.
- Node agent resource use. Direction: *pay for what you use*. An idle agent does almost nothing. Background features (session hold, change notification, metadata cache) are opt-in per hive. Optional resource caps per hive (CPU, memory, transfer rate, priority), unlimited by default.
- File explorer: recommended: the hive exports `/nod` over WebDAV/SMB (native explorers mount it as a network drive) and uses server-side copy for node → node transfers. Web UI later.

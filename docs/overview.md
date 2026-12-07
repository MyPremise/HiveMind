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
- No nested hives in v1. To get the same effect, create a wider hive that includes all the nodes directly.

### Agents vs. the interactive shell

Agents don't use an interactive terminal: they run one-shot commands and use file tools. So agents rely on the `/nod` mount plus non-interactive exec (`hm exec <node> -- <cmd>`) or MCP. The interactive shell, where `cd` into `/nod/<node>` switches to that node's native shell, is a human-facing view built later.

Note for agents: grepping a whole remote tree through the mount costs one network round trip per file. Running `rg` on the node via exec is much faster.

### File explorer

Main use: moving files between nodes. Copies between two nodes must go **node → node directly**, never through the PC that is showing the explorer window (see open questions).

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

- Roles are combinations, not types. A laptop can be a controller and a node at the same time.
- Default is deny. Expose only the listed paths.
- The node's config is final. The hive can only request.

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

We haven't found a tool that combines a mounted multi-machine namespace, running commands where the files are, native per-OS shells, and per-hive permissions set by the node.

## 8. Non-goals

- Not a new OS or kernel. Everything runs in user space on stock OSes.
- No process migration or single-system-image clustering.
- No hive-of-hives in v1 (see §4).

## 9. Open questions

**Big picture (settle before code)**
- **Components and placement**: where `hm` runs, which machine hosts a hive. Recommended: a hive runs in a container or lightweight VM, which isolates agents.
- **Hive ↔ node protocol**: 9P vs. a custom protocol over gRPC/QUIC. The design must minimize round trips (batching, readahead, metadata caching).
- **Network**: recommended: Tailscale installed on each device (not embedded at first), transport behind an interface so Headscale or iroh can replace it.
- **Language**: leaning Go.
- **Node enrollment and identity**: `hm join` flow.

**Can wait**
- Human vs. agent: an "actor" field on every request in v1, with an approval flow for agent writes and exec later?
- Windows drive mapping: recommended `/nod/<node>/C/...`, `/nod/<node>/D/...`.
- Interactive shell: the hive shell intercepts `cd` only, plus an escape key; remote cwd tracked via OSC 7.
- Offline node behavior, audit logging, session reattach across devices.
- File explorer: recommended: the hive exports `/nod` over WebDAV/SMB (native explorers mount it as a network drive) and uses server-side copy for node → node transfers. Web UI later.

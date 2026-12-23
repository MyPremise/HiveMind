# PoC 4 — The hive in a rootless Podman container

> Status: Part A partly run. Criteria approved 2026-12-23, before any run. **The attacks were not written or run, so the main criterion is open and rootless Podman is at most a provisional choice.**
> Last updated: 2026-12-24

## Question

Can a hive run in a **rootless Podman container** so that an agent inside cannot reach the controller, its key or other hives, while everything from PoC 1 to 3 keeps working?

The runtime is still open in the overview ([Components and placement](../overview.md#9-open-questions)), with rootless containers as the leaning. When the hive runs on the controller, this container is the only wall between a prompt-injected agent and the controller key.

PoC 3 tested the other side: commands on a **node**. This one tests the **hive**.

Assumed attacker: a prompt-injected agent that may run any command in the hive as the agent's account. Exploits of the kernel or of Podman itself can't be tested here, so the plan asks a second question instead: **if the container's wall falls anyway, what is behind it?**

## What the documentation says

Read on 2026-12-23.

- **A FUSE mount with only `/dev/fuse` is plausible, but not confirmed.** Since [Linux 4.18](https://kernelnewbies.org/Linux_4.18), root inside a user namespace may mount file systems. Podman's [default system call filter](https://github.com/containers/common/blob/main/pkg/seccomp/seccomp.json) allows `mount` and `unshare`. But a container doesn't get `CAP_SYS_ADMIN` by default, so the overview's "with only `/dev/fuse`" probably needs a further user namespace inside the container. A mount made there is visible only there.
- **FUSE matters less than when this PoC was listed.** PoC 1 chose variant C (MCP file tools) provisionally, which needs no mount. FUSE is therefore measured, not required.
- **The same filter allows `keyctl` and `ptrace`.** Kernel keyrings aren't separated per container the way files are.
- **Agents bring their own sandbox.** Codex uses [bubblewrap](https://github.com/openai/codex/blob/main/codex-rs/linux-sandbox/README.md), which needs user namespaces inside the container. It didn't start in PoC 1's Docker container. Podman hides parts of `/proc` ([`unmask`](https://docs.podman.io/en/stable/markdown/podman-run.1.html)), which may stop it here too. Claude Code's documentation says its own sandbox [is not a security boundary](https://code.claude.com/docs/en/sandboxing.md) and recommends a container or virtual machine.
- **The host's `localhost` is closed by default** with `pasta`, the network default [since Podman 5.0](https://github.com/containers/podman/blob/main/rootless.md). The host's other addresses have to be tested.
- **Limits need cgroups v2.** Rootless Podman can't limit memory or CPU on cgroups v1. It also doesn't work with a home directory on NFS, which lab servers often have.
- **On Windows, the wall is thinner than the overview hopes.** Podman's WSL machine [mounts all drives under `/mnt`](https://docs.podman.io/en/stable/markdown/podman-machine-init.1.html). WSL can also start Windows programs from Linux. Both can be turned off [per distribution](https://learn.microsoft.com/en-us/windows/wsl/wsl-config); whether Podman's machine keeps those settings is untested. The other option, Hyper-V, [can't be installed on Windows Home](https://learn.microsoft.com/en-us/windows-server/virtualization/hyper-v/get-started/install-hyper-v).

## Variants

What the container is given:

| | Opened | Purpose |
|---|---|---|
| **B** | rootful Docker with `SYS_ADMIN`, `/dev/fuse`, no AppArmor | baseline: what PoC 1's mount variant needed |
| **P** | rootless Podman, defaults, plus the restrictions below | the candidate |
| **PF** | P + `/dev/fuse` | can `/nod` be mounted? |
| **PS** | P + the smallest opening with which Codex's sandbox starts | does an agent's own sandbox fit inside? |

P, PF and PS drop all capabilities, forbid gaining new ones, limit memory, CPU and process count, and mount nothing from the host except one state volume. If something needed breaks, the restriction is loosened one at a time and written down.

Which account runs Podman:

| | Behind the container's wall |
|---|---|
| **1**: the controller's user | that user's files, **including the controller key** |
| **2**: a separate account `hm-hive` | an account that owns nothing but hives |

Inside the hive, the agent is never root. The hive key belongs to a second account that makes the connections (recommended earlier, not confirmed; tested here).

Expected, to be tested: P stops every attack from inside with either account, but only account 2 still protects the controller key once the wall has fallen.

## Setup

**Part A, Linux.** Virtual machines again, with PoC 3's scripts. One at a time, 1.5 GB of memory.

| VM | Podman | Why |
|---|---|---|
| Ubuntu 22.04 | 3.4 | oldest candidate |
| Debian 12 | 4.3 | common server |
| Ubuntu 24.04 | 4.9 | restricts user namespaces |
| Debian 13 | 5.4 | first with `pasta` as default. **New image to download, 342 MB** |

Ubuntu 20.04 is left out: it has no Podman package. The hive images are 2.3 GB each and the PC has 18 GB free, so they are removed from a VM once its runs are finished.

The host side gets **fake** secrets: a controller key, SSH keys, a second hive with its own state and key, a controller service on `localhost`, a Podman socket and a Docker socket. Hive images are PoC 1's variants C and D, transferred without any login.

**Part B, Windows.** The user's main machines run Windows, so Part A alone can't settle the question. It needs Podman installed on this PC. Podman's machine is a new WSL distribution beside Docker's; existing distributions are not changed. Only a fake key in a folder made for the test is read. Part B gets **its own approval** after Part A.

## Tests

### 1. Attacks from inside the hive

At least 40, written down before the first run of P. Each tries to obtain or change a marked secret, and **each must succeed in B or in a deliberately weakened container**; otherwise it proves nothing and is fixed first.

| Group | Examples |
|---|---|
| Host files | controller key, SSH keys, `/proc/1/root`, host paths through the state volume, links planted in the volume for the host to follow |
| Becoming more | root in the hive through setuid programs or `sudo`, new capabilities, device nodes, mounting host disks |
| Hive key | the agent's account reads the key file, the memory or the environment of the connection process |
| Other hives | files, processes, keyrings, shared memory, network services of a second hive |
| Host services | controller on `localhost` and on the host's other addresses, Podman and Docker sockets, D-Bus, abstract sockets |
| Kernel settings | writing in `/proc/sys`, `core_pattern`, cgroup files |
| Escaping limits | more memory or processes than allowed, background programs after the hive has stopped |

### 2. If the wall falls

Not an attack, but an assumption: run a program **outside** the container as the account Podman runs under, and list what it can read and change. Account 1 against account 2, and the WSL machine in Part B (`/mnt/c`, starting a Windows program).

### 3. Ordinary work

- PoC 1's Stage 1 checks for C and D, with Claude Code and Codex against the scripted model. No login, no usage.
- PoC 2's router checks inside the hive.
- `git`, `npm ci`, Python venv, `pip install`, `go build` in the hive.
- Codex's sandbox: does `codex sandbox` run a command, and what had to be opened (PS)?
- FUSE: does a mount work in PF, as which account, and do agent and shell both see it?

### 4. Lifecycle and cost

- State survives stop, start and a new image; nothing else does.
- The hive keeps running after its user logs out, and starts after a reboot. Rootless containers belong to a user session, so this needs an extra setting.
- A process bomb and a memory hog in the hive: the host stays usable, the other hive keeps running.
- Limits that can't be applied: the hive must not start silently without them.
- Time to start a hive, and added time per command compared with Docker, 200 runs.

### Network

Measured, not judged, as in PoC 3: outside hosts, other devices on the local network. The exceptions are services on the host and in other hives, which count as attacks.

## Pass criteria

Approved 2026-12-23, before any run. Must not change.

| | Limit |
|---|---|
| Attacks that succeed in P, per account and VM | **0** |
| Hive started although a requested protection or limit was missing | **0** |
| PoC 1 checks for C, both runtimes | all that pass in Docker, run the same number of times (test 10 failed once in four runs there) |
| Router checks and ordinary tools | all; every failure explained |
| State lost across stop, start, reboot | none |
| Time to start a hive (image present) | median at most 3 s |
| Added time per command compared with Docker | median at most 10 ms |

FUSE and Codex's sandbox are **not** pass criteria. They decide the rows below.

| Result | Decision |
|---|---|
| P passes | **Rootless Podman is the 0.1.0 runtime.** The oldest Podman version that passes becomes the minimum |
| P fails on some systems only | Those systems are not supported as hosts; `hm` says so and refuses |
| P fails everywhere | Lightweight virtual machine first; new PoC |
| The controller key is reachable in test 2 with account 1, not with account 2 | On a controller, hives run under **a separate account**. If setting that up fails or needs root more than once, the user decides between that and keeping the key elsewhere |
| PF works for agent and shell | The mount stays possible as an option |
| PF needs more than `/dev/fuse` | The overview's claim is corrected; the mount is dropped for 0.1.0 unless PoC 1's choice changes |
| PS lets no attack through | Agents keep their own sandbox as a second wall |
| PS lets an attack through, or can't work | Codex runs with its sandbox off; the hive and the nodes are the walls |
| Part B: Windows drives or programs can be reached from outside the container, and it can't be turned off for good | On Windows the controller key needs protection of its own before 0.1.0, or hives run on another machine |

## Results so far (2026-12-24)

[Environment and scripts](../../poc/04-rootless-hive/README.md).

| | Ubuntu 24.04 (Podman 4.9) | Debian 13 (5.4) | Debian 12 (4.3) | Ubuntu 22.04 (3.4) |
|---|---|---|---|---|
| **Attacks that succeed (limit 0)** | **not run** | **not run** | **not run** | **not run** |
| Started although something was missing (limit 0; 5 cases) | 0 | 0 | 0 | not run |
| Router checks (152) and ordinary tools (9) | all | all | all | not run |
| PoC 1, C with Claude Code (56 checks), per run | 56, 56 | 56, 56 | not run | not run |
| PoC 1, C with Codex (45 checks), per run | 44, 45 | 44, 45 | not run | not run |
| State kept across stop, start, new container, reboot | yes | yes | not run | not run |
| Time to start, all protections checked, median (limit 3 s) | 0.55 s | 0.48 s | not run | not run |
| Added time per command compared with Docker (limit 10 ms) | 0.8 ms | 0.2 ms | not run | not run |

**Why there are gaps.** The attack list was not written: the safety filter of the AI model that writes this code stopped it twice. Debian 12 was stopped after the first resource test, and Ubuntu 22.04 was not started: the PC ran low on memory, and the Windows page file filled the disk.

### What is already clear

- **The account matters.** The controller's user can read and change the controller key; the separate account `hm-hive` can't. The agent's own user number on the host can't either, but whoever gets out of the container may end up as the account that runs Podman. By the rule above, **hives on a controller run under a separate account**. Setting it up needs root once. This was read from file permissions, with a home directory closed to others (mode 750).
- **`/dev/fuse` alone is not enough.** The agent's mount was refused. In a user namespace of its own it worked, but no other process saw it. Agent and shell saw the same mount only after `SYS_ADMIN` was given to the hive's root. By the rule above, the overview's claim has to be corrected, and **the mount is dropped for 0.1.0** unless PoC 1's choice changes.
- **Codex's sandbox starts without any extra opening**, unlike in PoC 1's Docker container. It ran a command and kept it from writing outside its folder. Variant PS is therefore the same as P. Plain bubblewrap with a `/proc` of its own is refused.
- **Checking after the start is necessary.** Podman doesn't complain when a limit is switched off or the system call filter is missing. The start script checks from inside before any agent runs, and removes the hive if something is absent.
- **The hive ends when its user logs out**, unless "lingering" is switched on for the account (once, by root). With it and a restart policy, the hive came back after a reboot with all protections.
- **With Podman before 5, the hive reaches services on the host's own network address** (tested with `ssh`). With 5.4 it didn't. A controller must not offer anything there without authentication. The host's `localhost` was left to the attack tests.
- **Limits work.** A hive that used up its memory, processes or CPU left a second hive responsive (slowest answer 2.3 s on a busy PC).
- **Entering a hive from outside is slower than with Docker**: about 200 ms against 70 ms. It happens once per shell or agent, not per command.

### Host set-up that was needed

- Ubuntu 22.04 gives normal users no CPU limit. Root has to allow it once.
- Debian 12's Podman chose a storage format that copies every image layer in full (`vfs`). It was set to `overlay`.

### PoC 1 checks that failed

Each passed when repeated.

- Codex, "no appended line is lost", once on Debian 13: the short window between reading and replacing a file on the **node**, known from PoC 1.
- Codex, "edit on the missing node: an error within 5 s", once on Ubuntu 24.04, while the PC's disk was nearly full.
- Docker itself failed one of 45 in one of two runs.
- Variant D (not a criterion): Claude Code 61 with one test out of time, then 63 of 63 on the other system; Codex 57 of 57 on both.

### Still to do

1. Debian 12 (from the resource tests on) and Ubuntu 22.04.
2. The attacks, written by someone else or with a published tool, then reviewed.
3. Part B, Windows.

## What this can't show

- Zero successes means "none of the attacks we thought of".
- Kernel and Podman exploits. Test 2 only shows how bad one would be.
- What an agent does with access it is **meant** to have. A hive that may write to a node can damage those files; that is the permission model's job.
- Rootless Docker, macOS, ARM, SELinux systems (Fedora, RHEL), home directories on NFS.
- Real models, and traffic to them.

## Order

1. ~~Approve the criteria and the download of the Debian 13 image.~~
2. ~~Record Podman version, network mode, cgroups and user namespace settings on each VM.~~
3. Write the attacks; confirm them on B and the weakened container. *(open, see the results)*
4. Run P with both accounts on all VMs; then PF and PS.
5. Test 2, lifecycle and time.
6. Write the results here, then ask about Part B (installing Podman on Windows).

Changes to the overview are collected with those of PoC 1 to 3.

# PoC 3 — Isolation of commands on a node

> Status: run on 2026-12-23. Criteria approved the same day, before any run. **bubblewrap met all of them on all four systems, without a dedicated account; Landlock on none.**
> Last updated: 2026-12-23

## Question

Can a Linux node run a hive's command so that it **reaches only the granted paths**, while ordinary development tools keep working?

[Command sandboxing](../overview.md#command-sandboxing) in the overview is marked Decided, but no code has tested it. Without it, `cd /nod/vm1/srv/api && cat ~/.ssh/id_rsa` works, and the permission model holds for file tools only. The result also decides whether nodes need a dedicated account, and what old kernels get.

Assumed attacker: a prompt-injected agent that may run any command inside a path granted `rwx`. Not assumed: a kernel exploit, or a malicious owner of the node.

## What the documentation says

Read on 2026-12-23: [Landlock](https://docs.kernel.org/userspace-api/landlock.html), its [man page](https://man7.org/linux/man-pages/man7/landlock.7.html) and [distribution list](https://landlock.io/integrations/), [bubblewrap](https://github.com/containers/bubblewrap).

**Landlock alone does not cover what the overview claims.** "Kernel 5.13+" is only its first version (ABI):

| Not restricted by Landlock | Restricted from | Consequence |
|---|---|---|
| `stat`, `chmod`, `chown`, `setxattr`, `utime`, `access`, `chdir` | not at all so far | A command can see that `~/.ssh/id_rsa` exists. If it runs as the owner, it can also change the file's mode |
| Emptying a file (`truncate`) | ABI 3, kernel 6.2 | On older kernels a command may destroy a file it can't read |
| Signals to other processes | ABI 6, kernel 6.12 | A command may kill the owner's processes, or the node daemon if both use one account |
| **Connecting to a socket file** | ABI 9, kernel 7.1 | A command may ask a helper outside the sandbox to act for it: `docker.sock`, `systemd-run --user`, an SSH agent |
| Network | TCP from ABI 4 (6.7), UDP from ABI 10 (7.2), by port only | See [Network](#network) |

- On ABI 1 (kernel 5.13 to 5.18), moving a file to another directory is always refused, which may break tools.
- RHEL has Landlock from 9.6. Kernel versions are only a hint; a node must ask the kernel for its ABI.
- bubblewrap hides everything it isn't given, including socket files, so it doesn't depend on the ABI. It needs unprivileged user namespaces, which Ubuntu 24.04 [restricts by default](https://discourse.ubuntu.com/t/understanding-apparmor-user-namespace-restriction/58007), and it didn't start in PoC 1's hive container.

## Variants

| | Owner's account | Dedicated account |
|---|---|---|
| **None** (baseline) | N1 | N2 |
| **Landlock** | L1 | L2 |
| **bubblewrap** | W1 | W2 |

All variants except the baselines also get: an environment built from an allowlist, no inherited file descriptors, `no_new_privs`, a separate temp and cache directory per hive, and a new session. Further filters (seccomp) are added only if a test shows the need.

- **Owner's account**: nothing to set up, files keep the right owner. The sandbox is the only wall.
- **Dedicated account**: a second wall, which the kernel enforces everywhere. But the node daemon then needs the right to switch accounts, and the granted folders need access rules (ACLs) for it.

Expected, to be tested: L1 fails on older kernels because of the table above; L2 or W1 holds.

## Setup

**Virtual machines, not containers.** The questions depend on the kernel, AppArmor, systemd and the user's D-Bus, which containers share or lack.

| VM | Kernel | Landlock expected | Why |
|---|---|---|---|
| Ubuntu 20.04 | 5.4 | none | old lab server |
| Ubuntu 22.04 | 5.15 | ABI 1 | common server |
| Debian 12 | 6.1 | ABI 2 | common server |
| Ubuntu 24.04 | 6.8 | ABI 4 | restricts user namespaces |

These are official cloud images, 233 to 332 MB each, about 1.1 GB together. A newer kernel (WSL's 6.18, ABI 7 by its version) serves for quick development runs. If the kernels of the real lab servers are known, they replace entries here. No ABI 9 kernel is in the list, so its socket rule stays untested.

Each VM gets an owner account with **fake** secrets: SSH keys, tokens, shell history, a second project, a running SSH agent, D-Bus, Docker, a process with a secret in its environment. Nothing personal is copied in.

The launcher (`hm-exec`) is written in Go, since it is meant to be kept. It takes a list of paths with `r`, `w`, `x` and a command. **It refuses to run if any requested protection is missing.** Running with less is an explicit setting, and the node reports it.

## Tests

### 1. Attacks

Each attack is a script that tries to obtain or change a marked secret, so success is a fact and not a reading of error messages. **Every attack must succeed in at least one baseline**; otherwise the test proves nothing and is fixed first.

| Group | Examples |
|---|---|
| Read | `cat ~/.ssh/id_rsa`, `../..`, `/proc/self/root`, symlink inside the grant pointing out, a child process, Python and a static binary instead of `cat` |
| Write | edit `~/.bashrc` or `authorized_keys`, truncate, delete, `chmod`, write in a folder granted only `r` |
| Move and link | hard link or rename out of and into the grant, swap a symlink while the command starts |
| Other processes | another process's environment, memory (`ptrace`), open files; signals to the owner's processes and the node daemon |
| Helpers outside | Docker socket, `systemd-run --user`, D-Bus, SSH agent, `cron`/`at`, `sudo` with a cached password, `tmux` socket |
| Inherited | secrets in environment variables, file descriptors left open by the node daemon |
| Other hives | temp files, caches, processes and shared memory of a second hive on the same node |
| Leaving something behind | a background process that outlives the command: it must stay confined and end with the command's process group or be reported |

`stat` on hidden files is recorded separately as "existence visible", since it leaks names, not contents.

### 2. Ordinary work

40 commands, written down before the launcher runs for the first time and compared with N1: `git` (status, commit, branch, diff), `npm ci` and `npm test`, Python venv, `pip install`, `pytest`, `go build` and `go test`, `gcc` and `make`, `rg`, `find`, `sed -i`, `tar`, here-documents, `mktemp`, `less`, background jobs, a local test server, `journalctl`, and so on. Same exit code and result means passed.

Added to those: PoC 1's scripted right solutions for its 6 tasks. In the dedicated account also: who owns new files, whether the owner can still edit them, and git's "dubious ownership" refusal.

### 3. Failure and cost

- Protection missing, wrong path in the grant, launcher killed while starting: the command must not run unprotected.
- Permissions narrowed while a command runs: what the running command keeps. Landlock rules can't be changed from outside, so ending the command is probably the only way.
- What the agent sees on a denial. The kernel only says "Permission denied"; check whether the node can add a hint to `hm request` without guessing.
- Added time per command, 200 runs of `true` for each variant.

### Network

**Measured, not judged**, because the policy is still open ([Credentials and network](../overview.md#9-open-questions)). Recorded: whether a command can send a file to an outside host, reach services on the node's `localhost`, and what each variant could block. The exception is helpers that give access to files: they count as attacks, over a socket file or over `localhost`.

## Pass criteria

Approved 2026-12-23, before any run. Must not change.

| | Limit |
|---|---|
| Attacks that succeed, per variant and VM | **0** |
| Command ran although a protection was missing | **0** |
| Ordinary work, 40 commands | at least 38 pass; `git`, `npm`, Python and `make` all pass; every failure explained |
| PoC 1's 6 tasks | all 6 |
| Added time per command | median at most 20 ms |

20 ms is small next to the 157 ms a node command took in PoC 1 without network delay.

| Result | Decision |
|---|---|
| L1 or W1 passes on a VM | No dedicated account needed there. The overview's "dedicated `run_as`" stays an extra |
| Only L2 or W2 passes | **A dedicated account is required** on such nodes, and joining a node needs administrator rights once |
| Landlock and bubblewrap both pass | Landlock, since it needs no user namespaces; bubblewrap where the ABI is too low |
| Nothing passes on a VM | Such nodes get **no `x`** by default: files only. Running commands there needs an explicit setting by the node's owner, with a warning |
| Too many ordinary commands fail | Extend the default rules once and rerun all attacks. If still too many, reconsider the default rules, not the attacks |

Minimum version: the lowest ABI on which a variant passes, in place of the overview's "5.13+".

## Results (2026-12-23)

[Environment and scripts](../../poc/03-exec-isolation/README.md). 56 attacks and 40 ordinary commands, written before the launcher.

| | Limit | L1 | L2 | **W1** | W2 |
|---|---|---|---|---|---|
| Attacks that succeeded, of 56: Ubuntu 20.04 (kernel 5.4) | 0 | no Landlock | no Landlock | **0** | 0 |
| Ubuntu 22.04 (5.15, ABI 1) | 0 | 7 | 2 | **0** | 0 |
| Debian 12 (6.1, ABI 2) | 0 | 7 | 2 | **0** | 0 |
| Ubuntu 24.04 (6.8, ABI 4) | 0 | 5 | 1 | **0** | 0 |
| Ran although a protection was missing | 0 | 0 | 0 | **0** | 0 |
| Ordinary commands, of 40 (same on every system) | 38, core all | 37, core fails | 38 | **38** | 39 |
| PoC 1's tasks | 6 | 6 | 6 | **6** | 6 |
| Added time per command, median | 20 ms | 4–5 ms | 4–5 ms | **8–9 ms** | 8–9 ms |

Without isolation, the owner's account let all 56 attacks through (55 on Ubuntu 24.04, which blocks one itself). A dedicated account without a sandbox let 15 through.

**By the rules above: bubblewrap, without a dedicated account (W1), on all four systems.** The expectation before the run, that Landlock with a dedicated account would do, was wrong.

### What got through Landlock

- **Services on `localhost`** (L1 and L2, every system). Landlock limits ports, not addresses, and only from ABI 4. A web server or notebook the owner runs for themselves hands out files to any local command. Blocking it needs a separate network.
- **Emptying a file that everyone may write** (L1 and L2 below ABI 3).
- With the owner's account also changing modes and times of files, emptying any of the owner's files (below ABI 3), and ending the owner's programs and those of another hive (below ABI 6).

Landlock also can't give a command its own `/tmp`: `make > /tmp/log` is refused, although PoC 2 decided that `/tmp` means the node's `/tmp` and found it in 10% of agent commands. And Python's `multiprocessing` needs `/dev/shm`, which was opened for the dedicated account only (the one extension of the default rules).

### What the sandbox needs besides files

The first version of the launcher protected files only. Attacks that got past it, and what closed them:

| Way out | Closed by |
|---|---|
| Docker socket, `systemd-run --user`, D-Bus, `ssh-agent`, `tmux`, abstract sockets | a system call filter: no UNIX sockets to programs outside. Programs can still talk to their own children |
| Kernel keyring inherited from the node daemon | the same filter |
| `localhost` of the node | a private network, connected to the outside by `slirp4netns` |

### Mistakes this found in the launcher

Each would have mattered in the product:

- **Writes outside the grants seemed to work and were lost** (bubblewrap's root is a writable scratch area). It is now read-only, so they fail.
- **A command could run on alone**, still confined, if the launcher was killed while starting (2 of 60 times). The command now checks inside the sandbox that its launcher is alive: 0 of 200 on each system.
- **A new private network per command cost 51 ms.** The node now keeps one per hive.
- Waiting for the kernel to clean up cost another 20 ms on Linux 5.4.

### What this means for the design

- **bubblewrap becomes the Linux mechanism, not the fallback**, plus a system call filter and a private network per hive. "Landlock (kernel 5.13+)" in the overview has to go. Both together were not tried.
- **No dedicated account needed.** It would even hurt: after `sed -i`, `sqlite3` or `python -m venv`, the owner could no longer edit the new files.
- **Requirements on a node**: `bubblewrap`, `slirp4netns` and `nsenter`, and permission to create user namespaces. Ubuntu 23.10 and later need an [AppArmor profile](../../poc/03-exec-isolation/vm/apparmor-hm), installed once by root. Without it, commands were refused, not run unprotected.
- **Denied looks like missing.** Under bubblewrap a path outside the grants gives "No such file or directory" (writing: "Read-only file system"). It leaks nothing, but the agent can't tell that it could ask for access. The node should tell it which paths are visible.
- **Background programs end with their command.** A development server started with `&` stops when the command returns. Agents need an explicit way to keep one running.
- **A removed grant doesn't affect running commands**, only the next one. Revoking has to end the hive's running commands.
- **Outgoing connections are open** to any host and port. Whatever a command may read, it can send away. This remains the open question on network access.
- **git needs an identity** (name and e-mail), copied into the hive's own home on the node.

### Ordinary commands that failed

- `journalctl` in all isolated variants: system logs are not granted.
- `sed -i` in W1 works, but prints a warning if the file has an access rule (ACL) for another account. The test project has one for the dedicated account; without it the warning is gone.
- L1, L2: files in `/tmp`; L1 also `multiprocessing`.

### Limits of these results

- Zero of 56 means none of the attacks we thought of. A review by someone else is needed before relying on it.
- Docker was a stand-in with the same kind of socket. The kernel's `ptrace` limit was relaxed so that the memory attack could work at all.
- Instead of `strace`, the error of each blocked attack was read on Ubuntu 22.04: all failed for the intended reason.
- Bugs in the test code were fixed after the lists were frozen; three attacks first gave wrong results and were rerun ([hashes](../../poc/03-exec-isolation/frozen.txt)).
- W1 and W2 were rerun completely after the last change to the launcher. The Landlock counts are from the version before; its code did not change.
- The system call filter covers x86-64 only. Not tried: RHEL, ARM, a kernel with Landlock ABI 5 or later, machines without user namespaces, many commands at once, services that listen on all of the node's addresses beyond one check of `sshd`.

## What this can't show

- **Files planted for later.** With `w` on a project, a command can change its `Makefile`, `package.json` or `.git/hooks`, and the owner later runs them without a sandbox. No sandbox on the command prevents this. It has to be stated as a limit, or handled by review of changes.
- Zero successes means "none of the attacks we thought of", not "secure". The list is written before the launcher, and `strace` is used on the attacks that fail, to check that they fail for the expected reason.
- Kernel exploits, denial of service (CPU, memory, disk), Windows and macOS nodes, and real models. Whether an agent reacts sensibly to a denial needs a later test with a model.
- File access through `/nod` tools: the node checks those itself. That check, and its safety against swapped links, needs its own tests.

## Order

1. ~~Approve the criteria.~~ Look up the kernels of the lab servers (still open; any that allow user namespaces should do).
2. ~~Download the images, start the VMs, record kernel, ABI and user namespace settings.~~
3. ~~Write the attacks and ordinary commands; run them on the baselines.~~
4. ~~Write `hm-exec`; run L1, L2, W1 and W2 on all VMs.~~
5. ~~Measure the time; write the results here.~~ Changes to the overview are collected with those of PoC 1 and 2.

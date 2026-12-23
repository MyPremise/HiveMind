# PoC 3 environment: isolation of commands on a node

Plan, criteria and results: [docs/poc/03-exec-isolation.md](../../docs/poc/03-exec-isolation.md).

| Part | What |
|---|---|
| `launcher/` | `hm-exec` (Go): runs one command with Landlock or bubblewrap, or refuses |
| `tests/world.py` | the machine around the tests: fake secrets, the owner's programs, a second hive |
| `tests/attacks.py`, `work.py`, `tasks6.py` | 56 attacks, 40 ordinary commands, PoC 1's six tasks |
| `tests/failures.py`, `perf.py` | missing protections, kills, what stays visible, network; added time |
| `vm/` | four virtual machines from official cloud images, on KVM inside Docker |
| `frozen.txt` | hashes of the test lists: before the launcher existed, after each fix, and of the final launcher |

Needs Docker with KVM (on Windows: Docker Desktop with WSL 2 and nested virtualization), about 1 GB of memory and 2.5 GB of disk per VM.
All secrets are made up by the tests; nothing personal is copied into a VM.

```bash
docker build -t hm-poc3-vm vm && docker volume create hm-poc3-vm
docker run --rm -v hm-poc3-vm:/vm -v "$PWD/vm:/s:ro" hm-poc3-vm bash /s/download.sh   # 1.1 GB, checked against the publishers' checksums
bash launcher/build.sh
bash vm/setup.sh u2204          # u2004 u2204 deb12 u2404: install tools and accounts, once
bash full.sh u2204              # everything but the timing; 20.04 without Landlock: full.sh u2004 N1,N2,W1,W2
python report.py results/u2204-*.jsonl
```

Variants: `N` no isolation, `L` Landlock, `W` bubblewrap; `1` the owner's account, `2` a dedicated account.

Remove everything: `docker volume rm hm-poc3-vm hm-poc3-go hm-poc3-gocache` and `docker rmi hm-poc3-vm`.

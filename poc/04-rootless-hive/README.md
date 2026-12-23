# PoC 4 environment: the hive in a rootless Podman container

Plan, criteria and results: [docs/poc/04-rootless-hive.md](../../docs/poc/04-rootless-hive.md).

| Part | What |
|---|---|
| `tests/hive.py` | starts a hive with every protection, checks each one from inside, and removes the hive if one is missing |
| `tests/run.py` | the tests, in parts; one JSON line per check. The attacks of the plan are **not** written |
| `image/` | PoC 1's hives (variants C and D) with tools for ordinary work |
| `vm/` | four virtual machines from official cloud images; three images come from PoC 3's Docker volume |

Needs PoC 1's images (`hm-poc1-hive-c`, `-d`, `hm-poc1-node`) and PoC 3's image and volume (`hm-poc3-vm`). All keys are fake; no login is copied.

```bash
docker volume create hm-poc4-vm && bash prepare.sh          # Debian 13 image (342 MB), then the four VMs
docker build -t hm-poc4-hive image && docker build -t hm-poc4-hive-d -f image/Dockerfile.d image
bash full.sh deb13                                          # u2204 deb12 u2404 deb13; one at a time
```

On a new machine, make what it builds on first, in Git Bash from the repository's root (not yet tried on a fresh machine):

```bash
(cd poc/01-agent-runtimes && for v in c d; do . ./env.sh $v; docker compose build; done)
bash poc/02-routing/route/build.sh
cd poc/03-exec-isolation && export MSYS_NO_PATHCONV=1
docker build -t hm-poc3-vm vm && docker volume create hm-poc3-vm
docker run --rm -v hm-poc3-vm:/vm -v "$(pwd -W)/vm:/s:ro" hm-poc3-vm bash /s/download.sh
```

**Disk:** a VM grows by about 6 GB while its images are loaded; `full.sh` removes them at the end. On Windows, little free memory also makes the page file grow by several GB. The scripts don't start below 5 GB free on drive C, and stop the VM below 3 GB.

Remove everything: `docker volume rm hm-poc4-vm` and `docker rmi hm-poc4-hive hm-poc4-hive-d`.

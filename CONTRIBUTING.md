# Contributing to HiveMind

HiveMind is in early design (see [docs/overview.md](docs/overview.md)). Issues and discussion are welcome.

## Language

Code, comments, commits, PRs and docs are in English.

## Commits: Conventional Commits

```
<type>(<scope>): <summary>

feat(agent): add exec with exit code
fix(mount): handle EOF on large reads
docs: add protocol draft
```

- **Types**: `feat` `fix` `docs` `refactor` `perf` `test` `chore` `ci` `build` `revert`
- **Scopes** (optional): the component, e.g. `agent`, `hive`, `cli`, `proto`, `mount`, `explorer`
- **Breaking change**: `feat!: ...` or a `BREAKING CHANGE:` footer
- Summary in imperative mood, lowercase, no trailing period

Types map to versions: `fix` → patch, `feat` → minor, breaking → major (minor while on 0.x).

## Branches and pull requests

- Trunk-based: `main` is always releasable. Work on short-lived branches such as `feat/agent-exec` or `fix/mount-eof`.
- **Squash merge only.** The PR title becomes the commit message, so it must follow Conventional Commits (checked by CI).
- CI must pass before merging.
- Until the first code lands, docs-only changes may go straight to `main`.

## CI and releases

**Required checks on every PR** (code checks start with the first Go code):

| Check | What it does |
|---|---|
| `pr-title` | PR title follows Conventional Commits |
| `lint` | `golangci-lint` (formatting, `go vet`, ...), and `go mod tidy` leaves no diff |
| `test` | `go test -race ./...` on Linux, Windows and macOS |
| `build` | `goreleaser build --snapshot`: cross-compiles every OS/arch target |
| `vuln` | `govulncheck` on dependencies |

From 0.1.0, an end-to-end job also runs on Linux: Docker Compose starts a hive and two nodes, then checks the `/nod` mount, reads, writes and `hm exec`.

**Scheduled**: CodeQL weekly. Dependabot updates Go modules and GitHub Actions weekly, grouped into one PR.

**Releases**:

1. [release-please](https://github.com/googleapis/release-please) keeps a release PR open with the next version and a `CHANGELOG.md` entry, both derived from the Conventional Commits on `main`.
2. Merging that PR tags `vX.Y.Z`.
3. GoReleaser builds `hm` for Linux, Windows and macOS (amd64 and arm64), publishes checksums with cosign signatures, and attaches everything to a GitHub Release. From 0.1.0 it also pushes the hive image to `ghcr.io/mypremise/hivemind`.

HiveMind ships as one binary, `hm`. See [Distribution](docs/overview.md#distribution).

## Versioning

[SemVer](https://semver.org). The wire protocol between hive and node has its own version, separate from the app version. See the roadmap in [docs/overview.md](docs/overview.md#6-roadmap).

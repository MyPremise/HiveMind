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

- Every PR: PR title check. Once code exists: format, lint and test on Linux, Windows and macOS.
- Releases: pushing a `vX.Y.Z` tag builds binaries for each OS and architecture and publishes a GitHub Release with a generated changelog.
- Dependencies are updated by Dependabot weekly, grouped into one PR.

## Versioning

[SemVer](https://semver.org). The wire protocol between hive and node has its own version, separate from the app version. See the roadmap in [docs/overview.md](docs/overview.md#6-roadmap).

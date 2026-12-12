---
name: repo-setup
description: >
  Set up or audit an owned GitHub repository's security settings, dependency update bot,
  scheduled vulnerability audits, and container pinning. Use when creating or publishing an
  owned repository, adding its first dependency manifest, Dockerfile, or workflow, or auditing
  an owned repo's baseline. For local placement, remotes, forks, workspaces, and T3 projects,
  use repo-workspace.
---

# Repository setup

Apply this baseline to owned GitHub repositories (public or private) once they hold dependencies, containers, or workflows—not to upstream contribution forks, which belong to `repo-workspace` and upstream's tooling. Keep setup proportional to the repo and skip anything that doesn't apply. Commands and snippets: [baseline reference](references/baseline.md).

## GitHub security settings

GitHub leaves most of these off on new repositories. Set them when creating or publishing:

- **Dependabot vulnerability alerts:** enable on every active owned repo, public or private.
- **Secret scanning and push protection:** enable on public repos.
- **Dependabot automated security updates:** enable *only* when Dependabot manages the repo's PRs. Leave off on Renovate-managed repos so the two bots don't open competing PRs.
- **Default branch ruleset (public-facing repos others may consume):** prefer a Repository Ruleset targeting `~DEFAULT_BRANCH` that blocks deletion and force pushes, requires PRs with `0` approving reviews (so solo merges don't deadlock), and requires only stable PR CI checks (never scheduled `audit.yml` runs). Leave Repository Admin bypass off if you want it to catch accidental direct pushes from agents using your token.

## One update bot per ecosystem

Never let Renovate and Dependabot manage the same ecosystem in one repository.

- **Renovate (`.github/renovate.json5`) — default:** multi-ecosystem repos, Dockerfiles/containers, lockfile maintenance, grouped updates, `osvVulnerabilityAlerts`, custom regex managers, or version caps.
- **Dependabot (`.github/dependabot.yml`):** where it fits better—such as `.NET Framework`/NuGet (TFM-aware resolution), GitHub Actions-only repos, or tiny single-dependency repos.
- **Hybrid:** only with strictly disjoint scopes (non-overlapping managers or files).
- **No bot:** pure docs/config repos with no real dependency surface, or repos intentionally tracking a floating upstream branch.

## Renovate defaults and Mend activation

A light starting point is `config:recommended`, `helpers:pinGitHubActionDigests` (plus `docker:pinDigests` when Dockerfiles exist), `vulnerabilityAlerts`, `osvVulnerabilityAlerts`, grouped GitHub Actions, and a quiet routine schedule so security fixes open immediately without daily noise. Validate configs before merging when available: run `renovate-config-validator --strict` with no file argument (passing a path validates it as global config unless `--no-global` is set), and `actionlint` for workflows.

**Mend activation order matters:**

- Keep the GitHub user/org default on **Silent mode** ("Scan Only") so forks, experiments, and Dependabot repos stay quiet.
- **Merge `.github/renovate.json5` onto the default branch first**, then switch the repo to Interactive in Mend (`Silent mode: OFF`, `Automated PRs: ON`, `Require config file: ON`, `Create onboarding PRs: OFF`) and confirm the second **Save Changes** modal (clicking Save alone does not persist).
- Flipping Interactive before the config reaches the default branch can cause Mend to record `disabled-no-config`, mark the repo `disabled`, and ignore pushes until you manually run **Actions → Run Renovate scan** in Mend (or its monthly recheck runs).
- Activation is done only when Mend shows `onboarded` or `activated` (not `disabled`) and GitHub has a warning-free **Dependency Dashboard** issue listing only expected managers.

## Ecosystem traps

- **Bun:** Renovate's Bun extractor does not report locked versions, so vulnerability matching checks the manifest floor. Scope `rangeStrategy: "bump"` to `matchManagers: ["bun"]` so security alerts catch fixes within declared ranges, and rely on `bun audit` for transitives.
- **Platform-bound runtimes:** when a host platform dictates a runtime major (for example, host-bundled Node), cap `allowedVersions` consistently across manifests, Dockerfiles, tool pins, and CI so Renovate doesn't open unusable major bumps.
- **Go:** enable `postUpdateOptions: ["gomodTidy"]`, group Go `toolchain` bumps across files that pin it (keep `matchDepTypes: ["golang"]` separate unless you intentionally want to raise the module's minimum Go version), and disable tightly coupled generated pins (such as `modernc.org/libc` when `modernc.org/sqlite` pins the exact version).
- **Python (`uv`):** Renovate manages `pyproject.toml` and `uv.lock` under `pep621` (not `uv`); use `pep621` in `enabledManagers` or `matchManagers`.
- **Dockerfile tarballs and curated pins:** compiled-from-source tarballs built inside a `Dockerfile` are invisible to language scanners—track them with a `customManagers` regex annotation and update companion checksums on bump. Conversely, in repos with curated engine, CUDA, or hardware-coupled pins, scope `enabledManagers` or ignore those paths so Renovate only touches safe surfaces.

## Scheduled vulnerability audits

For repos with real package or runtime dependencies, run advisory checks on a schedule (for example, daily, staggered off `:00`), on `push` to the default branch scoped to manifest/lockfile/workflow paths, and on `workflow_dispatch`. Keep advisories off `pull_request` so a new upstream CVE alerts on the default branch without blocking unrelated PRs.

- **Default checkers:** `cargo deny check advisories` (Rust), `govulncheck` (Go), `npm`/`pnpm`/`bun audit` (JS/TS), `uv audit --locked` or `pip-audit` (Python), and `dotnet list package --vulnerable --include-transitive` (.NET).
- Keep workflow hygiene tight: top-level `permissions: { contents: read }`, `persist-credentials: false`, explicit `timeout-minutes`, and commit-SHA-pinned Actions.
- After merging a new audit workflow, confirm the `push` run passes and verify after the first scheduled window that the cron trigger actually fired (GitHub Actions can skip the first cycle).
- **`.NET` / NuGet:** restore with `-p:NuGetAuditMode=all` and check the JSON report to verify `nuget.org` was actually queried with no `problems`; a broken feed or local-only source otherwise yields a false green run.

## Containers

- Pin Dockerfile base images and `# syntax=...` build frontends to the multi-arch index or manifest-list digest when available (for example via `crane digest <ref>`), not a single-arch digest from local `docker inspect`.
- When publishing images for downstream GitOps or Compose repos to track via Renovate, publish a moving tag (such as `:latest` or semver) alongside immutable `:sha-...` tags, and have consumers pin `latest@sha256:...`. Renovate will not digest-update an immutable `sha-...@sha256:...` tag.

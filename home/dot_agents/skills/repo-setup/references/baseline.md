# Repository setup commands and snippets

Exact commands and non-obvious snippets for `repo-setup`. Adapt to the repository and drop anything that doesn't apply.

## GitHub security settings

```bash
OWNER_REPO="owner/repo"

# Vulnerability alerts (every active owned repo, public or private)
GH_PAGER=cat gh api -X PUT "repos/${OWNER_REPO}/vulnerability-alerts"

# Secret scanning + push protection (public repos)
GH_PAGER=cat gh api -X PATCH "repos/${OWNER_REPO}" \
  -f 'security_and_analysis[secret_scanning][status]=enabled' \
  -f 'security_and_analysis[secret_scanning_push_protection][status]=enabled'

# Automated security updates: PUT only on Dependabot-managed repos;
# DELETE (or leave off) on Renovate-managed repos.
GH_PAGER=cat gh api -X PUT "repos/${OWNER_REPO}/automated-security-fixes"
# GH_PAGER=cat gh api -X DELETE "repos/${OWNER_REPO}/automated-security-fixes"
```

Verify current state (preserving auth/network errors; HTTP 404 on `automated-security-fixes` or `vulnerability-alerts` means disabled only when the token has repository administration read access):

```bash
(
  set -e
  err=$(mktemp)
  trap 'rm -f "$err"' EXIT
  GH_PAGER=cat gh api "repos/${OWNER_REPO}" \
    --jq '{private, default_branch, admin: .permissions.admin, security_and_analysis}'
  for endpoint in automated-security-fixes vulnerability-alerts; do
    if out=$(GH_PAGER=cat gh api -i "repos/${OWNER_REPO}/${endpoint}" 2>"$err"); then
      echo "--- ${endpoint} ---"
      printf '%s\n' "$out" | awk 'NR==1 || body {print} /^\r?$/ {body=1}'
    elif printf '%s\n' "$out" | head -n 1 | grep -Eq '^HTTP/[^ ]+ 404([[:space:]]|$)'; then
      echo "${endpoint}: HTTP 404 (disabled, or token lacks admin read access)"
    else
      cat "$err" >&2
      if [ -n "$out" ]; then printf '%s\n' "$out" >&2; fi
      exit 1
    fi
  done
)
```

### Default branch ruleset

For public-facing repos others may consume (check existing rulesets first with `GH_PAGER=cat gh api --paginate "repos/${OWNER_REPO}/rulesets"` so you don't create duplicates):

```bash
GH_PAGER=cat gh api -X POST "repos/${OWNER_REPO}/rulesets" --input - <<'EOF'
{
  "name": "Protect default branch",
  "target": "branch",
  "enforcement": "active",
  "bypass_actors": [],
  "conditions": {
    "ref_name": {
      "include": ["~DEFAULT_BRANCH"],
      "exclude": []
    }
  },
  "rules": [
    { "type": "deletion" },
    { "type": "non_fast_forward" },
    {
      "type": "pull_request",
      "parameters": {
        "dismiss_stale_reviews_on_push": false,
        "require_code_owner_review": false,
        "require_last_push_approval": false,
        "required_approving_review_count": 0,
        "required_review_thread_resolution": false
      }
    }
  ]
}
EOF
```

When the repo has stable CI checks that run on every PR, also add a `required_status_checks` entry to `rules` (replace `<pr-check-name>` with the exact check name reported on PRs; `integration_id: 15368` is GitHub Actions only—replace or omit for other apps; never require path-filtered workflows or scheduled `audit.yml` jobs):

```json
{
  "type": "required_status_checks",
  "parameters": {
    "strict_required_status_checks_policy": false,
    "required_status_checks": [
      { "context": "<pr-check-name>", "integration_id": 15368 }
    ]
  }
}
```

## Renovate validation and ecosystem snippets

Validate from the repo root with no file argument (passing a path validates it as global config unless `--no-global` is set):

```bash
npx --yes --package renovate renovate-config-validator --strict
```

Pick only the `packageRules` entries that match the repository:

```json5
{
  packageRules: [
    // Bun: Renovate doesn't extract locked versions, so bump manifest floors on update.
    { matchManagers: ["bun"], rangeStrategy: "bump" },

    // Go: group exact toolchain bumps (not `golang`, which raises the minimum Go version),
    // and disable tightly coupled generated pins.
    { matchManagers: ["gomod"], matchPackageNames: ["modernc.org/libc"], enabled: false },
    { matchManagers: ["gomod"], matchDepTypes: ["toolchain"], groupName: "Go toolchain" },
    { matchManagers: ["dockerfile"], matchPackageNames: ["golang"], groupName: "Go toolchain" },

    // Platform-bound runtime cap (list every file that pins the runtime).
    {
      matchFileNames: ["package.json", "Dockerfile", ".github/workflows/**"],
      matchDepNames: ["node", "@types/node"],
      allowedVersions: "24.x",
    },
  ],
}
```

Top-level options for Go tidying and compiled-from-source Dockerfile tarballs:

```json5
{
  // Go: keep go.mod and go.sum tidy after updates.
  postUpdateOptions: ["gomodTidy"],

  // Dockerfile tarball annotated with:
  //   # renovate: datasource=github-releases depName=org/project
  //   ARG FOO_VERSION=1.2.3
  // Update the companion checksum before merging a bump.
  customManagers: [
    {
      customType: "regex",
      managerFilePatterns: ["/(^|/)Dockerfile$/"],
      matchStrings: [
        "# renovate: datasource=(?<datasource>\\S+) depName=(?<depName>\\S+)\\s+ARG [A-Z0-9_]+_VERSION=(?<currentValue>\\S+)",
      ],
    },
  ],
}
```

## .NET / NuGet feed-verified audit

Restore with full audit mode and verify the JSON report queried `nuget.org` with no `problems` (in `pwsh`):

```powershell
dotnet restore MySolution.sln -p:NuGetAuditMode=all '-warnAsError:NU1900,NU1901,NU1902,NU1903,NU1904,NU1905'
if ($LASTEXITCODE -ne 0) { throw "NuGet restore failed (exit $LASTEXITCODE)." }

# `dotnet list package` honors separate <auditSources> starting with .NET SDK 9.0.300.
$json = dotnet list MySolution.sln package --vulnerable --include-transitive --format json --output-version 1
$json
if ($LASTEXITCODE -ne 0) { throw "NuGet listing failed (exit $LASTEXITCODE)." }
$report = ($json -join "`n") | ConvertFrom-Json
if ($report.version -ne 1 -or -not $report.projects -or $report.problems) {
  throw 'NuGet did not produce a complete vulnerability report.'
}
$nugetFeeds = @('https://api.nuget.org/v3/index.json', 'https://data.nuget.org/v3/index.json')
if (-not ($report.sources | Where-Object { $_ -in $nugetFeeds })) {
  throw 'NuGet did not query a nuget.org advisory source.'
}
$packages = @($report.projects.frameworks.topLevelPackages) + @($report.projects.frameworks.transitivePackages)
if ($packages | Where-Object { $_.vulnerabilities }) {
  throw 'NuGet reported vulnerable packages.'
}
```

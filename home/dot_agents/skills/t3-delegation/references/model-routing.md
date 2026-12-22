# Model routing, review pairings, and operational hygiene

Detailed delegation playbook for cloud-harness T3 Code orchestrators. Loaded alongside `t3-delegation` when choosing subagent models, review pairings, or multi-host routes; keep the always-loaded model table in `AGENTS.md` / `CLAUDE.md` lean.

> **Local `pi` sessions:** This playbook is subordinate to Pi's local-only delegation boundary. Do not delegate to any cloud model named below from a `pi` session unless the user explicitly authorizes that specific cloud provider in the current thread.

## Cross-vendor review pairings & convergence

- **Pick the reviewer by who *wrote* the code, not who is orchestrating.** Parent threads often coordinate another vendor's implementation; verify the actual author before calling a review cross-vendor.
- **Default correctness gate (`gpt-6.3-astra` at `high`):** Fastest and highest-signal blocker-finder across fleet reviews (roughly half the time and tokens of Opus, catching far more lone bugs). Best paired with `claude-opus-5-6` (`high`) on risky stateful, backend, or migration changes where running experiments, mutation tests, or simplification advice matters.
- **Don't use `gemini-4-neon` as the only review gate** (or below `high` for a first review). Neon is useful as a second reader for backup/compatibility checks, and `gemini-helium` (`high`) works for a cheap same-vendor first pass, not a cross-vendor gate.
- **Don't use `gpt-6.2-sol` as a default code reviewer** (kludgey/over-defensive taste).
- **Wording-only / docs edits:** Single-vendor check is enough—don't spend two vendors on comment or copy delta checks.
- **2-round stop rule:** Astra's main review failure mode is non-convergence (finding the next ring of edge cases round after round). After two fix rounds that still produce new blockers, stop patching: simplify, narrow the claim, or escalate to `claude-fable-5-2` for a premise/design check. Re-check only the delta, normally with the reviewer who blocked.

## Small & cheap helper roles

Use smaller models or lower efforts for narrow work instead of burning frontier `high` capacity:

- **Page reading, web fetching, cheap doc scans:** `claude-haiku-5-5` (especially as native Claude subagents).
- **Pure test execution, mechanical ops, pre-approved rollouts, bulk image transcription:** `gpt-6.2-sol` at `low` (16–50k weighted tokens). For agent-relayed deploys, quote the user's authorization explicitly—or use `gemini-4-neon` at `low` if Sol stalls on relayed approval.
- **Parallel research sweeps, codebase scans, release chores, cheap first-pass reviews:** `gemini-helium` at `high`.
- **Fast bounded delta checks:** `medium` on `claude-opus-5-6` or `gemini-4-neon` (not for first-pass Neon review gates).

## Quota, context & concurrency hygiene

- **Rotate long threads before context bloats:** Huge single turns (>50M input) and bloated lead threads dominate weekly quota more than effort settings. Start a fresh thread or checkpoint before `gemini-4-neon` climbs past ~250k context and `claude-opus-5-6` passes ~400k context; split large build/fix batches into reviewable units.
- **Set loop/stop rules on Neon builds:** On long Rust/desktop builds, Neon can re-run identical failing checks, poll (`sleep`/`gh pr checks`), or end a turn while a build is still running. Tell it to wait inside the turn for short commands and report back after three identical failures.
- **Stop retrying after quota exhaustion:** When a run hits a usage limit with a reset timestamp, pause until after reset—don't let watchdogs or overseers retry in a loop.
- **Never use Antigravity's third-party Claude pool as Opus overflow:** It has a separate tiny 5-hour/weekly cap that exhausts in ~11–17 minutes, and some exhausted runs have been marked `completed` with the quota error inside the reply text. Always route Claude models through `claudeAgent`, and read child output before trusting a `completed` status.
- **Avoid long-lived Fable overseers:** Keep `claude-fable-5-2` to bounded premise checks, UX/architecture deadlock breaks, and explicit simplification passes (only use a Fable overseer when explicitly asked, waking it for decisions rather than status).
- **Cap local Spark concurrency at 4–6 agents:** Heavier fan-out collapses throughput on the Sparks. On `spark/GLM-5.3-Flash`, use `high` (not `max`) for polling, avoid threads near ~800K context, and state merge boundaries explicitly. On `spark/Muse-Glimmer-1.5` (`glimmer15-mia`), `xhigh` is free; avoid forced `tool_choice` or `json_schema` (returns HTTP 400).
- **Tight shared allowance:** Shift suitable work to another plan, `gemini-helium` (when Antigravity has headroom), or local Spark models (`spark/Muse-Glimmer-1.5` for repo Q&A and internal architecture review; `spark/GLM-5.3-Flash` for polling and shell loops).
- **Check remote-host availability first:** Not every provider is enabled on every linked machine (for example, `pi`, `opencode-go`, or `cursor` may be absent or unauthenticated on a given host). Always call `orchestrator_capabilities` for the target `environmentId` before routing.

## Platform & safeguard quirks

- **Windows GUI & elevated work:** Antigravity runs in an isolated desktop on Windows and cannot show windows, click apps, or answer UAC prompts—route Windows GUI or elevated tasks to `claudeAgent`.
- **PowerShell PR bodies:** PowerShell backticks corrupt inline Markdown in PR descriptions; pass `--body-file` (or use `pull_request_create`).
- **Pre-start Git / 1Password SSH auth:** Verify SSH/Git auth before fanning out worktree delegations; auth failures cause more failed delegations than model errors.
- **Safeguards & RE:** Firmware/RE subject matter is the real trigger on Codex (`cyberPolicy`) and Claude (announced Opus 4.8 downgrades, or hard blocks on hosts with `switchModelsOnFlag: false`). Keep firmware/RE on `opencode-go/glm-5.3` (paired with a Neon review), local `spark/GLM-5.3-Flash`, or `gemini-4-neon`. For ordinary Codex code reviews, neutral correctness phrasing is cheap insurance against rare false-positive `cyberPolicy` trips.
- **Opus 5.6 caveats (provisional):** Avoid `max` effort (burns quota and degrades quality); don't run parallel heavy builds in one checkout; verify measured claims cross-vendor; avoid delegating user-facing copy; prefer bounded headless delegation over heavy subagent orchestration (weak status disclosure while orchestrating).

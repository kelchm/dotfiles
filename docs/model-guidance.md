# Model guidance & delegation architecture

How this repo structures, calibrates, and deploys model selection and delegation rules across harnesses (`claude`, `codex`, `gemini`/Antigravity, and `pi`).

> **Privacy boundary:** Keep personal subscription fees, account emails/IDs, machine hostnames, private project names, and raw usage counts out of this repo. Record only aggregate relative ratios, public pricing/benchmarks, and generalizable operational guidance.

## Architecture (3-layer progressive disclosure)

To keep always-loaded prompt context lean while still giving orchestrators deep routing rules, guidance is split across three layers:

1. **Always-loaded cloud table (`home/.chezmoitemplates/model-table.md`):** Rendered into `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`, and `~/.gemini/AGENTS.md`. Contains only the compact score table and five core routing rules (~6.2 KB rendered).
2. **Delegation-only playbook (`home/dot_agents/skills/t3-delegation/references/model-routing.md`):** Linked from `t3-delegation/SKILL.md` and loaded only when an agent is delegating or orchestrating. Covers cross-vendor review pairings, the 2-round convergence stop rule, small/helper model roles (`claude-haiku-5-5`, `gpt-6.2-sol` `low`, `gemini-helium` `high`), thread-rotation/quota hygiene, remote-host availability checks, and Windows/platform quirks.
3. **Local Pi boundary (`home/private_dot_pi/private_agent/AGENTS.md.tmpl`):** Omits the cloud model table entirely (~1.7 KB local section) and instructs local Spark sessions to stay on `pi` unless the user explicitly authorizes a specific cloud provider in the current thread. Both `t3-delegation/SKILL.md` and `references/model-routing.md` subordinate cloud routing to Pi's local-only boundary.

Regression checks in `tests/test_profiles.py` verify that cloud harnesses render identical `## Models` sections with zero template-comment leakage, `t3-delegation/references/model-routing.md` deploys alongside `SKILL.md`, and Pi's rendered `AGENTS.md` exposes only the permitted local Spark rows and authorization boundary.

## Scoring rubric

Scores are on a 0–10 scale (higher is better):

- **Intelligence:** Unsupervised problem-solving judgment, anchored to Artificial Analysis Intelligence Index v5.1, Coding Agent Index v2.1 (CAI), and multi-host fleet outcomes.
- **Taste:** Code quality, UI/UX, API design, and copy. User-facing work requires `taste ≥ 7`, and a named weakness in a model's notes (such as copy on Opus 5.6 or first-draft UI/copy on Fable) overrides a passing score.
- **Rapport:** Reading intent, taking steering, and pushing back without lecturing.

## Subscription cost methodology

Effective cost in the table is approximate cost per completed standard-speed `high` delegation (including follow-ups) at full use of the limiting subscription allowance, expressed relative to `gpt-6.2-sol` (`1×`). Use API prices only for metered work.

- **Weighted token metric (`W`):** `fresh input + cache writes + 0.05 × cache reads + 5 × output`, counting each request once. Relative model ordering is cross-checked for stability under `1:0.10:8` and `1:0.025:8`.
- **Cross-model comparison:** Fit one scalar weekly-quota rate per model/pool across fleet reset windows (segmented by reset boundary and plan tier), then cross-check delegation sizes on matched parent threads (weighting parents equally).

### Fleet calibration summary (2026-12-22)

- **Codex (`gpt-6.2-sol`, `gpt-6.3-astra`):** Astra 6.3 drains weekly quota ~2.9–3.0× slower per `W` than Astra 6.2 (flat across a full week, matching OpenAI's [3× included-usage announcement](https://openai.com/index/introducing-gpt-6-3-astra/)) and ~1.8× Sol per `W`. On matched parents at `high`, Astra 6.3 uses ~0.5× Opus 5.5 `W` and ~0.3× Neon `W`, landing at the cheaper end of `≈2×`. Codex `priority` tier burns ~2.5× quota. Note that Codex can spill into credits silently at 100% and reset weekly windows early.
- **Claude (`claude-opus-5-6`, `claude-fable-5-2`):** Opus 5.5 uses ~1.6× Sol `W` and ~0.8× Neon `W` at `high`. Opus 5.6 (released 2026-12-21, same $4/$20 API pricing) tracks at or below Opus 5.5 early, but Anthropic doubled subscription limits 2× through 2027-01-03—**re-measure Claude's quota rate after Jan 3**. Fable 5.2 uses ~1.0× Opus 5.5 `W` on matched parents at ~4–5× Opus per `W` on the shared weekly pool; its [separate weekly cap](https://support.claude.com/en/articles/15424964-claude-fable-models-on-your-plan) tracks near 55–64% of the shared pool (`≈8–9×` own cap, kept conservative at `≈10×` to deter overseer burn).
- **Antigravity (`gemini-4-neon`, `gemini-helium`):** Neon's lower per-`W` weekly meter rate offsets its ~2.5–2.7× Sol median `W` so bounded `high` delegations stay `≈2×`, while long lead/follow-up threads (>250k context) dominate mean spend. Antigravity's third-party Claude pool is small and separate (exhausts in ~11–17 min) and must not be used as Opus overflow. Gemini Helium (released 2026-12-18, $1.50/$7.50 API, half Neon; [announcement](https://antigravity.google/blog/gemini-helium-in-google-antigravity)) stays `≈1×` provisional until measured via before/after `agy usage`.
- **Local Spark (`pi`):** `spark/GLM-5.3-Flash` and `spark/Muse-Glimmer-1.5` (512K) run locally at `0×`.
- **Effort scaling (`xhigh` / `high`):** Neon ~1.9×, Sol ~1.4× on matched parents (higher unmatched on harder PRs), Opus 5.5 ≥2×. Astra 6.3, Opus 5.6, Helium, and Fable still lack matched `xhigh` delegation samples.

## Benchmark & external anchors (2026-12-22)

Source: [Artificial Analysis Coding Agent Index v2.1 (CAI)](https://artificialanalysis.ai/agents/coding-agents) and AA Intelligence Index v5.1 (historical v5 noted where v5.1 is N/A).

| Model | AA Index v5.1 | CAI v2.1 | Assigned Int | Notes / external sources |
|---|---:|---:|---:|---|
| `claude-opus-5-6` | 65 (`max`; 59 `low`/`med`) | 60 | 9 *(prov.)* | FrontierCode 2.0 57.6%, TB 4.1 73%, BenchCAD 65→91. Early external experience (Dec 21–22): [@theo perf/design/CLAUDE.md](https://x.com/theo/status/2135111257858650139), [weaknesses/copy/rapport](https://x.com/theo/status/2135116259197145310), [`max` effort](https://x.com/theo/status/2135155756668477687), [latency](https://x.com/theo/status/2135203607033344110). |
| `claude-fable-5-2` | 62 *(65 v5)* | 58 | 9 | Sole `10` retired: trails Opus 5.6 on benchmarks and Astra on code-level bugs; remains #1 for premise checks, deadlocks, and explicit simplification. |
| `gpt-6.3-astra` | 61 *(64 v5)* | 55 *(54 `high`)* | 9 | Graduated; far higher lone-blocker catch rate than Opus 5.5 on matched fleet review pairs. External: [OpenAI launch](https://openai.com/index/introducing-gpt-6-3-astra/), [Every vibe check](https://every.to/vibe-check/gpt-6-3). |
| `gemini-4-neon` | 59 *(62 v5)* | 59 | 9 | Highest SWE-Atlas-QnA (67.7% `xhigh`) and lowest fleet human-turn friction. |
| `gemini-helium` | 55 (`xhigh`; 50 `high`) | — | 7 *(prov.)* | SWE-sweep 18.9%, TB 4.1 ~60–61.6%. [Antigravity announcement](https://antigravity.google/blog/gemini-helium-in-google-antigravity). |
| `gpt-6.2-sol` | 54 *(57 v5)* | 50 | 7 | Compact `1×` baseline for mechanical ops, rollouts, test runs, and bulk image transcription. |
| `opencode-go/glm-5.3` | *(32 v5)* | 40 | 5 | Zero refusals; default for deep firmware RE paired with Neon review. |
| `spark/Muse-Glimmer-1.5` | 31 | 36 | 5 *(prov.)* | FrontierCode 2.0 25%, DeepSWE 74.1%, TB 4.1 28%, MMMU Pro ~80%. |
| `spark/GLM-5.3-Flash` | 26 *(28 v5)* | ~37 | 4 | FrontierCode 2.0 18%, DeepSWE 63%, TB 4.1 38%. |

*Dropped 2026-12-22:* `cursor` / Grok (X search is handled via MCP; revisit at Grok 4.8).

## Next recalibration triggers

- **After 2027-01-03:** Re-measure `claude-opus-5-6` quota rate once Anthropic's 2× holiday limit promotion ends, and revisit its provisional taste/rapport scores once local UI/copy and interactive-chat miles accumulate.
- **Helium quota check:** Run `agy usage --json` before and after an isolated `gemini-helium` batch to verify the `≈1×` tier.
- **Glimmer coding & multimodal trials:** Update `spark/Muse-Glimmer-1.5` once it has local file-edit and image runs.
- **Grok 4.8:** Re-evaluate whether a `cursor` / Grok row is worth restoring.

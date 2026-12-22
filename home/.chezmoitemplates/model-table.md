{{- /*
Subscription cost tiers, baseline 2026-12-12, fleet-audited 2026-12-22. Keep personal fees, account details, hostnames, project names, and raw usage private.
  Effective cost = monthly fee / estimated delegations per month at full use of the limiting allowance.
  Weighted tokens (W) = fresh input + cache writes + 0.05 × cache reads + 5 × output (order stable under 1:0.10:8 and 1:0.025:8).
  Count each request once; apply fitted quota rates to complete standard-speed T3 delegations (incl. follow-ups), cross-checked on
  matched parent threads (parents weighted equally).

  Relative fleet calibration (Dec 2026):
  - Codex: Astra 6.3 drains weekly quota ~2.9–3.0× slower per W than Astra 6.2 (flat across a full week, matching OpenAI's 3×
    announcement: https://openai.com/index/introducing-gpt-6-3-astra/) and ~1.8× Sol per W. Codex priority tier burns ~2.5× quota.
    On matched parents at high, Astra 6.3 uses ~0.5× Opus 5.5 W and ~0.3× Neon W, landing at ≈2× (cheaper end of tier).
    Note: Codex can silently spill into credits at 100% and reset windows early; segment meter fits by reset boundary and plan tier.
  - Claude: Opus 5.5 uses ~1.6× Sol W and ~0.8× Neon W at high. Opus 5.6 (released 2026-12-21, same $4/$20 API price) looks at or
    below Opus 5.5 early, but Anthropic doubled subscription limits 2× through 2027-01-03—recheck Claude quota rate after Jan 3.
    Fable 5.2 uses ~1.0× Opus 5.5 W on matched parents at ~4–5× Opus per W on the shared pool; its separate weekly cap tracks near
    55–64% of the shared pool (~1.6–1.85× shared -> ≈8–9× own cap; kept conservative at ≈10× to deter overseer burn):
    https://support.claude.com/en/articles/15424964-claude-fable-models-on-your-plan
  - Antigravity: Neon's lower per-W weekly meter rate offsets its ~2.5–2.7× Sol median W so bounded high delegations stay ≈2×,
    while long lead/follow-up threads (>250k ctx) dominate mean spend. Antigravity's third-party Claude pool is tiny and separate
    (exhausts in ~11–17 min); never use as Opus overflow. Gemini Helium (released 2026-12-18, $1.50/$7.50 API, half Neon) stays
    ≈1× provisional until measured via before/after agy usage.
  - Local Spark (pi): GLM-5.3-Flash and Muse-Glimmer-1.5 (512K) are 0×.
  - Effort scaling (xhigh / high): Neon ~1.9×, Sol ~1.4× matched (higher unmatched on harder PRs), Opus 5.5 ≥2×.
    Astra 6.3, Opus 5.6, Helium, and Fable lack matched xhigh delegation samples.

Intelligence reflects unsupervised problem-solving judgment, anchored to AA Intelligence Index v5.1, CAI v2.1, and fleet outcomes:
  https://artificialanalysis.ai/agents/coding-agents (v5 scores noted where v5.1 is N/A)
  Opus 5.6 65 / 60 (max; 59 low/med; FrontierCode 2.0 57.6%, TB 4.1 73%, BenchCAD 65->91) -> 9 (provisional).
  Fable 5.2 62 / 58 (65 v5) -> 9 (sole 10 retired: trails Opus 5.6 on benchmarks and Astra on code-level bugs; still #1 on premise/deadlocks).
  Astra 6.3 61 / 55 (64 v5; 54 CAI high) -> 9 (graduated; far higher lone-blocker catch rate than Opus 5.5 on matched fleet review pairs).
  Neon 59 / 59 (62 v5) -> 9. Sol 54 / 50 (57 v5) -> 7. Helium 55 xhigh / 50 high (SWE-sweep 18.9%, TB 4.1 ~60–61.6%) -> 7 (provisional).
  GLM-5.3 (32 v5) / 40 and Muse-Glimmer-1.5 31 / 36 (FrontierCode 25%, DeepSWE 74.1%, TB 4.1 28%, MMMU Pro ~80%) -> 5.
  GLM-5.3-Flash 26 / ~37 (28 v5, 18% FrontierCode, 63% DeepSWE, 38% TB 4.1) -> 4. Grok dropped 2026-12-22 (X search covered by MCP; revisit 4.8).
  Helium announcement: https://antigravity.google/blog/gemini-helium-in-google-antigravity

Taste and rapport reflect owner judgment, multi-host T3 thread audits, and early external reports where local sample is thin:
  Opus 5.6 early external reports (Theo early-access video + X, Dec 21–22): https://x.com/theo/status/2135111257858650139,
  https://x.com/theo/status/2135116259197145310, https://x.com/theo/status/2135155756668477687, https://x.com/theo/status/2135203607033344110
  Astra 6.3 UI/style: https://openai.com/index/introducing-gpt-6-3-astra/, https://every.to/vibe-check/gpt-6-3
*/ -}}
## Models

The user's assessment as of 2026-12-22 (0–10; higher is better for intelligence, taste, and rapport). Intelligence is how hard a problem a model handles unsupervised; taste covers code quality, UI/UX, API design, and copy; rapport covers reading intent, taking steering, and pushing back without lecturing.

Subscription cost is approximate effective cost per delegation at `high` (monthly fee ÷ monthly plan capacity), relative to Sol (1×). Lower is better; `—` is unknown. Use API prices only for metered work.

| provider      | model                    | cost (high) | intelligence | taste | rapport | notes |
|---------------|--------------------------|-------------|--------------|-------|---------|-------|
| `pi`          | `spark/GLM-5.3-Flash`    | 0×          | 4            | 4     | 5       | Local Spark (private, 1M ctx, no RE refusals). Polling (`high`, not `max`), private/bounded RE, schema decoding. Cap at 4–6 parallel, avoid ~800K ctx, never merge unasked; explicit ID, set `thinking` (`off`/`low`/`high`/`max`). |
| `pi`          | `spark/Muse-Glimmer-1.5` | 0×          | 5            | 5     | 6       | Local 30B multimodal on Spark (private, 512K ctx, text+image). Repo Q&A, synthesis, internal architecture reviews (`xhigh` free). Coding/images untested; inflates severity, can miss premise, no forced `tool_choice`/JSON schema; set `thinking` (`low`–`xhigh`). Provisional. |
| `codex`       | `gpt-6.2-sol`            | 1×          | 7            | 5     | 4       | Mechanical edits, rollouts, dep updates, CI checks, test runs, bulk image transcription. Weak architecture/review taste—avoid for consequential reviews/design. Rigid; over-gates patches, may stall on agent-relayed deploys (quote user auth or use Neon `low`); `cyberPolicy` blocks firmware/RE. |
| `codex`       | `gpt-6.3-astra`          | ≈2×         | 9            | 8     | 9       | Standout bounded UI/UX prototyping (expect iteration), bounded engineering, bug-hunting, research verification, and #1 fast correctness reviewer. High persistence makes it unsafe as an unattended lead on unsettled specs (turns unanswered assumptions into product rules, chases symptoms). Cap review/fix loops at 2 rounds; restate decisions in long threads; weak benchmark repo Q&A; avoid firmware/RE. |
| `opencode`    | `opencode-go/glm-5.3`    | —           | 5            | 5     | 6       | Hosted full GLM; zero refusals—default for deep firmware RE/security, always paired with a Neon review. Long `max` builds take 20–40 min. Weekly caps; efforts `low`/`high`/`max`. |
| `antigravity` | `gemini-helium`          | ≈1×         | 7            | 6     | 7       | Fast Antigravity worker for parallel research, sweeps, release chores, scoped edits, and cheap first-pass reviews (same-vendor as Neon). Keep `high`/`xhigh` when accuracy matters; cross-vendor review fail-closed/health/security code; UI/copy/quota unmeasured. Provisional. |
| `antigravity` | `gemini-4-neon`          | ≈2×         | 9            | 8     | 9       | Everyday interactive driver, systems diagnosis, repo audits, unsticking threads, copy once given framing, bounded ARM RE. Watch for first-pass state/race bugs, over-claimed reports, code bloat, build-order stacks, polling/re-run loops, ending turns mid-build, weaker 3D/vision, and giant-turn quota spikes (rotate before ~250k ctx). |
| `claudeAgent` | `claude-opus-5-6`        | ≈2×         | 9            | 7     | 6       | Hard performance optimization, verifiable builds, complex reviews, migrations, novel visual/3D creativity. Never use for copy; rough visual edges vs. Astra; slower than Astra; weak information hierarchy/status updates when orchestrating; avoid `max` (burns quota and hurts quality); watch for overstated claims, parallel builds in one checkout, and cyber/RE or AI-research safeguards. No `fastMode`. Provisional. |
| `claudeAgent` | `claude-fable-5-2`       | ≈10×        | 9            | 8     | 7       | Best for bounded premise checks, zooming out, breaking UX/architecture deadlocks, and explicit simplification reviews. Weak on first-draft copy/UI and trails Astra on code-level bug finding; measure before acting on perf diagnoses; ask one decision at a time; avoid overseer/watchdog threads. `≈5×` shared / `≈10×` own cap; cyber safeguards. |

- Match the task first. User-facing UI, API design, and copy need `taste ≥ 7`, and a named weakness (e.g., Opus 5.6 copy, Fable first-draft UI/copy) overrides a passing score. Weigh rapport in interactive threads.
- Prefer the lowest fitting cost tier accounting for retries. Use small helpers for narrow work: `claude-haiku-5-5` (native Claude subagents) for page reading, `gpt-6.2-sol` `low` for pure test runs/mechanical rollouts/bulk images, and `gemini-helium` `high` for parallel sweeps. Pick among the `≈2×` tier (`gpt-6.3-astra`, `claude-opus-5-6`, `gemini-4-neon`) by task fit, and reserve `claude-fable-5-2` for premise checks, deadlocks, and explicit simplification.
- Route cross-vendor reviews by who *wrote* the code, not who is orchestrating. Default correctness gate: `gpt-6.3-astra`, paired with `claude-opus-5-6` when tests/mutation checks or simplification matter; don't rely on Neon alone or below `high` on first review. Cap review/fix loops at 2 rounds with new blockers, then simplify or escalate to Fable.
- Start at `high`, lower (`low`/`medium`) for bounded tasks/delta checks; try a better-fit model at `high` before `xhigh` (`~1.4×` Sol, `~1.9×` Neon, `≥2×` Opus 5.5; `xhigh` is free on local Glimmer). Reserve `max`/`ultrathink`/`persistent`, `fastMode`, `serviceTier: priority` (`≈2.5×`), and `ultracode` for explicit requests (avoid Opus 5.6 `max`). Route Claude via `claudeAgent`, never Antigravity's small third-party Claude pool.
- For firmware, RE, binary patching, or security execution, default to `opencode-go/glm-5.3` (paired with Neon review) or local `spark/GLM-5.3-Flash` and `gemini-4-neon`; keep firmware/RE off Codex (`cyberPolicy`) and Claude (announced Opus 4.8 downgrades or hard blocks). Consult `t3-delegation` (`references/model-routing.md`) for full review pairings, thread-rotation/quota hygiene, remote-host availability, and Windows/platform quirks.

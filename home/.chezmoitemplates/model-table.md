{{- /*
Subscription cost tiers, baseline 2026-12-12, updated 2026-12-22. Keep personal fees, account details and raw usage private.
  Effective cost = monthly fee / estimated delegations per month at full use of the limiting allowance.
  Use fleet-wide changes in each subscription meter within a reset period. Count each request once.
  Fit one scalar quota rate per model and pool using fresh input (including cache writes) + 0.05 × cache reads
  + 5 × output. The three token counts are too collinear to price separately; relative model order is stable
  across 1:0.05:5, 1:0.10:8 and 1:0.025:8 weightings.
  Apply fitted rates to complete, standard-speed T3 delegations including follow-ups, cross-checked within
  shared parent threads (weighting parents equally). Subtasks still vary, so use broad tiers.
  Sol, Opus 5.5 and Neon buy similar weighted compute per plan dollar. Sol lands at 1× from token compactness and
  smaller jobs vs. Opus/Neon, and ~2× cheaper per weighted token than Astra 6.3 within Codex.
  The fitted drop from Astra 6.2 is consistent with OpenAI's announced 3× included usage (Plus/Pro/Business):
  https://openai.com/index/introducing-gpt-6-3-astra/ (API prices are unchanged).
  Astra 6.3's observed delegation sample is still small across few projects; recheck after a full Codex week.
  Opus 5.5 and Neon are tied within measurement noise at high.
  Opus 5.6 (released 2026-12-21) keeps Opus 5.5's base API pricing ($4/$20 per MTok, 1M context) and early runs
  are fast/compact at high, so it starts provisionally at ≈2×; recheck against Claude quota meters once fleet volume builds.
  Gemini Helium (released 2026-12-18) is priced at half Neon's API rate ($1.50/$7.50 per MTok, 1M context) with >40%
  fewer output tokens and 54% fewer repeat file reads than Hydrogen, and early practitioner reports of ~35–50% lower
  burn than Neon; provisional ≈1× until measured against Antigravity quota meters.
  Muse-Glimmer-1.5 is co-resident locally on home-lab Sparks (0×; 512K context, 32K server output cap in spark.ts).
  Fable's premium comes from its quota rate, not token verbosity: ≈5× Sol against Claude's shared weekly pool,
  and ≈10× against its separate weekly cap (at most half of Claude's weekly allowance):
  https://support.claude.com/en/articles/15424964-claude-fable-models-on-your-plan
  Effort scaling: Sol (~1.4×) and Neon (~1.9×) hold across means, medians and matched parents.
  Opus 5.5's unweighted mean (~1.3–1.5×) is pulled down by multi-turn high follow-ups; on medians and matched
  parents Opus 5.5 xhigh is roughly 2× or more. Opus 5.6, Helium, Astra 6.3 and Fable lack enough xhigh samples to rate.

Artificial Analysis Coding Agent Index v2.1 (CAI), native harnesses: https://artificialanalysis.ai/agents/coding-agents
  The default of high reflects similar CAI results at high and xhigh for Astra (53.58 and 53.62) and Fable (58.24 and 58.47).
  OpenCode Go GLM-5.3 offers low, high and max in https://models.dev/api.json (opencode-go, glm-5.3).

Intelligence reflects unsupervised problem-solving judgment, anchored to AA Intelligence Index v5.1, CAI v2.1, and fleet outcomes.
  AA Intelligence Index v5.1 / CAI v2.1 (rounded, best tested efforts; historical v5 scores noted where v5.1 is N/A):
  Opus 5.6 65 / 60 (max; 59 at low/medium; FrontierCode 2.0 57.6%, Terminal-Bench 4.1 73%, BenchCAD 65->91) -> 9 (provisional).
  Fable 5.2 62 / 58 (65 on v5) -> 10. Astra 6.3 61 / 55 (64 on v5; 54 CAI at high) -> 9. Neon 59 / 59 (62 on v5) -> 9.
  Opus 5.5 55 / 58 (59 on v5) -> replaced by Opus 5.6 row. Sol 54 / 50 (57 on v5) -> 7.
  Helium 55 (xhigh; 50 at high; SWE-sweep 18.9% vs Hydrogen 13.5%, Terminal-Bench 4.1 ~60–61.6%) -> 7 (provisional).
  GLM-5.3 (32 on v5) / 40, Muse-Glimmer-1.5 31 / 36 (FrontierCode 2.0 25%, SWE-Atlas-QnA 54%, DeepSWE v1.1 74.1%, TB 4.1 28%, MMMU Pro ~80%),
  and Grok 4.6 (31 on v5, 67% DeepSWE) -> 5. GLM-5.3-Flash 26 / ~37 (28 on v5, 18% FrontierCode 2.0, 63% DeepSWE, 38% TB 4.1) -> 4.
  Opus 5.6 and Astra 6.3 stay at 9 (reserving 10 for Fable) because early fleet runs and practitioner reports show
  both still need tighter guardrails than Fable on open-ended unattended work (Astra: https://every.to/vibe-check/gpt-6-3).
  SWE-Atlas-QnA-AA in CAI: Neon xhigh 67.7%, Opus 5.5 max 65.9%, Astra high 49.7%.
  https://artificialanalysis.ai/articles/gpt-6-3-astra-new-number-two-intelligence
  Helium announcement: https://antigravity.google/blog/gemini-helium-in-google-antigravity

Taste and rapport reflect owner judgment, fleet-wide T3 thread audits, and early practitioner reports where local sample is small.
  UI comparisons against 6.2: https://openai.com/index/introducing-gpt-6-3-astra/ and https://flaviocopes.com/gpt-6-3-astra/
  Design variety: https://x.com/MiaAI_lab/status/2131536880562757736
  Working style: https://x.com/MatthewBerman/status/2131467187487752305 and https://x.com/emollick/status/2131471744556802165
  Opus 5.6 early agent quirks (rule-invention, feedback overcorrection, multi-agent gaps, sampled-read claims):
  https://x.com/jjpcodes/status/2135169561490084193, https://x.com/markvalorian/status/2135199728534954037,
  https://x.com/akshdeeps_001/status/2135356412935213241, https://x.com/shaunralston/status/2135134925158547963
  Helium speed/hallucination/security tradeoffs:
  https://x.com/vipinxtwt/status/2134548102279581708, https://x.com/joybyai/status/2134136216329273551,
  https://x.com/M_J_Darad/status/2135127230103908642
*/ -}}
## Models

The user's assessment as of 2026-12-22 (0–10; higher is better for intelligence, taste, and rapport). Intelligence is how hard a problem a model handles unsupervised; taste covers code quality, UI/UX, API design, and copy; rapport covers reading intent, taking steering, and pushing back without lecturing.

Subscription cost is approximate effective cost per delegation at `high` (monthly fee ÷ monthly plan capacity), relative to Sol (1×). Lower is better; `—` is unknown. Use API prices only for metered work.

| provider      | model                    | cost (high) | intelligence | taste | rapport | notes |
|---------------|--------------------------|-------------|--------------|-------|---------|-------|
| `pi`          | `spark/GLM-5.3-Flash`    | 0×          | 4            | 4     | 5       | Local on home-lab Sparks (private, unlimited, 1M context, no RE refusals). Good for watch/polling loops and long shell runs; slow and spins on open-ended debugging. Use this explicit ID, not `default`, and set `thinking` (`off`/`low`/`high`/`max`; T3 defaults to `max`). |
| `pi`          | `spark/Muse-Glimmer-1.5` | 0×          | 5            | 5     | 6       | Local dense 30B multimodal model on home-lab Sparks (private, unlimited, 512K context, text+image). Stronger than Flash for repo Q&A, internal architecture reviews, and bounded code tasks (use `xhigh` freely); slower tok/s and weaker on long shell loops. Use this explicit ID and set `thinking` (`low`/`medium`/`high`/`xhigh`; Pi clamps `max` to `xhigh`). Provisional. |
| `codex`       | `gpt-6.2-sol`            | 1×          | 7            | 5     | 4       | Great for trivial deploys, dependency updates, rollouts, CI/build checks, and mechanical edits. Can spot narrow bugs, but poor architectural taste tends to tangle codebases with kludgey or over-defensive fixes—avoid for consequential reviews or design work. Rigid in chat; `cyberPolicy` blocks on RE. |
| `codex`       | `gpt-6.3-astra`          | ≈2×         | 9            | 9     | 9       | Standout for UI/UX prototyping, bounded engineering, and deep bug-hunting; warm and non-defensive. Early runs show unattended spinning/symptom-chasing, needless hedging, lossy prose rewrites, visual repetition across alternatives, and weak repo Q&A; `cyberPolicy` blocks on RE. Provisional (early, narrow sample). |
| `opencode`    | `opencode-go/glm-5.3`    | —           | 5            | 5     | 6       | Hosted full GLM; trails frontier on general coding with slow tail latency, but reliable on deep firmware RE, security, and repo Q&A with zero refusals. Pair with Neon for writeups. Weekly caps; efforts: `low`, `high`, `max`. |
| `antigravity` | `gemini-helium`          | ≈1×         | 7            | 6     | 7       | Fast, quota-light Antigravity workhorse for parallel research, codebase sweeps, scoped draft edits, and swarm/subagent execution; flags unverified assumptions before editing. Keep at `high` or `xhigh` when factual accuracy matters (hallucinations jump below `high`), review diffs before merge, and avoid for security-sensitive code. Provisional. |
| `antigravity` | `gemini-4-neon`          | ≈2×         | 9            | 8     | 9       | Everyday interactive driver, human-voice copy, repo-wide audits, long-horizon orchestration, unsticking stalled threads, and plain technical explanations; heavy ARM RE verified (rare rephrasable filters). Watch for over-agreeableness (invite pushback), first-pass races/spot-checks, visual polish lagging layout/structure, weaker 3D/vision than Claude, and opening too many PRs at once. |
| `cursor`      | `grok-4.6`               | —           | 5            | 6     | 6       | Grok Build in T3 (`cursor`; legacy `grok` retired). Blunt plain-English reviewer with occasional jargon quirks. Native X search is currently unavailable on Cursor ACP unless an X tool/MCP is present. Skip `grok-4.7` for coding. |
| `claudeAgent` | `claude-opus-5-6`        | ≈2×         | 9            | 8     | 6       | Fast, strong Claude workhorse (replaces Opus 5.5): tops coding/intelligence benchmarks with a major jump in vision/spatial/3D, great for verifiable implementation, complex reviews, audits, and migrations. Lower rapport—watch for rule-invention, wild overcorrection on mild feedback, poor multi-agent awareness, sampled-read claims, `max` quota burn, and cyber/RE downgrades to Opus 4.8. Opus 5.6 has no `fastMode` on `claudeAgent`. Provisional. |
| `claudeAgent` | `claude-fable-5-2`       | ≈10×        | 10           | 9     | 7       | Strongest unsupervised judgment: premise checks, zooming out, distinct designs, and blindspot reviews. Set proportionality caps (can gold-plate narrow bugs or lecture) and avoid long-lived overseers. Uses at most half of Claude's weekly allowance: ≈10× Sol against that cap, ≈5× against the shared pool. Looser on test details than Opus; can downgrade/block cyber turns. |

- Choose models that fit the task first. User-facing work (UI, API design, copy) needs taste ≥ 7, and a note naming a weakness overrides a passing score. Weigh rapport in interactive threads, and keep consequential reviews cross-vendor.
- Prefer the lowest suitable cost tier, accounting for retries; when cost is unknown, choose by task fit. At `≈1×`, use Helium for fast parallel research, sweeps, and scoped draft edits (review before merge; avoid security-sensitive code), and limit Sol to mechanical chores, trivial deploys, dependency updates, and rollouts—do not use Sol as a default reviewer (the ≈2× tier is cheap enough to avoid Sol's code-tangling taste). Brief Codex reviews in neutral correctness terms (security or adversarial phrasing can trip `cyberPolicy`).
- Treat Astra 6.3, Neon, and Opus 5.6 as tied on cost at `high` and pick by task fit from the table: Neon for everyday interactive work, copy, repo Q&A, and scoped orchestration (cap open PRs; pair its code with Astra 6.3 or Opus 5.6 review); Astra 6.3 for UI/UX, bounded engineering, and bug-hunting with explicit scope rails; Opus 5.6 for verifiable implementation, complex coding/reviews, vision/3D work, audits, and migrations (tight specs; prefer headless delegation over open-ended interactive steering).
- Reserve Fable for where cheaper options fall short (premise challenges, distinct designs, deadlocks) with clear proportionality limits.
- Factor in remaining allowance and time to reset. When a shared limit is tight, shift suitable work to another plan, Helium (when Antigravity allowance has room), or local Spark models (`spark/Muse-Glimmer-1.5` for repo Q&A and internal architecture review, `spark/GLM-5.3-Flash` for polling and shell loops); a model-specific cap (like Fable's) can leave other models on that plan available.
- Start at `high` for most work, lower for simple bounded tasks (keep Helium at `high` or `xhigh` when factual accuracy matters). Before `xhigh`, consider a better-fit model in the same tier at `high`—observed `xhigh` uses ~1.4× allowance on Sol, ~1.9× on Neon, and roughly 2× or more on comparable Opus 5.5 tasks (Opus 5.6, Helium, Astra 6.3, and Fable lack enough `xhigh` data; local `spark/Muse-Glimmer-1.5` is `0×`, so `xhigh` is free there).
- Use a supported effort, reserve `max` or higher (including `persistent`, `ultrathink`) for explicit requests (Opus 5.6 `max` burns quota fast), and keep fast mode off unless latency matters or the user asks (`cursor` defaults `fastMode` on for Grok; `claudeAgent` Opus 5.6 has no `fastMode`).
- For firmware, RE, binary patching, or security execution, default to `opencode-go/glm-5.3` (or local `spark/GLM-5.3-Flash` for private/unbounded runs) and `gemini-4-neon` for bounded disassembly and writeups; avoid Codex (`cyberPolicy` blocks) and Claude (silent Opus 4.8 downgrades or blocks).

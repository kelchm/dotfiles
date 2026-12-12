{{- /*
Subscription cost tiers, 2026-12-12. Keep personal fees, account details and raw usage private.
  Effective cost = monthly fee / estimated delegations per month at full use of the limiting allowance.
  Use fleet-wide changes in each subscription meter within a reset period. Count each request once.
  Fit one scalar quota rate per model and pool using fresh input (including cache writes) + 0.05 × cache reads
  + 5 × output. The three token counts are too collinear to price separately; relative model order is stable
  across 1:0.05:5, 1:0.10:8 and 1:0.025:8 weightings.
  Apply fitted rates to complete, standard-speed T3 delegations including follow-ups, cross-checked within
  shared parent threads (weighting parents equally). Subtasks still vary, so use broad tiers.
  Sol, Opus and Neon buy similar weighted compute per plan dollar. Sol lands at 1× from token compactness and
  smaller jobs vs. Opus/Neon, and ~2× cheaper per weighted token than Astra 6.3 within Codex.
  The fitted drop from Astra 6.2 is consistent with OpenAI's announced 3× included usage (Plus/Pro/Business):
  https://openai.com/index/introducing-gpt-6-3-astra/ (API prices are unchanged).
  Astra 6.3's observed delegation sample is still small across few projects; recheck after a full Codex week.
  Opus and Neon are tied within measurement noise at high.
  Fable's premium comes from its quota rate, not token verbosity: ≈5× Sol against Claude's shared weekly pool,
  and ≈10× against its separate weekly cap (at most half of Claude's weekly allowance):
  https://support.claude.com/en/articles/15424964-claude-fable-models-on-your-plan
  Effort scaling: Sol (~1.4×) and Neon (~1.9×) hold across means, medians and matched parents.
  Opus's unweighted mean (~1.3–1.5×) is pulled down by multi-turn high follow-ups; on medians and matched
  parents Opus xhigh is roughly 2× or more. Astra 6.3 and Fable have too few xhigh samples to rate.

Artificial Analysis Coding Agent Index v2.1 (CAI), native harnesses: https://artificialanalysis.ai/agents/coding-agents
  The default of high reflects similar CAI results at high and xhigh for Astra (53.58 and 53.62) and Fable (58.24 and 58.47).
  OpenCode Go GLM-5.3 offers low, high and max in https://models.dev/api.json (opencode-go, glm-5.3).

Intelligence reflects unsupervised problem-solving judgment, anchored to AA Intelligence Index v5, CAI, and fleet outcomes.
  Intelligence Index / CAI (rounded, best tested efforts):
  Fable 65 / 58 -> 10. Astra 64 / 55 (max; 61 / 54 at high), Neon 62 / 59, and Opus 59 / 58 -> 9. Sol 57 / 50 -> 7.
  GLM 32 / 40 and Grok 4.6 (31, 67% DeepSWE) -> 5. Flash (28, 63% DeepSWE) -> 4.
  Astra stays at 9 (reserving 10 for Fable) because early fleet runs and practitioner reports show it still needs
  tighter guardrails than Fable on open-ended unattended work: https://every.to/vibe-check/gpt-6-3
  SWE-Atlas-QnA-AA in CAI: Neon xhigh 67.7%, Opus max 65.9%, Astra high 49.7%.
  https://artificialanalysis.ai/articles/gpt-6-3-astra-new-number-two-intelligence

Taste and rapport reflect owner judgment and fleet-wide T3 thread audits (Astra 6.3 remains early).
  UI comparisons against 6.2: https://openai.com/index/introducing-gpt-6-3-astra/ and https://flaviocopes.com/gpt-6-3-astra/
  Design variety: https://x.com/MiaAI_lab/status/2131536880562757736
  Working style: https://x.com/MatthewBerman/status/2131467187487752305 and https://x.com/emollick/status/2131471744556802165
*/ -}}
## Models

The user's assessment as of 2026-12-12 (0–10; higher is better for intelligence, taste, and rapport). Intelligence is how hard a problem a model handles unsupervised; taste covers code quality, UI/UX, API design, and copy; rapport covers reading intent, taking steering, and pushing back without lecturing.

Subscription cost is approximate effective cost per delegation at `high` (monthly fee ÷ monthly plan capacity), relative to Sol (1×). Lower is better; `—` is unknown. Use API prices only for metered work.

| provider      | model                 | cost (high) | intelligence | taste | rapport | notes |
|---------------|-----------------------|-------------|--------------|-------|---------|-------|
| `pi`          | `spark/GLM-5.3-Flash` | 0×          | 4            | 4     | 5       | Local on home-lab Sparks (private, unlimited, no RE refusals). Good for watch/polling loops; slow and spins on open-ended debugging. Use this explicit ID, not `default`, and set effort (`low`/`high`/`max`; T3 defaults to `max`). |
| `codex`       | `gpt-6.2-sol`         | 1×          | 7            | 5     | 4       | Great for trivial deploys, dependency updates, rollouts, CI/build checks, and mechanical edits. Can spot narrow bugs, but poor architectural taste tends to tangle codebases with kludgey or over-defensive fixes—avoid for consequential reviews or design work. Rigid in chat; `cyberPolicy` blocks on RE. |
| `codex`       | `gpt-6.3-astra`       | ≈2×         | 9            | 9     | 9       | Standout for UI/UX prototyping, bounded engineering, and deep bug-hunting; warm and non-defensive. Early runs show unattended spinning/symptom-chasing, needless hedging, lossy prose rewrites, visual repetition across alternatives, and weak repo Q&A; `cyberPolicy` blocks on RE. Provisional (early, narrow sample). |
| `opencode`    | `opencode-go/glm-5.3` | —           | 5            | 5     | 6       | Hosted full GLM; trails frontier on general coding with slow tail latency, but reliable on deep firmware RE, security, and repo Q&A with zero refusals. Pair with Neon for writeups. Weekly caps; efforts: `low`, `high`, `max`. |
| `antigravity` | `gemini-4-neon`       | ≈2×         | 9            | 8     | 9       | Everyday interactive driver, human-voice copy, repo-wide audits, long-horizon orchestration, unsticking stalled threads, and plain technical explanations; heavy ARM RE verified (rare rephrasable filters). Watch for over-agreeableness (invite pushback), first-pass races/spot-checks, visual polish lagging layout/structure, weaker 3D/vision than Claude, and opening too many PRs at once. |
| `cursor`      | `grok-4.6`            | —           | 5            | 6     | 6       | Grok Build in T3 (`cursor`; legacy `grok` retired). Blunt plain-English reviewer with occasional jargon quirks. Native X search is currently unavailable on Cursor ACP unless an X tool/MCP is present. Skip `grok-4.7` for coding. |
| `claudeAgent` | `claude-opus-5-5`     | ≈2×         | 9            | 7     | 8       | Thorough on verifiable implementation, migrations, repros, mutation-tested reviews, and delete-only cleanup. Weak on copy and visual taste; can tunnel-vision in debugging or spin on minor feedback. Can silently downgrade cyber/RE turns to Opus 4.8. |
| `claudeAgent` | `claude-fable-5-2`    | ≈10×        | 10           | 9     | 7       | Strongest unsupervised judgment: premise checks, zooming out, distinct designs, and blindspot reviews. Set proportionality caps (can gold-plate narrow bugs or lecture) and avoid long-lived overseers. Uses at most half of Claude's weekly allowance: ≈10× Sol against that cap, ≈5× against the shared pool. Looser on test details than Opus; can downgrade/block cyber turns. |

- Choose models that fit the task first. User-facing work (UI, API design, copy) needs taste ≥ 7, and a note naming a weakness overrides a passing score. Weigh rapport in interactive threads, and keep consequential reviews cross-vendor.
- Prefer the lowest suitable cost tier, accounting for retries; when cost is unknown, choose by task fit. Limit Sol to mechanical chores, trivial deploys, dependency updates, and rollouts—do not use it as a default reviewer (the ≈2× tier is cheap enough to avoid Sol's code-tangling taste). Brief Codex reviews in neutral correctness terms (security or adversarial phrasing can trip `cyberPolicy`).
- Treat Astra 6.3, Neon, and Opus as tied on cost at `high` and pick by task fit from the table: Neon for everyday interactive work, copy, repo Q&A, and scoped orchestration (cap open PRs; pair its code with Astra 6.3 or Opus review); Astra 6.3 for UI/UX, bounded engineering, and bug-hunting with explicit scope rails; Opus for verifiable implementation, audits, and migrations.
- Reserve Fable for where cheaper options fall short (premise challenges, distinct designs, deadlocks) with clear proportionality limits.
- Factor in remaining allowance and time to reset. When a shared limit is tight, shift suitable work to another plan or local Flash; a model-specific cap (like Fable's) can leave other models on that plan available.
- Start at `high` for most work, lower for simple bounded tasks. Before `xhigh`, consider a better-fit model in the same tier at `high`—observed `xhigh` uses ~1.4× allowance on Sol, ~1.9× on Neon, and roughly 2× or more on comparable Opus tasks (Astra 6.3 and Fable lack enough `xhigh` data).
- Use a supported effort, reserve `max` or higher (including `persistent`) for explicit requests, and keep fast mode off unless latency matters or the user asks (`cursor` defaults `fastMode` on for Grok).
- For firmware, RE, binary patching, or security execution, default to `opencode-go/glm-5.3` (or local `spark/GLM-5.3-Flash` for private/unbounded runs) and `gemini-4-neon` for bounded disassembly and writeups; avoid Codex (`cyberPolicy` blocks) and Claude (silent Opus 4.8 downgrades or blocks).

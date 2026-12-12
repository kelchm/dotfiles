{{- /*
Subscription cost tiers, 2026-12-12. Keep personal fees, account details and raw usage private.
  Effective cost = monthly fee / estimated delegations per month at full use of the limiting allowance.
  Use fleet-wide changes in each subscription meter within a reset period. Count each request once.
  Fit one quota rate per model and pool using fresh input (including cache writes) + 0.05 × cache reads
  + 5 × output. These are assumed weights. The three token counts move too closely together to price separately.
  Apply that rate to complete, standard-speed T3 delegations, including follow-ups. Compare models at high
  within shared parent threads, weighting parents equally. Subtasks differ, so use broad tiers.
  Sol tends to use fewer tokens. Opus and Neon are close. Fable's premium over Opus comes mainly from
  its quota rate. Use Opus as the bridge to Sol for Fable's own cap and the shared Claude pool.
  https://support.claude.com/en/articles/15424964-claude-fable-models-on-your-plan
  Astra 6.3 has little overlap with the others. Recheck after a full Codex week across varied projects.
  Effort comparisons reflect the assignments each setting received. Revisit after plan or model changes.

Artificial Analysis Coding Agent Index v2.1 (CAI), native harnesses: https://artificialanalysis.ai/agents/coding-agents
  The default of high reflects similar CAI results at high and xhigh for Astra (53.58 and 53.62) and Fable (58.24 and 58.47).
  OpenCode Go GLM-5.3 offers low, high and max in https://models.dev/api.json (opencode-go, glm-5.3).

Intelligence reflects the owner's judgment, anchored primarily to AA Intelligence Index v5. CAI helps identify task-specific strengths.
  Astra's provisional 10 reflects its general reasoning and early use. Both peak scores below are at max. At high it scores 61 / 54.
  Intelligence Index / CAI (rounded, best tested efforts):
  Fable 65 / 58 and Astra 64 / 55 -> 10. Neon 62 / 59 and Opus 59 / 58 -> 9. Sol 57 / 50 -> 8.
  GLM 32 / 40 and Grok 4.6 (31, 67% DeepSWE) -> 5. Flash (28, 63% DeepSWE) -> 4.
  SWE-Atlas-QnA-AA in CAI: Neon xhigh 67.7%, Opus max 65.9%, Astra high 49.7%.
  https://artificialanalysis.ai/articles/gpt-6-3-astra-new-number-two-intelligence

Taste and rapport are the owner's judgment. Astra's first impressions are provisional.
  UI comparisons against 6.2: https://openai.com/index/introducing-gpt-6-3-astra/ and https://flaviocopes.com/gpt-6-3-astra/
  Design variety: https://x.com/MiaAI_lab/status/2131536880562757736
  Working style: https://x.com/MatthewBerman/status/2131467187487752305 and https://x.com/emollick/status/2131471744556802165
*/ -}}
## Models

The user's assessment as of 2026-12-12. Higher scores are better for intelligence, taste, and rapport (0–10). Intelligence measures how hard a problem the model can handle unsupervised. Taste covers code quality, UI/UX, API design, and copy. Rapport covers how well it reads intent, takes steering, and pushes back without lecturing.

For subscriptions, effective cost is the monthly fee divided by the number of delegations the plan can cover per month at `high`. Tiers are approximate. Lower is better, with Sol at 1×. A dash means unknown. Use API prices only for metered work.

| provider      | model                 | cost (high) | intelligence | taste | rapport | notes |
|---------------|-----------------------|-------------|--------------|-------|---------|-------|
| `pi`          | `spark/GLM-5.3-Flash` | 0×          | 4            | 4     | 5       | Runs locally on the home-lab Sparks so nothing it reads leaves the network; unlimited and won't refuse security/RE work. Use this explicit model ID rather than `pi`'s `default` alias. Slow on large tasks. |
| `codex`       | `gpt-6.2-sol`         | 1×          | 8            | 5     | 4       | Good for mechanical edits and quick sanity checks on focused diffs. Can be rigid in chat and leave code rough around the edges. |
| `codex`       | `gpt-6.3-astra`       | ≈2×         | 10           | 9     | 10      | Top pick for UI/UX and demanding interactive work. Provisional cost tier until we see a full week of varied use. Can repeat a visual style across alternatives. Trails Neon and Opus on repo Q&A. |
| `opencode`    | `opencode-go/glm-5.3` | —           | 5            | 5     | 6       | Hosted full GLM; trails frontier on general coding and runs slow, but punches well above its tier on security, auditing, RE, and repo Q&A without cloud-filter refusals. OpenCode Go has weekly caps. Available efforts are `low`, `high`, and `max`. |
| `antigravity` | `gemini-4-neon`       | ≈2×         | 9            | 8     | 10      | Easy to steer when talking through tradeoffs. Strong at natural copy and answering questions across a repo. Weaker than Claude on 3D and vision. |
| `cursor`      | `grok-4.6`            | —           | 5            | 6     | 6       | Grok Build in T3. Check the active provider ID and native X search availability for X research. Blunt, plain-English reviewer with occasional jargon quirks. |
| `claudeAgent` | `claude-opus-5-5`     | ≈2×         | 9            | 8     | 8       | Thorough on migrations, repros, and audits. Can over-check details or spin on minor feedback. Can silently downgrade cyber/RE turns to Opus 4.8. |
| `claudeAgent` | `claude-fable-5-2`    | ≈10×        | 10           | 9     | 7       | Strong at challenging a premise, exploring distinct design directions, and carrying an open-ended brief independently. Looser on test details than Opus. Fable can use half of Claude's weekly allowance. Its cost is ≈10× Sol against that cap or ≈5× against the shared pool. Can silently downgrade/block cyber turns. |

- First choose models that can do the work well. User-facing work, including UI, API design, and copy, needs taste of at least 7. Weigh rapport in interactive threads. Keep consequential reviews cross-vendor.
- Prefer the lowest suitable cost tier, allowing for likely retries. Use Sol for mechanical edits, focused diffs, and quick sanity checks. When costs are unknown, choose by task fit.
- Treat Astra, Neon, and Opus as tied at `high`. Prefer Astra for UI/UX, demanding interactive work, and difficult engineering. Choose Neon for everyday discussion, repo-wide questions, and independent review of Codex work. Favor Opus for detail-heavy implementation with clear tests, audits, repros, and large migrations.
- Reserve Fable for cases where less costly options fall short, such as a design that needs a fresh direction or a stalled judgment call without a clear test.
- Account for remaining allowance and time to reset. If a shared limit is tight, move suitable work to another plan or local Flash. A model-specific cap can leave other models on that plan available.
- Start at `high` for most work. Use lower effort for simple tasks. Before choosing `xhigh` for complex work or intensive verification, compare other models at `high`. Observed `xhigh` work used roughly a third more allowance on Sol and Opus and about twice as much on Neon. Astra 6.3 and Fable have too little data for reliable multipliers.
- Choose a supported effort. Reserve `max` or higher (including `persistent`) for explicit requests. Keep fast mode off unless latency matters or the user asks.
- For firmware, reverse engineering, binary patching, or security execution, default to `opencode-go/glm-5.3` (or `pi` `spark/GLM-5.3-Flash` when data must stay local or runs are unbounded, and `gemini-4-neon` for bounded work, noting heavy cyber is unverified). OpenAI Codex trips hard mid-run `cyberPolicy` blocks on disassembly/RE and security-flavored phrasing, and Anthropic can silently downgrade cyber turns to Opus 4.8 or hard-block live firmware/security sessions.

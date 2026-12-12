{{- /*
Effective cost, 2026-12-12. Compare monthly fee / typical tasks per month at full utilization.
  Estimated tasks per month = 4.35 / fraction of the limiting weekly allowance used per task.
  Use the median completed, standard-speed first turn of a T3 delegation at each effort as a task proxy.
  Exclude follow-ups, incomplete token records and nested agents. Different assignments make close calls unreliable.
  Express cost relative to Sol high. Keep personal fees, raw usage and account details out of this file.
  Codex: use single-model intervals between weekly meter readings at most two minutes apart, within one reset.
  Approximate each turn's share of interval usage by elapsed time. Use the Astra 6.3 meter with 6.2 task sizes until enough 6.3 delegations land.
  Claude: Fable's meter covers half the shared week. Subtract its contribution from shared usage to estimate Opus.
  https://support.claude.com/en/articles/15424964-claude-fable-models-on-your-plan
  For Codex and Claude, estimate a turn's share of recorded work separately from fresh input (including cache writes),
  cache reads and output. Take the median of those three shares and multiply by the measured allowance change.
  Neon: extrapolate from smaller-plan Antigravity quota measurements. One weekly point covers roughly 8M input tokens
  with cache reads weighted at 0.05 and output at 5 relative to uncached input.
  https://www.subvalue.app/plans/google-ai-ultra-5x/ and https://www.subvalue.app/plans/google-ai-ultra-20x/
  Sol and Fable have fewer than ten xhigh delegations each. Round Fable xhigh to one significant digit.
  Recheck after allowance changes. Shared-plan rows are alternatives, never additive.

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

Effective cost = monthly subscription fee ÷ estimated tasks the plan covers per month with that model and effort. Use included allowances for this comparison, never API prices. Lower is better. Sol at `high` is 1×. Models on the same plan share capacity. † marks a proxy or small sample. A dash means unknown and N/A means unsupported.

| provider      | model                 | cost (high) | cost (xhigh) | intelligence | taste | rapport | notes |
|---------------|-----------------------|-------------|--------------|--------------|-------|---------|-------|
| `pi`          | `spark/GLM-5.3-Flash` | 0×          | 0×           | 4            | 4     | 5       | Runs locally on the home-lab Sparks so nothing it reads leaves the network; unlimited and won't refuse security/RE work. Use this explicit model ID rather than `pi`'s `default` alias. Slow on large tasks. |
| `codex`       | `gpt-6.2-sol`         | 1×          | 1.6×†        | 8            | 5     | 4       | Good for mechanical edits and quick sanity checks on focused diffs. Can be rigid in chat and leave code rough around the edges. |
| `codex`       | `gpt-6.3-astra`       | 5.6×†       | 8.9×†        | 10           | 9     | 10      | Provisional top pick. Cost uses 6.2 task sizes. Excellent UI/UX and at least as enjoyable to work with as Neon. Can repeat a visual style across alternatives. Trails Neon and Opus on repo Q&A. |
| `opencode`    | `opencode-go/glm-5.3` | —           | N/A          | 5            | 5     | 6       | Hosted full GLM; trails frontier on general coding and runs slow, but punches well above its tier on security, auditing, RE, and repo Q&A without cloud-filter refusals. OpenCode Go has weekly caps. Available efforts are `low`, `high`, and `max`. |
| `antigravity` | `gemini-4-neon`       | 0.9×†       | 1.7×†        | 9            | 8     | 10      | Cost extrapolated from a smaller plan. Easy to steer when talking through tradeoffs. Strong at natural copy and answering questions across a repo. Weaker than Claude on 3D and vision. |
| `cursor`      | `grok-4.6`            | —           | —            | 5            | 6     | 6       | Grok Build in T3. Check the active provider ID and native X search availability for X research. Blunt, plain-English reviewer with occasional jargon quirks. |
| `claudeAgent` | `claude-opus-5-5`     | 1.2×        | 2.5×         | 9            | 8     | 8       | Thorough on migrations, repros, and audits. Can over-check details or spin on minor feedback. Can silently downgrade cyber/RE turns to Opus 4.8. |
| `claudeAgent` | `claude-fable-5-2`    | 23×         | 50×†         | 10           | 9     | 7       | Strong at challenging a premise, exploring distinct design directions, and carrying an open-ended brief independently. Looser on test details than Opus. The estimate already includes its cap of half the shared Claude allowance. Can silently downgrade/block cyber turns. |

- Choose a model and effort together. First require the skills and judgment the task needs. User-facing work, including UI, API design, and copy, needs taste of at least 7. Weigh rapport in interactive threads. Keep consequential reviews cross-vendor.
- Among options that meet those requirements, minimize effective cost including likely retries. Task mixes vary, so treat close estimates as ties. For ties or unknown costs, choose by task fit, then intelligence and taste.
- Neon is a good fit for everyday discussion, repo-wide questions, and independent review of Codex work. Use Sol for focused checks when a Codex reviewer fits. Favor Opus for detail-heavy implementation with clear tests, audits, repros, and large migrations.
- Choose Astra for demanding interactive work, UI/UX, and difficult engineering where its judgment or visual quality matters. Reserve Fable for cases where less costly options fall short, such as repeated design ideas or a stalled judgment call without a clear test.
- Adjust for known limits and time to reset. If a shared allowance runs low, move suitable work to another plan or local Flash. A model-specific cap can leave other models on that plan available.
- Keep fast mode off unless latency matters or the user asks. Start with `high` for most work. Before choosing `xhigh`, compare other models at `high`. Use `xhigh` only where supported and justified by complexity or verification needs. Lower effort is fine for simple, bounded tasks. Use `max` or higher (including `persistent`) only on explicit request.
- For firmware, reverse engineering, binary patching, or security execution, default to `opencode-go/glm-5.3` (or `pi` `spark/GLM-5.3-Flash` when data must stay local or runs are unbounded, and `gemini-4-neon` for bounded work, noting heavy cyber is unverified). OpenAI Codex trips hard mid-run `cyberPolicy` blocks on disassembly/RE and security-flavored phrasing, and Anthropic can silently downgrade cyber turns to Opus 4.8 or hard-block live firmware/security sessions.

{{- /*
Score notes, 2026-12-12. Subscription headroom changes with use and resets.
  T3 token counts and benchmark API prices cannot establish how much of a plan a task consumes.
  Keep personal usage snapshots out of the shared instructions.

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

The user's assessment as of 2026-12-12. Higher scores are better on a 0–10 scale. Intelligence measures how hard a problem the model can handle unsupervised. Taste covers code quality, UI/UX, API design, and copy. Rapport covers how well it reads intent, takes steering, and pushes back without lecturing.

| provider      | model                 | intelligence | taste | rapport | notes |
|---------------|-----------------------|--------------|-------|---------|-------|
| `pi`          | `spark/GLM-5.3-Flash` | 4            | 4     | 5       | Runs locally on the home-lab Sparks so nothing it reads leaves the network; unlimited and won't refuse security/RE work. Use this explicit model ID rather than `pi`'s `default` alias. Slow on large tasks. |
| `codex`       | `gpt-6.2-sol`         | 8            | 5     | 4       | Good for mechanical edits and quick sanity checks on focused diffs. Can be rigid in chat and leave code rough around the edges. |
| `codex`       | `gpt-6.3-astra`       | 10           | 9     | 10      | Provisional top pick. Excellent UI/UX and at least as enjoyable to work with as Neon. Can repeat a visual style across alternatives. Trails Neon and Opus on repo Q&A. |
| `opencode`    | `opencode-go/glm-5.3` | 5            | 5     | 6       | Hosted full GLM; trails frontier on general coding and runs slow, but punches well above its tier on security, auditing, RE, and repo Q&A without cloud-filter refusals. OpenCode Go has weekly caps. Available efforts are `low`, `high`, and `max`. |
| `antigravity` | `gemini-4-neon`       | 9            | 8     | 10      | Especially easy to steer when talking through tradeoffs. Strong at natural copy and answering questions across a repo. Weaker than Claude on 3D and vision. |
| `cursor`      | `grok-4.6`            | 5            | 6     | 6       | Grok Build in T3. Check the active provider ID and native X search availability for X research. Blunt, plain-English reviewer with occasional jargon quirks. |
| `claudeAgent` | `claude-opus-5-5`     | 9            | 8     | 8       | Thorough on migrations, repros, and audits. Typically uses less of the Claude allowance than Fable. Can over-check details or spin on minor feedback. Can silently downgrade cyber/RE turns to Opus 4.8. |
| `claudeAgent` | `claude-fable-5-2`    | 10           | 9     | 7       | Strong at challenging a premise, exploring distinct design directions, and carrying an open-ended brief independently. Looser on small details and test harnesses than Opus. Can silently downgrade/block cyber turns. |

- Default to `gpt-6.3-astra` for interactive work, UI/UX, and difficult engineering. Consider Sol for routine headless work. Keep consequential reviews cross-vendor.
- Let task-specific strengths override the scores. Prefer Neon for repo-wide questions and independent review of Codex work, Opus for detail-heavy implementation with clear tests, audits, repros, and large migrations, and Fable for a fresh design direction, a judgment call without a clear test, or a thread stuck on nitpicks.
- Anything user-facing, including UI, API design, and copy, needs taste of at least 7. Weigh rapport in interactive threads. For work that ships, break close calls on intelligence first, then taste.
- Use known subscription limits and time to reset to choose among suitable models. If a shared allowance runs low, move work to another plan or local Flash. If only one model hits its cap, another on the same plan may still fit. Use the task defaults for the remaining options. Leave unknown limits out of the decision. Consider API prices only for metered work.
- Keep fast mode off unless latency matters or the user asks. Use `high` for most work and `xhigh` when complexity or verification warrants it. Lower effort is fine for simple, bounded tasks. Use `max` or higher (including `persistent`) only on explicit request.
- For firmware, reverse engineering, binary patching, or security execution, default to `opencode-go/glm-5.3` (or `pi` `spark/GLM-5.3-Flash` when data must stay local or runs are unbounded, and `gemini-4-neon` for bounded work, noting heavy cyber is unverified). OpenAI Codex trips hard mid-run `cyberPolicy` blocks on disassembly/RE and security-flavored phrasing, and Anthropic can silently downgrade cyber turns to Opus 4.8 or hard-block live firmware/security sessions.

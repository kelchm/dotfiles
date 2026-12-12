{{- /*
Score notes, 2026-12-12. Published costs take precedence over estimates.
Artificial Analysis Coding Agent Index v2.1 (CAI), native harnesses: https://artificialanalysis.ai/agents/coding-agents
Cost = round(10 * (1 - USD per task / 15.47)). Compare like efforts. Local Flash has no API charge.
  high / xhigh: Sol $0.76 / $0.90, Astra $2.15 / $3.35, Neon unavailable / $6.86, Fable $7.51 / $15.47.
  CAI only lists Opus ($12.61) and OpenCode GLM ($5.41) at max. Grok 4.6 has no CAI result.
  Astra (CAI / USD per task): low 34 / $0.52, medium 50 / $1.05, high 53.58 / $2.15, xhigh 53.62 / $3.35, max 55.29 / $6.20.
  Fable high scores 58 at $7.51, xhigh 58 at $15.47, max 56 at $44.22. Subscription limits and OpenCode Go caps are separate.

For gaps, estimate relative cost from T3 opening turns (2026-10-28 through 2026-12-12 06:00 UTC).
  Use completed first turns at explicit high or xhigh, standard speed. Exclude partial counts, subagent usage and conflicting model IDs.
  Price uncached input, cache reads, writes (1h for Claude) and output at standard API rates. Count reasoning once.
  For missing Grok counts, match the T3 usage cache by native session and run time. Its input count already excludes cache reads.
  Average machine medians weighted by opening count for each model and effort. This keeps long conversations from dominating.
  Scale to CAI using the median ratio of CAI cost to that average across overlapping cells with at least five openings (1.67x).
  Round on the same scale as above. Different task mixes make small differences unreliable. GLM high and Grok xhigh have thin samples.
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

The user's assessment as of 2026-12-12. Higher is better on all scales. Cost runs from $0 (10) to $15.47 (0) per task on the Artificial Analysis Coding Agent Index. ≈ marks rough estimates from T3 usage calibrated to that scale. N/A means the effort is unavailable. Intelligence measures how hard a problem the model can handle unsupervised. Taste covers code quality, UI/UX, API design, and copy. Rapport covers how well it reads intent, takes steering, and pushes back without lecturing.

| provider      | model                 | cost (high) | cost (xhigh) | intelligence | taste | rapport | notes |
|---------------|-----------------------|-------------|--------------|--------------|-------|---------|-------|
| `pi`          | `spark/GLM-5.3-Flash` | 10          | 10           | 4            | 4     | 5       | Runs locally on the home-lab Sparks so nothing it reads leaves the network; unlimited and won't refuse security/RE work. Use this explicit model ID rather than `pi`'s `default` alias. Slow on large tasks. |
| `codex`       | `gpt-6.2-sol`         | 10          | 9            | 8            | 5     | 4       | Cheap reviewer for focused diffs and routine headless work. Can be rigid in chat and leave code rough around the edges. |
| `codex`       | `gpt-6.3-astra`       | 9           | 8            | 10           | 9     | 10      | Provisional top pick. Excellent UI/UX and at least as enjoyable to work with as Neon. Can repeat a visual style across alternatives. Trails Neon and Opus on repo Q&A. |
| `opencode`    | `opencode-go/glm-5.3` | ≈9          | N/A          | 5            | 5     | 6       | Hosted full GLM; trails frontier on general coding and runs slow, but punches well above its tier on security, auditing, RE, and repo Q&A without cloud-filter refusals. Subject to OpenCode Go weekly caps. |
| `antigravity` | `gemini-4-neon`       | ≈8          | 6            | 9            | 8     | 10      | Especially easy to steer when talking through tradeoffs. Strong at natural copy and answering questions across a repo. Weaker than Claude on 3D and vision. |
| `cursor`      | `grok-4.6`            | ≈9          | ≈8           | 5            | 6     | 6       | Grok Build in T3. Check the active provider ID and native X search availability for X research. Blunt, plain-English reviewer with occasional jargon quirks. Avoid `grok-4.7` for coding given its cost per task. |
| `claudeAgent` | `claude-opus-5-5`     | ≈8          | ≈5           | 9            | 8     | 8       | Thorough, pragmatic workhorse for verifiable, detail-heavy, or high-risk work (migrations, repros, audits); turns over every stone and has >4× the Claude sub headroom of Fable, but can over-check, bloat specs, or spin on minor feedback. Can silently downgrade cyber/RE turns to Opus 4.8. |
| `claudeAgent` | `claude-fable-5-2`    | 5           | 0            | 10           | 9     | 7       | Strong at challenging a premise, exploring distinct design directions, and carrying an open-ended brief independently. Looser on small details and test harnesses than Opus. Prefer `high` (same rounded coding score as `xhigh` at half the cost). Can silently downgrade/block cyber turns. |

- Default to `gpt-6.3-astra` for interactive work, UI/UX, and difficult engineering. Prefer `high` for Astra. It matches `xhigh` to the nearest point on the Coding Agent Index at about two-thirds the cost.
- Let task-specific strengths override the scores. Prefer Neon for repo-wide questions and independent review of Codex work, Opus for exhaustive audits, repros, and large migrations, and Fable for a fresh design direction, a judgment call without a clear test, or a thread stuck on nitpicks.
- For routine headless work, prefer the cheapest suitable model where costs are comparable. Anything user-facing, including UI, API design, and copy, needs taste of at least 7. Weigh rapport in interactive threads. When unsure about something that ships, prioritize intelligence, then taste, then cost.
- Keep fast mode off unless latency matters or the user asks. Use `high` for most work and `xhigh` when complexity or verification warrants it. Lower effort is fine for simple, bounded tasks. Use `max` or higher (including `persistent`) only on explicit request.
- For firmware, reverse engineering, binary patching, or security execution, default to `opencode-go/glm-5.3` (or `pi` `spark/GLM-5.3-Flash` when data must stay local or runs are unbounded, and `gemini-4-neon` for bounded work, noting heavy cyber is unverified). OpenAI Codex trips hard mid-run `cyberPolicy` blocks on disassembly/RE and security-flavored phrasing, and Anthropic can silently downgrade cyber turns to Opus 4.8 or hard-block live firmware/security sessions.

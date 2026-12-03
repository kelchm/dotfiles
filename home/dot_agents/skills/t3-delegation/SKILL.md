---
name: t3-delegation
description: >
  Orchestrate work across T3 Code subagents, top-level threads, and watchdog scheduled automations.
  Use before choosing between a subagent (`delegate_task`) and a top-level thread (`t3_thread_launch`,
  `create_threads`), messaging another thread (`t3_thread_send`), waiting on cross-thread work
  (`t3_thread_wait`), handing off across T3 projects, or creating a watchdog scheduled task to
  supervise long-running or multi-thread work.
---

# T3 delegation and orchestration

In T3 Code, **only subagents (`delegate_task`) automatically notify the parent when they finish.** Top-level threads (`t3_thread_launch`, `create_threads`, or an existing thread messaged via `t3_thread_send`) never auto-notify the sender. Whenever you orchestrate work outside a single subagent, choose the right primitive and explicitly close the notification loop.

## Choose the right primitive

- **Subagent (`delegate_task`):** Default when you want another agent to do bounded work (research, review, implementation in an isolated worktree, or a pass on another provider/model) and report back to you. Its final message wakes your thread automatically, so you never need to poll or ask it to message your thread back.
- **New top-level thread (`t3_thread_launch` / `create_threads`):** Use when the user asks for a thread they will work in directly (never silently substitute a subagent), when work belongs to a different T3 project and the user explicitly asks you to launch it there, or when long-lived independent work needs its own user-visible thread, branch, or PR lifecycle.
- **Existing top-level thread (`t3_thread_send`):** Use when an active or idle thread already owns the relevant checkout, conversation, or PR. Remember that `t3_thread_send` never creates an automatic completion notification back to the caller.
- **Watchdog scheduled automation (`schedule_task`):** Use when supervising multiple top-level threads, multi-stage pipelines, or long-running async work where a single callback or `t3_thread_wait` is fragile.

## Close the notification loop: always specify how to reply

A common failure mode is an orchestrator launching or messaging a top-level thread and ending its turn expecting a wakeup that never comes. The inverse also happens: the orchestrator calls `t3_thread_wait` while the target *also* calls `t3_thread_send`, creating duplicate or mid-turn steering noise.

Every prompt you send to another thread must include an explicit reply contract stating **where the answer goes**, **what shape and fields it must include**, and **whether you are waiting on it**. Pick one of these four patterns:

### 1. Callback to the orchestrator (`t3_thread_send` back)

Use this when you launch or message one or more top-level threads and want to end your turn (or keep doing other work) and get woken up asynchronously when the target finishes.

- Call `t3_thread_configure` with no arguments to get your exact `threadId`—never guess it. Across linked environments (`t3_environment_links`), include your `environmentId` as well.
- Tell the target the exact `threadId` to reply to, which `t3_thread_send` mode to use (`mode: "auto"` to wake or steer, or `mode: "queue"` to start a clean follow-up turn), what facts to include, and whether to settle its own thread (`t3_thread_organize`) when done.

```text
## How to reply

When finished, send a concise summary back to my thread (`<orchestrator-threadId>`) using `t3_thread_send` with `mode: "auto"`. Include the PR URL, head SHA, verification results, and any blockers or open questions. Leave your thread open for review (do not settle it).
```

### 2. Caller waits and reads (`t3_thread_wait` / `t3_thread_read`)

Use this when you are staying in the loop for the result or want structured data back via `outputSchema`.

- Call `t3_thread_wait` on the target thread (set `untilDelegatedWorkSettled: true` if the target may run its own subagents; if you passed `outputSchema` on `t3_thread_send`, set `untilOutput: true` so the target returns JSON via `t3_submit_output`).
- Tell the target to put its answer in the final message of its turn (or `t3_submit_output`) and **not** to call `t3_thread_send` back to you.

```text
## How to reply

Answer in the final message of this turn with your verdict, the exact files and lines checked, and test output. Do not call `t3_thread_send` back to my thread; I am waiting on this turn with `t3_thread_wait` and will read your response here.
```

### 3. Fire-and-forget (nobody waiting; user reads it)

Use this when kicking off independent work or handing off a task that the user will inspect directly in the target thread.

- State explicitly that nobody is waiting on the turn, what the final message should summarize for the user, and whether the thread should stay open or settle.

```text
## How to reply

End your turn with a short summary: the PR link, files changed, and anything you chose not to do. Nobody is waiting on this turn; the user will read your reply here. Do not merge.
```

### 4. Subagent (`delegate_task`)

The delivery channel is already built in—the child's final message wakes your thread automatically.

- Specify the exact deliverable shape and required fields (e.g. findings by severity, file:line citations, verification commands run).
- Tell the child not to call `t3_thread_send` on your thread. Remember that delegated children never start PR watches (`watch_pull_request`) and must end PR work with `PR <full URL>, head <SHA>, checks and reviews <state>`.

## Watchdog scheduled automations

When supervising long-running or multi-thread orchestration, a **watchdog scheduled task** (`schedule_task`) is often more reliable than hoping every top-level thread remembers to call back or holding a turn open on `t3_thread_wait`.

### When a watchdog fits

- You fanned out work across several top-level threads (especially across projects or linked machines) and need periodic supervision until all of them finish.
- A multi-stage workflow needs to detect when stage N settles, inspect results, and trigger stage N+1 or wake the orchestrator.
- You want a safety net against stalled runs, failed turns, pending user requests, or a top-level thread that finishes without calling back.

### When not to use a watchdog

- **Single or parallel `delegate_task` subagents:** they already wake the parent automatically.
- **Monitoring an open PR's checks and reviews:** use `watch_pull_request`, which already provides event-driven wakes.
- **Short waits:** never replace a watchdog with shell `sleep` loops or repeated polling.

### How to design a watchdog

1. **Pin the exact targets:** Put every tracked `threadId` (and `environmentId` for linked machines), PR URL, and the orchestrator's own `threadId` (from `t3_thread_configure`) directly into the scheduled prompt so each tick is self-contained.
2. **Define explicit state handling for each tick:** Tell the watchdog what to inspect (`t3_thread_read`, `t3_pending_request`, `pull_request_read`) and what to do in each case:
   - **Healthy and still running:** finish the tick quietly without messaging the orchestrator.
   - **Completed or ready for the next stage:** advance the next stage or send a concise status update to the orchestrator's `threadId` via `t3_thread_send`.
   - **Failed, stalled, or blocked on a user question/approval:** steer/nudge once only if the recovery action is clearly safe and in scope; otherwise escalate to the orchestrator thread (or the user) immediately rather than looping retries.
3. **Require self-cleanup on completion:** Give the watchdog a recognizable title/scope and instruct it to find itself with `list_scheduled_tasks` and delete (`delete_scheduled_task`) or disable (`schedule_task` with `enabled: false`) itself as soon as every tracked thread reaches a terminal state (completed, merged, cancelled, or handed off). Never leave an open-ended watchdog running after the work is done.
4. **Pick a sensible cadence:** Match the timescale of the work (typically every 5–15 minutes for multi-thread engineering runs, not every minute).

```text
Watchdog for <workstream>. Track these threads:
- `<threadId-1>` (role: ...)
- `<threadId-2>` (role: ...)
Orchestrator thread: `<orchestrator-threadId>`.

On each run:
1. Check each thread with `t3_thread_read` and `t3_pending_request` (action: "list").
2. If all unfinished threads are actively running with no pending requests or errors, do nothing and end the turn.
3. If any thread failed, stalled with an unanswered question, or finished without reporting back, summarize its state and send one update to `<orchestrator-threadId>` via `t3_thread_send` (`mode: "auto"`).
4. Once every tracked thread is finished or settled, send the final rollup to `<orchestrator-threadId>`, find this scheduled task with `list_scheduled_tasks`, and delete it with `delete_scheduled_task`.
```

## Briefing, runtime mode, and effort

- **Self-contained prompts:** `delegate_task` and `t3_thread_launch` start without parent conversation history. State the goal, repo/branch/files, constraints, verification steps, and the reply contract directly in the brief.
- **Routine review delegates:** Let them inherit the parent's runtime mode and state the read-only scope in the brief. Supervised mode (`approval-required`) prompts for approvals rather than enforcing read-only access, so reserve it for when the user explicitly asks for supervision.
- **Effort and model choice:** Follow the global model table and effort agreement—choose effort from the task, not the model, and set it explicitly in `target.options` on every `delegate_task` call (including on Pi, even when delegating to your own model).
- **Cross-project boundaries:** Follow the working agreement—never edit or create a worktree for a repository belonging to another T3 project from the current project. Stop with a short handoff, and launch a thread in the other project only when explicitly asked (including a reply contract if you do).
- **Thread references:** In user-facing replies and cross-thread summaries, refer to threads by their `link` verbatim, never a bare ID or plain title.

# Usage And Limits

Last updated: 2026-11-01

How to spend usage budget well and how to behave as limits approach, on any
runtime. Replaces the former budget-strategy, threshold, and rate-limit
playbook pages.

## Signal Priority

Trust the **strictest** available signal:

1. the runtime's own usage display or a platform warning (Codex `/status`,
   Claude Code limit warnings, Antigravity/Gemini quota messages), or a
   user-reported warning
2. `hermes usage` (under Hermes)
3. Heartbeat's time-based tracker (`SESSION_USAGE_STATUS.md`, set by preflight)

Record a platform warning so scripts follow it:

```bash
"$HEARTBEAT_HOME/scripts/session_usage_override.sh" '10% left' 'platform /status warning'
```

When uncertain, behave as if the threshold is lower than hoped. Conservative
behavior is cheaper than lost state.

## Budget Modes

Choose one at preflight; tighten it as thresholds hit.

| Mode | When | Agent ceiling | Pattern |
| --- | --- | --- | --- |
| `tight` | late in a window, weekly limit near, or saving for a critical step | 1 (2 for mapper + executor) | main thread, no broad exploration, stronger save files |
| `normal` | healthy remaining room | 2 (3 for mapper → builder → reviewer) | specialists when they buy down rework |
| `investment` | important work where depth or speed clearly pays | 3 (4 with disjoint scopes + named integrator) | deliberate map/build/review/docs phases; only with enough budget to finish cleanly |

Spend where it reduces future spend: mapping before risky edits, review before
expensive mistakes, durable docs before a likely pause. Underusing agents in a
way that causes re-analysis, bad edits, or weak handoffs is a false economy.

Early in a window or week, invest in reusable docs, scripts, and team-shaped
work. Late, stop expanding scope and bias toward verification and handoff.

## Thresholds

The 5-hour tracker maps elapsed time from preflight: `25% left` at 3h45m,
`10% left` at 4h30m, `5% left` at 4h45m. Weekly limits cannot be measured
locally — act on platform warnings.

| Remaining | Behavior |
| --- | --- |
| `25%` | No new broad workstreams or speculative research. Bounded tasks only. Make sure project docs already support a clean resume. |
| `10%` | Stop expanding scope. No new broad browsing or multi-agent work. Finish the smallest safe unit. Start handoff notes. If the warning is weekly, prepare a fallback (below). |
| `5%` | **Handoff mode** immediately. |

## Handoff Mode

1. Stop starting new work; finish only the current safe unit.
2. Update `CURRENT_STATE.md` (if reality changed), `SESSION_SAVE.md`,
   `TODO.md`, and `CHRONOLOGY.md`.
3. Record the exact next action and the files to open first.
4. For a weekly limit, also record: verified vs. unverified items, incomplete
   research or agent work, and anything to avoid on resume.
5. Prepare the fallback.

Do not leave partial reasoning only in chat, start large refactors, or spawn new
agents in handoff mode.

## Fallback Order

1. **Switch runtime.** Claude Code, Codex, and Antigravity/Gemini have separate
   quotas. Close out, open another, say `Open Heartbeat` — work continues
   from files at full quality ([RUNTIMES.md](./RUNTIMES.md)).
2. **Hermes on a remote provider** for bounded work.
3. **Local degraded Hermes** (`llama.cpp` or another local model) for
   low-risk, script-first work only.

## Scripts

| Script | Purpose |
| --- | --- |
| `scripts/session_usage_init.sh` | start the 5-hour tracker (preflight runs it) |
| `scripts/session_usage_check.sh` | report the current phase; stages local fallback at `5%` |
| `scripts/session_usage_override.sh` | apply a stricter platform-reported phase |

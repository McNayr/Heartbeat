# Knowledge System

Last updated: 2026-12-09

Where new learning should live so no session pays to rediscover it, and how
Heartbeat improves from real use.

## Memory Layers

| Layer | Purpose | Files |
| --- | --- | --- |
| 1. Live state | what is true right now; the resume layer | `CURRENT_STATE.md`, `SESSION_SAVE.md`, `TODO.md`, `CHRONOLOGY.md` |
| 2. Project knowledge | keeps helping on the same project | `README.md`, `ARCHITECTURE.md`, `RUNBOOKS/`, `DECISIONS.md`, `LESSONS_LEARNED.md`, `RECURRING_PROBLEMS.md`, `IMPLEMENTATION_PLAN.md` |
| 3. Cross-project | helps across projects | [SESSION_LEARNINGS.md](./SESSION_LEARNINGS.md) (inbox), [PATTERN_LIBRARY.md](./PATTERN_LIBRARY.md), [RECURRING_PROBLEMS.md](./RECURRING_PROBLEMS.md), [IMPROVEMENTS.md](./IMPROVEMENTS.md), shared scripts |

Runtime-private memory (Claude/Codex/Hermes memory features) may hold stable
preferences and environment facts only — never live project state.

## Capture It If

- the session had to figure it out instead of already knowing it
- it will likely matter again, or took real time or tokens to reach
- it changes how the project should be operated
- it would help a fresh resume, or another project

Do not capture terminal spam, unproven speculation, every intermediate guess,
or long chat summaries nobody will reread.

## Choose The Home

| Learning | Home |
| --- | --- |
| not sure yet | `SESSION_LEARNINGS.md` |
| restart instructions | project `SESSION_SAVE.md` |
| current verified truth | project `CURRENT_STATE.md` |
| repeatable operation | runbook or script |
| important choice and why | project `DECISIONS.md` |
| reusable project insight | project `LESSONS_LEARNED.md` |
| repeated friction | `RECURRING_PROBLEMS.md` (Heartbeat-wide) or the project's ledger |
| cross-project pattern | `PATTERN_LIBRARY.md` |
| change to Heartbeat itself | `IMPROVEMENTS.md` |

Minimum entry: what was learned, why it matters, where it applies, how to use
it next time.

If a session says "we figured this out before" but cannot point to the file, it
was never captured.

## Problem Memory

Add a recurring-problem entry when friction is likely to recur, expensive to
rediscover, and better handled by a standard response (tool quirks, auth/SSH
paths, model access, deployment traps).

When a known problem recurs:

1. recognize it from the ledger or runbook
2. state the likely cause and known workaround briefly
3. **fix or workaround?** Ask to fix the root cause when the workaround is
   costly, will recur soon, the fix is small, or it affects access or
   reliability. Continue with the workaround when the fix is risky,
   distracting, or the task is time-sensitive.
4. update the entry if anything changed

Project-specific procedures also go into that project's runbook.

## Promotion Flow

1. Capture fresh learning in `SESSION_LEARNINGS.md`.
2. Classify it: pattern, recurring problem, Heartbeat improvement, or
   project-only knowledge.
3. Promote it to the right durable home; mark the inbox entry `promoted`.
4. Review the inbox after fresh-session tests, major handoffs, notable friction,
   and at every monthly OS review.

Good moments to capture: after a fresh resume test, a forced pause or limit
handoff, a confusing realignment, first-user or auth rollout work, or any
session where the workflow clearly got smarter.

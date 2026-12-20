# Mid-Session Check

Last updated: 2026-11-01

Heartbeat is revisited at decision points, not after every command. This page
covers when to check in, the light alignment check, and drift detection.

## When To Check In

| Checkpoint | Triggers |
| --- | --- |
| Scope | project switch; objective changes; a live contract changes (routes, auth entrypoints, rollout behavior); about to expand agents or browsing |
| Drift | see triggers below |
| Limit | usage warning or threshold reached → [USAGE_AND_LIMITS.md](./USAGE_AND_LIMITS.md) |
| Friction | the same problem appears a second time → check [RECURRING_PROBLEMS.md](./RECURRING_PROBLEMS.md) before re-diagnosing |
| Heartbeat changed | reopen only the changed control docs; adopt any new rule into project docs |
| End | [SESSION_SHUTDOWN.md](./SESSION_SHUTDOWN.md) |

## Light Check (Default)

Preserves current work; it does not reset it.

1. Pause and note: current project, objective, next action, files in play.
2. Reopen only the project brief, `CURRENT_STATE.md`/`RESUME.md`, and
   `SESSION_SAVE.md`.
3. Confirm the next action is still right.
4. Return to the same project, objective, and next action.

```bash
"$HEARTBEAT_HOME/scripts/mid_session_check.sh"
```

Escalate to full preflight (`scripts/preflight.sh`) only if the session is
genuinely lost: next action unclear, scope changed, or about to fan out agents.

## Drift Detection

Drift is real when any of these happen:

- two changes in a row fail to resolve the same visible issue
- visible behavior contradicts the expected source of truth
- the session is still inferring system behavior after a second pass
- the same problem keeps reappearing under different guessed fixes
- a theme/template/config system is involved and the live render source is
  still unclear

Response:

1. **Stop making changes.** No more guessed fixes.
2. Run the light check above.
3. Reopen the relevant source-of-truth docs and the current file path.
4. If needed, do an explicit read-the-manual pass against official or
   product-native docs.
5. Switch from execution to mapping (a mapper role, docs research).
6. Resume only when the real source and next action are clear.

At every drift checkpoint, also clean up: close agents that are no longer
contributing, kill stale terminals or remote sessions, narrow open files to the
current issue path, and record any newly confirmed recurring problem.

## Known Recurring Problem Involved?

Return with one explicit choice: fix the root cause now, or continue with the
known workaround (see the fix-or-workaround rule in
[KNOWLEDGE_SYSTEM.md](./KNOWLEDGE_SYSTEM.md#problem-memory)).

Heartbeat checks should reduce drift, not create it.

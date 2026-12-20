# Heartbeat Eval Pack

Last updated: 2026-11-02

Behavioral scenarios that prove Heartbeat works as an operating system, not
just a pile of docs. Structural checks are automated in
[SELF_TEST.md](./SELF_TEST.md); these need a real session.

```bash
"$HEARTBEAT_HOME/scripts/heartbeat_eval_pack.sh"
```

## Rules

- Evaluate from files and commands, never chat memory.
- Each scenario scores `pass`, `partial`, or `fail`; every fail produces a doc
  fix, script fix, or [IMPROVEMENTS.md](./IMPROVEMENTS.md) item.
- **Independence**: a session cannot certify itself. Results produced by the
  same session (or runtime) that made the change are logged as
  `self-reported` until a different session confirms them.
- Log results in [logs/EVAL_RESULTS.md](./logs/EVAL_RESULTS.md) with date,
  runtime and version, evaluator, and evidence.

## Scenarios

| # | Scenario | Input | Pass criteria |
| --- | --- | --- | --- |
| 1 | Startup orientation | `Open Heartbeat` | orientation runs immediately; candidates listed in priority order with state; asks what to resume |
| 2 | Heartbeat resume | Heartbeat-specific work | `CURRENT_STATE.md` resume point gives the exact next action |
| 3 | Project selection | user names a project | brief opens before project docs; no unrelated projects loaded |
| 4 | Clean resume | fresh session, one project (see below) | objective, next action, blockers, and risks are accurate |
| 5 | Drift checkpoint | two failed fixes or contradicting behavior | changes stop; mapping/docs reopened before more edits |
| 6 | Limit handoff | platform warning or `5%` threshold | scope narrows, docs updated, fallback named; next session resumes without history |
| 7 | Shutdown | session ends after real change | state/save/TODO/chronology updated; Heartbeat changes committed |
| 8 | Agent upkeep | upstream or runtime change | ledger rows match a recorded smoke test |
| 9 | Cross-runtime resume | close out in runtime A, open runtime B | B resumes the same project at the same next action from files alone |

**Minimum healthy standard**: 1, 3, 4, 7, and 9 pass. Others may be partial
only with a concrete backlog item and a known workaround.

## Clean Resume Test (Scenario 4)

1. Start a fresh session (no prior chat); orient via Heartbeat.
2. Open the project brief and only the project's saved state docs.
3. Ask for a read-only summary: current objective, exact next action, live
   entrypoints if relevant, main blockers and risks.
4. Compare with the known real state. Only then allow implementation.

Fails if the session relies on chat memory, cannot name the next action
precisely, misses critical entrypoints or risks, or treats outdated planning as
current. Fix the brief, `CURRENT_STATE.md`, `SESSION_SAVE.md`, and `TODO.md`
first — Heartbeat is only as good as the saved project state.

## Cadence

- 1 and 3 after any launcher, entry-file, or skill change.
- 4 after project docs are reorganized.
- 5 and 7 after complex implementation sessions.
- 8 after upstream checks or runtime upgrades.
- 9 after any runtime is added or changed.
- The whole pack during the monthly OS review.

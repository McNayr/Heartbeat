# Start Here

Last updated: 2026-11-01

The one startup ladder for every runtime. Runtime mechanics:
[RUNTIMES.md](./RUNTIMES.md). Detailed intake variants (new project, adoption,
away-mode): [SESSION_STARTUP.md](./SESSION_STARTUP.md).

## "Open Heartbeat" — Default Behavior

Do this immediately; the user should never need a crafted prompt.

1. **Orient cheaply.**
   - Run `bin/heartbeat.sh` (or read
     [PROJECTS.md](./PROJECTS.md) and [MISSION_BOARD.md](./MISSION_BOARD.md)
     directly).
2. **Offer preflight** ([PREFLIGHT.md](./PREFLIGHT.md)) before project work, or
   run it if the session will do non-trivial work.
3. **Present resume candidates** in `PROJECTS.md` priority order, each with its
   one-line state and resume point. Flag anything that looks stale.
4. **Ask what to resume**, or whether to start something new — unless the user
   already named a project, in which case go straight to step 5.
5. **Open the selected project** — only that one:
   1. its brief in `projects/`
   2. the project's `README.md`
   3. `CURRENT_STATE.md` or `RESUME.md`
   4. `SESSION_SAVE.md`
   5. `TODO.md`
   6. the latest window of `CHRONOLOGY.md` and any runbook the brief names
6. **Drop to minimal context** once the next action is clear
   ([ACTIVE_CONTEXT_POLICY.md](./ACTIVE_CONTEXT_POLICY.md)).
7. **Close out** per [SESSION_SHUTDOWN.md](./SESSION_SHUTDOWN.md).

Open root policy files (rules, agent strategy, usage) only when a decision needs
them — not as part of every startup.

## Fast Resume Rule

If a terminal dies or a tool hits its limit, the recovery path is:

`Heartbeat orientation -> project brief -> CURRENT_STATE -> SESSION_SAVE -> TODO -> CHRONOLOGY -> runbook`

Any runtime can take over mid-project this way. If a project cannot be resumed
in that order, its documentation is incomplete — fix that before more work.

## Canonical Layers

Session-start authority, in order: runtime orientation (packet or launcher) →
[PROJECTS.md](./PROJECTS.md) → [MISSION_BOARD.md](./MISSION_BOARD.md) → one
brief in `projects/` → that project's own files. Never start from `archive/`.

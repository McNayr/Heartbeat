# Active Context Policy

Last updated: 2026-11-01

Heartbeat should guide sessions without bloating the context window — on any
runtime.

## Load Little

After orientation, keep only this active:

1. the selected project brief
2. the project's `CURRENT_STATE.md` or `RESUME.md`
3. its `SESSION_SAVE.md`
4. its `TODO.md`
5. the files or code path being worked on

Everything else in Heartbeat is reference material opened on demand. The map in
[README.md](./README.md) says what lives where.

**Launcher beats reread**: `bin/heartbeat.sh` plus `PROJECTS.md` stands in for
opening `MISSION_BOARD.md` and every brief.

For append-heavy files (chronology, long state or save files, large briefs),
read the heading or line window the decision needs, not the whole file.

## Re-Check Heartbeat When

- switching or starting a project
- deciding whether to delegate to agents or browse
- the next step is unclear or the task grew beyond its scope

Otherwise, do not keep reopening Heartbeat docs during execution.

## Hallucination Control

If the session starts leaning on memory, assumptions, or recollection:

1. reopen the project brief
2. reopen `CURRENT_STATE.md`
3. reopen `SESSION_SAVE.md` or `RESUME.md`
4. continue from written truth

Written state beats remembered state.

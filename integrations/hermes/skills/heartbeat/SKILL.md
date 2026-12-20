---
name: heartbeat
description: Open and operate Heartbeat, the user's workflow OS and project registry (the folder in $HEARTBEAT_HOME). Use when the user says "Open Heartbeat", "where are we", "what's next", asks to resume or list their projects, start a new tracked project, run preflight, or save/close out a session (CURRENT_STATE.md, SESSION_SAVE.md, TODO.md, CHRONOLOGY.md).
---

# Heartbeat

Heartbeat lives in the folder named by `$HEARTBEAT_HOME` (quote it in
commands; the path may contain spaces). It is the source of truth for how
sessions run; each project folder owns its own truth. Files are memory; chat
is not.

## Open Heartbeat

Do the orientation immediately — do not just acknowledge.

1. Run the launcher (prints runtime, startup path, and registered briefs):
   `"$HEARTBEAT_HOME/bin/heartbeat.sh"`
2. Read `PROJECTS.md` (priority order) and `MISSION_BOARD.md` (one-line state
   per project). Do not read every brief or root doc.
3. Offer preflight before project work: `"$HEARTBEAT_HOME/scripts/preflight.sh"`.
4. Present the resume candidates in priority order with state and resume point,
   then ask what to resume or whether to start something new. If the user
   already named a project, skip the question.
5. For the chosen project open, in order: `projects/<name>.md` brief, then the
   project's `README.md`, `CURRENT_STATE.md`/`RESUME.md`, `SESSION_SAVE.md`,
   `TODO.md`, the latest `CHRONOLOGY.md` window, and any runbook the brief names.

Full ladder: `START_HERE.md`. Runtime-specific notes: `RUNTIMES.md`.

## While Working

- Keep only the selected project's state in context; reopen files instead of
  relying on memory.
- Delegation: smallest team that answers the question (`AGENT_STRATEGY.md`).
- Respect the project's autonomy level and hard gates (`AUTONOMY.md`); ask
  before destructive, remote, identity, or financial actions.
- If two fixes fail on the same issue, stop and realign (`MID_SESSION_CHECK.md`).
- Near a usage limit, switch to handoff mode (`USAGE_AND_LIMITS.md`).
- Recall first: search Heartbeat and the project's docs for the words a doc
  would use (`rg -i '<words>' "$HEARTBEAT_HOME" <project folder>`) and read
  the hits before researching again.
- Something only the user can do, or a decision only they can make: ask once,
  plainly, and record the answer in the project's docs.

## Close Out

Before ending meaningful work (`SESSION_SHUTDOWN.md`):

1. update the project's `CURRENT_STATE.md`, `SESSION_SAVE.md`, `TODO.md`
2. append to `CHRONOLOGY.md`
3. update the Heartbeat brief / `MISSION_BOARD.md` only if the summary changed
4. if Heartbeat files changed: run `scripts/self_test.sh`, then commit your
   own files by name (other sessions may have work in progress there):
   `git -C "$HEARTBEAT_HOME" add -- <your paths> && git -C "$HEARTBEAT_HOME" commit -m "<summary>"`

Report only what you verified; label anything unverified.

---
name: heartbeat
evals: "Proven wrong by: an 'open heartbeat' reply whose project list disagrees with the hermes-bag prime output."
description: Open and operate Heartbeat, the user's workflow OS and project registry (the folder in $HEARTBEAT_HOME). Use when the user says "Open Heartbeat", "where are we", "what's next", asks to resume or list their projects, start a new tracked project, run preflight, or save/close out a session (CURRENT_STATE.md, SESSION_SAVE.md, TODO.md, CHRONOLOGY.md).
---

# Heartbeat

Heartbeat lives in the folder named by `$HEARTBEAT_HOME` (quote it in
commands; the path may contain spaces). It is the source of truth for how
sessions run; each project folder owns its own truth. Files are memory; chat
is not.

## Open Heartbeat

Startup is orientation, not work. Run these two together, in one batch, then
reply; do not just acknowledge.

- `cd "$HEARTBEAT_HOME/hermes-bag" && python3 -m hermes_bag.cli prime`: every
  active project with its next step, the operating mode and the agent limits.
- `"$HEARTBEAT_HOME/scripts/preflight.sh"`: Step 0 brings the Heartbeat Console
  up at http://127.0.0.1:8787, then the self-test, agent check and usage
  tracker.

Reply in this shape and nothing more: `Heartbeat is open; preflight <result>;
Console <up|started> at http://127.0.0.1:8787.` (report a `Console:` warning or
"not set up" line as it is, and an `Updates:` line too, unless it only says
"up to date"), one line for the mode, the projects as numbered
candidates (name, state, next move), and the one you recommend. Make no other
call until the user picks. With no projects yet, offer to register the first
one (`PROJECTS.md`).

An `Office: no company yet` line in the preflight output: in the same reply,
ask once, "What's your business called? It goes on your Office." When they
answer with a name (1 to 60 characters), run that line's `init --name
"<name>"` command with their exact words, then tell them their Office is open
under that name and has a Rename button. When they say not now, run the
line's `later` command and tell them the startup won't ask again; the Office
floor (on the Team page) keeps its "Start my company" box. No answer: ask nothing more this
session. Never make up a name, never run either command without their answer,
and never ask them to type it: you run it. If init says a company already
exists, point them to Rename.

`resume <project>`, or a project already named: run
`cd "$HEARTBEAT_HOME/hermes-bag" && python3 -m hermes_bag.cli prime --project <slug>`
and `"$HEARTBEAT_HOME/scripts/console_up.sh"` together, then open in order
`projects/<name>.md`, the project's `README.md`, `CURRENT_STATE.md`/`RESUME.md`,
`SESSION_SAVE.md`, `TODO.md`, the latest `CHRONOLOGY.md` window, and any
runbook the brief names.

Full ladder: `START_HERE.md`. Runtime notes: `RUNTIMES.md`. Setup problems:
`scripts/doctor.sh`.

## While Working

- Keep only the selected project's state in context; reopen files instead of
  relying on memory.
- Delegation: smallest team that answers the question (`AGENT_STRATEGY.md`).
- Respect the project's autonomy level and hard gates (`AUTONOMY.md`); ask
  before destructive, remote, identity, or financial actions.
- A fix reads as verified only with a recorded proof: the command, its output,
  and where it is written down. Without one, say fixed but unverified.
- A new or changed check counts only after it has failed input it must reject.
- The Console opens on Today. Its chat is with the orchestrator, shown as
  Master Control. Staff jobs are reviewed by their lead first; bring the user
  only what touches a hard gate (`AUTONOMY.md`).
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

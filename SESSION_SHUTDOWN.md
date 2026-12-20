# Session Shutdown

Last updated: 2026-11-10

Run before ending any session that changed something — on any runtime.

## Required Closeout

1. Update the project's `CURRENT_STATE.md` if reality changed (present tense,
   verified facts only).
2. Update `SESSION_SAVE.md` or `RESUME.md` with the exact restart point.
3. Update `TODO.md` with the next concrete actions.
4. Append to `CHRONOLOGY.md` (never rewrite past entries).
5. Capture reusable learning per [KNOWLEDGE_SYSTEM.md](./KNOWLEDGE_SYSTEM.md)
   (`SESSION_LEARNINGS.md` if the right home is unclear).
6. Update the project's Heartbeat brief and its
   [MISSION_BOARD.md](./MISSION_BOARD.md) entry only if the high-level summary
   changed.
7. If Heartbeat files changed, run `scripts/self_test.sh`, then commit them:
   ```bash
   git -C "$HEARTBEAT_HOME" add -A
   git -C "$HEARTBEAT_HOME" commit -m "<project>: <what changed>"
   ```

## Minimum Save Payload

- what changed
- what was verified (and what was not)
- what is blocked
- the exact next step
- which files to open first next time

If the next session would need terminal history or chat memory to reconstruct
state, the session was not closed correctly.

## Pause Save

Run when the operator, or an agent coordinating the others, asks for a
priority pause save. Do only these steps, not the Required Closeout, and be
quick: whoever asked waits for every agent's ack.

1. Do not start new work.
2. Refresh your lane checkpoint and the project's `SESSION_SAVE.md` with the
   Minimum Save Payload, plus any running subagents (what each is doing and
   where its report will land).
3. No commits and no long tests; leave them for the next step.
4. Run the ack command from the message exactly as given. Skip this
   when the request has none.
5. Stop: end the turn and wait to be told to continue, then resume from your
   checkpoint.

## Shutdown Save

Run when the operator says the machine will restart or shut down. Your
session ends at the restart, and a fresh session resumes from what you save,
so this is a closeout with commits, not a pause. Be quick.

1. Do not start new work. A running subagent dies at the restart: record what
   each one is doing and where its report would land, so the next session can
   dispatch it again.
2. For each lane you worked, do Required Closeout steps 1-4:
   `CURRENT_STATE.md` if reality changed, `SESSION_SAVE.md` with the exact
   restart point, `TODO.md` and `CHRONOLOGY.md`. Write the save for a
   fresh session: nothing may depend on this chat.
3. Update the project's Heartbeat brief only if its summary changed. Learnings
   can wait: note them in `SESSION_SAVE.md`.
4. Commit your own paths by name in the project repo and in Heartbeat,
   checkpoint files included. Scan the staged diff for secrets and IP or MAC
   addresses first.
   - Never `git add -A`: other agents commit at the same time.
   - Never commit a sibling's files, and never push.
   - Never commit to a public repo.
   - If git says `index.lock` exists, another agent is committing: wait a few
     seconds and retry.
5. Run no long tests. Run `scripts/self_test.sh` only when you changed
   Heartbeat files.
   - A FAIL that was there before your change, such as `runtime links
     drifted`, does not block your commit. Note it in `SESSION_SAVE.md`.
   - List anything you could not commit in `SESSION_SAVE.md`.
6. Run the ack command from the message exactly as given, then stop. After the
   restart, the lane opens fresh (`resume <project>`).

## Handing Off To Another Runtime

Switching from one agent tool to another (for example when a quota runs out) is
a normal resume. Complete the closeout above first; the next runtime picks up
from the same files via [START_HERE.md](./START_HERE.md).

## Limit-Driven Shutdown

If limits look close, switch into handoff mode early instead of waiting for a
forced stop — see [USAGE_AND_LIMITS.md](./USAGE_AND_LIMITS.md#handoff-mode).
When time is extremely short, capture at least: project, objective, next
action, files to open first, blockers.

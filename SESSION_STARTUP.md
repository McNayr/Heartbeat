# Session Startup

Last updated: 2026-11-01

Intake variants beyond the default ladder in [START_HERE.md](./START_HERE.md).
Applies to every runtime; Hermes uses the packet-first form
(`status -> checkpoint -> packet`) for the orientation step.

## Resume Existing Work

1. Orient per [START_HERE.md](./START_HERE.md) (packet under Hermes, launcher
   elsewhere).
2. Run or explicitly offer [PREFLIGHT.md](./PREFLIGHT.md).
3. If no project was named, present candidates and ask.
4. Open the chosen brief, then the project's own files in resume order.
5. Under Hermes, if `status` reports `SAFE_HANDOFF` or `CONSERVE`, checkpoint
   first and stay within the reported agent and research limits.
6. Drop back to minimal active context once the next action is clear.

## Start New Work

1. Run or offer preflight.
2. Decide whether the work belongs in an existing project. Prefer extending an
   existing project over creating a near-duplicate.
3. For a new project, follow [PROJECT_LIFECYCLE.md](./PROJECT_LIFECYCLE.md):
   folder + handoff pack from `templates/`, a brief in `projects/`, and a
   registry entry in [PROJECTS.md](./PROJECTS.md) and
   [MISSION_BOARD.md](./MISSION_BOARD.md).

## Adopting A Project With History

If Heartbeat is being applied to a project that already has substantial live
history, do the extraction pass in
[PROJECT_LIFECYCLE.md](./PROJECT_LIFECYCLE.md#adopt-an-existing-project) before
trusting clean resume.

## Away-Mode Or Broad Delegation Requests

If the user signals unattended work, stepping away, or broad delegation:

1. look up the project's certified level in [AUTONOMY.md](./AUTONOMY.md)
2. state it plainly
3. confirm the requested work fits that level, the task's risk class, and (under
   Hermes) the bag status mode — or narrow the request until it does

## Limit Awareness

If budget looks tight, apply [USAGE_AND_LIMITS.md](./USAGE_AND_LIMITS.md) before
starting major work. `SESSION_USAGE_STATUS.md` is valid only for the session
that last ran preflight; a platform warning always overrides it.

## Startup Rule

Never begin important work from chat memory alone. Heartbeat first, project
state second, execution third.

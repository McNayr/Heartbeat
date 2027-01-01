# Workflow Rules

Last updated: 2027-01-01

The short version of how every session operates, on every runtime.

## Core Separation

- `Heartbeat` owns workflow and process truth.
- Project folders own project truth.
- Chat and terminal history are execution, not memory.

## Session Rules

- Start from Heartbeat ([START_HERE.md](./START_HERE.md)); resume from project
  docs, not recollection.
- Run or explicitly offer preflight before project work.
- If no project is named, present candidates and ask.
- One active objective at a time; avoid mixing unrelated projects in a session.
- Re-check Heartbeat at decision points, not continuously
  ([MID_SESSION_CHECK.md](./MID_SESSION_CHECK.md)).
- If drift triggers fire, stop implementing and realign.
- End with the closeout in [SESSION_SHUTDOWN.md](./SESSION_SHUTDOWN.md).
- Asks only the operator can clear: an action only they can do, or a decision
  only they can make, is one plain question in chat, asked once. Record the
  answer in the project's docs.

## Documentation Rules

- One file owns each kind of truth. Link instead of duplicating.
- README is the entrypoint, not the diary.
- Current state is present tense and verified; history goes to chronology.
- Save files are exact restart instructions; TODO files hold next actions.
- Runbooks hold repeatable procedures; decisions and lessons hold reusable
  project intelligence; recurring problems go in a problem ledger.
- Chronology is append-only.
- Project docs live in their repos; edit the repo file, never a synced copy.
- Prefer exact dates. Mark assumptions and unverified claims clearly.
- Stale or incorrect documentation is a defect — worse than missing docs.
- Never hard-code counts that will drift (such as how many projects are
  active); link to the registry or derive the number in a script.

## Verification Rules

- Claim only what was observed. "Unverified" is an honest status.
- A component cannot certify itself: an eval run by the system under test is
  recorded as self-reported until independently checked.
- Verify before and after significant changes.
- **Proof rule.** A fix reads verified only with a recorded proof: the command,
  its output, and where it is written down (a doc, a chronology line, or the
  test output in the save file). Without one, report it as fixed but unverified.
- **Red probe.** A check counts only after it has failed a known-bad case once.
  Before trusting a new check or a changed one, run it against input it must
  reject and record that it failed. A check that has never failed proves nothing.
  Evidence: the LifeOS comparison, plans/research/2027-01-01-lifeos-comparison/
  (LifeOS v10.0.311.1 README: "a check counts only after it has failed a known-bad
  case once"; its Report tool's red-probe rule).

## Terminal Rules

- Start from the project root; keep commands aligned to the current objective.
- Promote important command outcomes into docs; shell history is not a record.
- If a command pattern was used twice or will be needed next week, make it a
  script or runbook.
- Which script does which job: [README.md#tools](./README.md#tools).

## Browsing Rules

- **Browse** for current or changing facts, version-specific behavior, niche or
  uncertain topics, anything affecting money, safety, legal, or medical risk,
  or when citations help.
- **Stay local** for repo work, user-supplied text, creative or formatting work,
  and truths already in project docs.
- Prefer primary and official sources; write findings that matter into docs.

## Agent Rules

- Smallest team that answers the question; escalate on evidence
  ([AGENT_STRATEGY.md](./AGENT_STRATEGY.md)).
- The main thread owns integration. One agent per question.
- Promote agent findings into project docs.

## Autonomy Rules

- Autonomy is earned by evidence and scoped by project and risk class
  ([AUTONOMY.md](./AUTONOMY.md)).
- When uncertainty rises, demote autonomy instead of pressing forward.

## Identity-Change Warning

When access control, entitlements, or live authentication are actively
changing, add this to the project's `CURRENT_STATE.md` or `SESSION_SAVE.md` and
prefer verification and planning over implementation momentum until it clears:

```md
## Identity Changes In Progress

- status: active
- scope: which auth layers are changing
- current risk: what must not be assumed
- rollback target: exact rollback point
```

## Token Rules

- Cheap discovery before expensive review
  ([TOKEN_EFFICIENCY.md](./TOKEN_EFFICIENCY.md)).
- Don't repeat research that should live in docs; check
  [RECURRING_PROBLEMS.md](./RECURRING_PROBLEMS.md) before re-diagnosing friction.
- Search Heartbeat and the project docs before researching:
  `rg -i '<words>' "$HEARTBEAT_HOME" <project folder>`.
- When usage signals disagree, trust the stricter one
  ([USAGE_AND_LIMITS.md](./USAGE_AND_LIMITS.md)).

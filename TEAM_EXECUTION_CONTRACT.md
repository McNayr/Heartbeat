# Team Execution Contract

Last updated: 2026-11-01

How to run a coordinated multi-agent team as a repeatable, stage-gated workflow
on any runtime. Role choice and team size come from
[AGENT_STRATEGY.md](./AGENT_STRATEGY.md); runtime mechanics from
[RUNTIMES.md](./RUNTIMES.md).

## Before Spawning

Every non-trivial team run names, up front:

1. the integration owner (default: the main thread)
2. the budget mode ([USAGE_AND_LIMITS.md](./USAGE_AND_LIMITS.md))
3. the team mode and its agent ceiling
4. which stages below actually apply — skip stages the task does not need

Do not improvise all four after work has started.

## Stages

| # | Stage | Goal | Roles | Deliverable | Gate to next stage |
| --- | --- | --- | --- | --- | --- |
| 1 | Discovery | real code path, docs, constraints | mapper; debugger if the problem is runtime behavior | file refs, owner paths, constraints, recommended next role | enough evidence to assign the next role |
| 2 | Strategy | settle approach when design risk is real | architect reviewer, API designer, product role | chosen approach, rejected alternatives, affected systems, next step | a builder can start without guessing |
| 3 | Implementation | bounded changes with clear ownership | one builder; a second only with disjoint write scopes | changed files, what was done, open risks, checks run | a concrete artifact exists |
| 4 | Review | correctness, regression, architecture, security | reviewer roles per [review triggers](./AGENT_STRATEGY.md#when-review-is-required) | findings with refs + severity, or explicit sign-off | findings resolved or risk explicitly accepted |
| 5 | Integration | merge results, resolve overlaps | main thread | integrated result, conflict notes, final next action | tests/checks pass on the integrated result |
| 6 | Documentation | turn transient output into durable truth | docs role or main thread | updated `CURRENT_STATE`, `SESSION_SAVE`, `TODO`, `CHRONOLOGY`, runbooks | next session could resume without chat history |

## Wait Rules

- Do not block on a builder until the immediate next step needs its result.
- Do not spawn reviewers before there is something concrete to review.
- Do not spawn a synthesizer before multiple independent findings exist.
- Do not add a second builder without clean write-scope separation.
- Close agents that are no longer contributing.

## Merge Rule

If two agents touch related ground, the main thread reconciles, project docs
reflect the resolved state, and conflicting suggestions are never left implicit.

## Completion Rule

A team run is complete only when its output is integrated **and** written back
to durable project state. A clean agent report with no doc update is not done.

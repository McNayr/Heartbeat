# Token Efficiency

Last updated: 2026-11-01

How to spend tokens so they turn into lasting leverage. What to *load* is in
[ACTIVE_CONTEXT_POLICY.md](./ACTIVE_CONTEXT_POLICY.md); how much to *spend* is
in [USAGE_AND_LIMITS.md](./USAGE_AND_LIMITS.md).

## Cheap First

1. local inspection (files, `grep`, existing docs)
2. one read-only mapper or research agent
3. one builder or debugger if needed
4. one reviewer only when the output matters enough

Escalate to deeper reasoning or specialists when the task is high-risk, the
architecture is unclear, the bug is subtle, or review is cheaper than being
wrong.

## Prompts

Good prompts have one goal, one bounded scope, and one output format (see the
contracts in [AGENT_STRATEGY.md](./AGENT_STRATEGY.md#prompt-contracts)).
"Trace the owning code path for X; return file refs and the likely edit point"
— not "investigate this whole repo".

## Context

- packet beats reread: compact generated summaries before broad file reads
- give agents only the files, question, and output they need
- summarize findings into project docs instead of carrying them in chat
- read long docs by heading or line window

## Browsing

Browse only when the truth is external or unstable; prefer primary and official
sources; search narrowly; write results that matter into local docs.

## Synthesis

- no synthesizer after a single input
- next-action summaries over narrative summaries
- stop broad reviews once the first concrete review has scoped the real risks
- near a limit, prefer a documentation handoff over one more research pass

## Reuse

If the same setup, command sequence, or research result is needed twice,
promote it into a runbook, script, save file, or current-state doc. That is
how tokens become leverage.

Steady state: orientation (packet or launcher) → selected brief → selected docs.
Never a broad root-doc reread on every fresh session.

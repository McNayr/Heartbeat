---
name: superior
description: "Use when a big plan feels small. Ask a far smarter mind."
version: 1.0.0
author: "Daniel Miessler (LifeOS Superior); Hermes port by Your Company"
license: MIT
platforms: [linux, macos, windows]
evals: "Verified by a reviewer, who compares the superior approach with the plan it was meant to beat, and checks the scope line, the scope map and every gap's verdict. Proven wrong by: an approach that is the original plan with stronger adjectives; a gap closed with no executable change and no named real limit; or a scope taken literally, inflated to a whole system nobody asked about, or left unclear without asking."
metadata:
  hermes:
    tags: [thinking, strategy, architecture, ambition, gap-analysis]
    related_skills: [first-principles, aperture-oscillation, brainstorming, before-you-build]
---

# Superior

Every approach is shaped by the mind taking it: what it knows, what it has seen
done, what it assumes is expensive. Superior holds the task fixed and replaces
that mind. Ask how a far smarter, fully informed intelligence with no habits and
no invented limits would do this exact task. Then measure the distance to our
approach and close as much of it as reality allows.

**Triggers:** "superior", "how would a smarter intelligence do this", "are we
thinking too small", "best possible approach", "how should this whole system be
built".

It is built for big problems: a system, an architecture, a strategy. On a
one-function question both minds give the same answer and the pass earns nothing.
Related: `first-principles` tears down constraints (use it to prove a limit
Superior surfaced was invented), `brainstorming` gives many options,
`before-you-build` attacks a plan.

## The superior mind

Define it by what it has and lacks, never by adjectives like "more careful":

- **It knows the field:** the best methods, frontier work, prior art we have not
  heard of, how adjacent fields solve the same shape of problem.
- **It sees the goal, not the ticket.** It may reframe the task, solve a bigger
  version that makes this one trivial, or show the task should not exist.
- **It invents no limits.** Time, cost, tooling and "how it's done here" are
  questioned unless they are physics or something the operator set. Real
  constraints it respects completely.
- **It reaches for leverage:** the one move that makes most of the work
  unnecessary.
- **It is not anchored.** It never saw our first idea. It is not improving our
  plan; it is producing its own.

## Scope comes first

The literal ask is evidence, not the boundary. "How is the login implemented"
usually means the auth flow end to end, not one handler, and almost never the
whole product. The proper scope is the smallest unit that contains the real
goal. State it before mapping:

`Scope: <inferred scope>, from <what was asked>, because <reason>.`

- If two plausible scopes would give different answers, or the scope is still
  too small to earn anything, ask up to three questions, one at a time, each
  offering the inferred scope as the default.
- If nobody can be asked (cron, subagent), take the best inferred scope and flag
  it: `Scoped to Y from the ask X because R; redirect if wrong.`
- A scope or length the caller fixed is used as given, with no interview.

## Run it

Follow [references/elevate.md](references/elevate.md): modes, the blind brief,
the gap table and the output format.

## Gotchas

- **Scope is inferred, never defaulted.** Too literal gives an empty gap table.
  "The whole system" by default maps something nobody asked about.
- **Anchoring is the main failure.** Run after a plan exists, the "superior"
  answer comes back as that plan with adjectives. Full mode exists for this.
- **Check the facts too.** In full mode, give the reviewer the source behind
  each figure so it can verify the baseline.

## Example

"Design the sync layer for the notes app. Run Superior on it." → Full mode. A
fresh subagent gets the scope map, goal and constraints, never our draft. It
returns a local-first CRDT design; we had planned server-authoritative REST. Gap
table: knowledge (CRDT libraries exist), convention (server as truth), invented
constraint ("offline is an edge case"). The changed plan adopts local-first and
keeps the existing API as a migration path.

---
Adapted from LifeOS v10.0.311.1, Copyright (c) 2025-2026 Daniel Miessler, MIT
License. Full text: `LICENSE-LifeOS.txt` in the parent `thinking/` folder.

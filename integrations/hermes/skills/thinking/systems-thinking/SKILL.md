---
name: systems-thinking
description: "Use when a problem keeps recurring. Map what drives it."
version: 1.0.0
author: "Daniel Miessler (LifeOS SystemsThinking); Hermes port by Your Company"
license: MIT
platforms: [linux, macos, windows]
evals: "Verified by a reviewer, who checks the loops, structures and leverage points against the supplied system evidence and its observed behaviour. Proven wrong by: an unsupported causal link, a loop with the wrong direction, or a leverage point that cannot affect the stated outcome."
metadata:
  hermes:
    tags: [thinking, systems, feedback-loops, archetypes, leverage-points, dsrp, iceberg]
    related_skills: [first-principles, systematic-debugging, iterative-depth]
---

# Systems Thinking

Explain recurring behaviour through the structure that generates it, then find
the change that would alter it.

**Triggers:** "why does this keep happening", "feedback loop", "leverage point",
"systems archetype", "iceberg", "second-order effects", "fix the system", "what
are we not seeing", "whose perspective is missing".
During an acute incident, stabilize first. For the cause of one failure use
`systematic-debugging`.

## Methods

| Method | Use when | File |
| --- | --- | --- |
| **Iceberg** | walk from a symptom down to structure and beliefs | [references/iceberg.md](references/iceberg.md) |
| **Causal loop** | map feedback, test a proposed intervention | [references/causal-loop.md](references/causal-loop.md) |
| **Find archetype** | the pattern looks familiar: fixes that fail, shifting the burden | [references/find-archetype.md](references/find-archetype.md) |
| **Find leverage** | decide where to intervene (Meadows' 12 levels) | [references/find-leverage.md](references/find-leverage.md) |
| **Concept map** | lay out entities and their relationships | [references/concept-map.md](references/concept-map.md) |
| **DSRP** | find unexamined boundaries, groupings, hand-offs, viewpoints | [references/dsrp.md](references/dsrp.md) |

Most recurring problems chain causal loop → find archetype → find leverage. Read
only the files you use. [references/foundation.md](references/foundation.md)
helps when boundaries are disputed or the dynamics may mislead.

## Rules

- Explain through structure (loops, delays, incentives, flows, beliefs), never
  through the last event or a person.
- Start from the facts and paths supplied, and read them. Check at its source any
  fact the conclusion rests on. A caller's hypothesis is not a fact. Keep any
  further search to named paths.
- Keep evidence and inferred mechanism visibly apart. Mark inferred links.
- Trace every recommended change through at least one round of its own feedback,
  with second-order effects named.
- Recommend the highest-leverage change that is actually feasible, with a
  concrete first move and a date to re-evaluate.
- Name the specific file, rule, metric or mechanism to change. Carry the
  measured facts through so the effect can be checked against the same numbers.
- Say what each important boundary left outside, and look there before calling it
  empty.
- View the system in more than the grouping it arrived in, and from more than
  its builder's viewpoint, when that could change the conclusion.
- Describe a relationship the conclusion depends on by what crosses it, what
  each side assumes, and how it fails. Never as a bare arrow.
- The actors are whatever really acts. In a one-operator AI setup that is
  models, skills, scheduled jobs, docs and the operator. Don't invent an
  organization or its politics.
- Match the length asked for. A brief pass gives the structure, the leverage
  point and the first move.

Diagrams can stay as text. Mermaid or Graphviz source works when a picture helps.

## Examples

- "The router issues routes, the new model declines X% of them, and delegation
  fell from A% to B%." → Causal loop, then find leverage: named loops, and the
  one rule or meter to change, judged against the A→B figure.
- "A dashboard metric was frozen for months and nobody noticed." → Iceberg, find
  archetype, find leverage: the structure that let it die silently, and a change
  that catches the whole class.
- "Every component passes its own checks and the result is still wrong." → DSRP,
  then causal loop on the hand-off nobody owns.

---
Adapted from LifeOS v10.0.311.1, Copyright (c) 2025-2026 Daniel Miessler, MIT
License. Full text: `LICENSE-LifeOS.txt` in the parent `thinking/` folder.

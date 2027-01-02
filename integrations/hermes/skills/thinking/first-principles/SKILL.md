---
name: first-principles
description: "Use when limits feel inherited. Rebuild from hard facts."
version: 1.0.0
author: "Daniel Miessler (LifeOS FirstPrinciples); Hermes port by Your Company"
license: MIT
platforms: [linux, macos, windows]
evals: "Verified by a reviewer, who checks each constraint's class against its stated evidence and the problem domain, and that the rebuilt solution rests only on the hard constraints. Proven wrong by: a claimed hard constraint with no support, or a material assumption missing from the classification or carried into the rebuild as fact."
metadata:
  hermes:
    tags: [thinking, first-principles, constraints, assumptions, design]
    related_skills: [systems-thinking, superior, before-you-build, brainstorming]
---

# First Principles

Break a problem down to its fundamental truths and rebuild the solution from
there, instead of copying what already exists. This is analysis, not
implementation: a request to fix something is done directly.

**Triggers:** "first principles", "challenge assumptions", "is that a real
constraint", "rebuild from scratch", "start over", "question everything".
For feedback loops and recurring problems use `systems-thinking`.

## What good looks like

- Only physics, math, verified fact or a truly immutable requirement is called
  fundamental. Market prices, best practices and policies are shown to be
  convention and taken apart.
- The subject's irreducible function is stated as an outcome, not a mechanism
  ("pick the right model for a piece of work", not "a router"), and every
  component is marked as serving it or not. Cost is worked out from
  fundamentals only when cost is part of the question.
- Length matches the request. A brief pass returns the irreducible job, the
  classification with evidence, and the key insight in a few lines.
- A full run ends with a solution rebuilt from the hard constraints, compared
  with the current approach, plus the one assumption that was limiting it.

## Steps

| Step | Use when | File |
| --- | --- | --- |
| **Deconstruct** | "what is this made of", "break it down", costs or complexity that seem fixed | [references/deconstruct.md](references/deconstruct.md) |
| **Challenge** | "is that a real constraint", "we can't do X" with no evidence | [references/challenge.md](references/challenge.md) |
| **Reconstruct** | "rebuild from scratch", hard constraints already known | [references/reconstruct.md](references/reconstruct.md) |

A full analysis runs them in order. Each also runs alone when its input is
already in hand. Read only the file for the step you are on.

## Constraint classification

Every step uses this one table.

| Type | Definition | Test | Examples | Can change? |
| --- | --- | --- | --- | --- |
| **HARD** | Physics, math, reality | Would violating this break laws of nature? | Speed of light, thermodynamics | No |
| **SOFT** | Policy, choice, convention | Could a decision-maker change this? | "We use AWS", budget limits | Yes |
| **ASSUMPTION** | Unvalidated belief | Has this been tested? What is the evidence? | "Users won't accept that UX", "too expensive" | Maybe false |

## The core distinction

Most reasoning is by analogy: how did we solve something similar, what do others
do, then copy it with tweaks. That inherits everyone else's assumptions and
treats convention as physics, so you polish the suitcase instead of inventing
wheels. First principles splits what is immutable from what is merely inherited,
then rebuilds from only the parts that cannot change.

- **By analogy** (default, often wrong): copies existing solutions with slight
  variations.
- **From first principles** (this skill): asks "what is this actually made of?"
  and rebuilds from irreducible facts.

## Load-bearing rules

- **Market prices and best practices are not fundamental truths.** "Hosting
  costs $10K/mo" is convention. Deconstruct it to compute and material cost
  before accepting it.
- **Optimize function over form.** Work on what you are trying to accomplish,
  not how it is traditionally done.
- **Rebuild, don't patch.** When the assumptions are wrong, start from the hard
  constraints. Solutions from unrelated fields often apply.
- **Soft does not mean ignorable.** A budget, security gate or preference the
  operator set can change only if the operator changes it. Name it, show what
  removing it would unlock, and ask.

## Output for a full run

```markdown
## First Principles Analysis: [Topic]

### Deconstruction
- **Constituent parts**: [fundamental elements]
- **Actual values**: [real costs/metrics, not market prices]

### Constraint Classification
| Constraint | Type | Evidence | Challenge |
|---|---|---|---|
| [X] | Hard/Soft/Assumption | [why] | [what if removed?] |

### Reconstruction
- **Fundamental truths**: [only the hard constraints]
- **Optimal solution**: [built from fundamentals]
- **Form vs function**: [are we optimizing the right thing?]

### Key Insight
[One sentence: what assumption was limiting us?]
```

## Gotcha

Upstream measured that the core distinction, the load-bearing rules and the
worked example in `challenge.md` earn their place: cutting all three made the
skill lose its A/B test. Keep them when editing.

## Example

"Cloud hosting costs $10,000/month. That's just what it costs." → Deconstruct:
list what the bill pays for (compute, storage, bandwidth, managed services),
price the compute actually needed, and name the rest as convenience being
chosen.

---
Adapted from LifeOS v10.0.311.1, Copyright (c) 2025-2026 Daniel Miessler, MIT
License. Full text: `LICENSE-LifeOS.txt` in the parent `thinking/` folder.

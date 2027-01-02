---
name: aperture-oscillation
description: "Use when scope is unclear. Compare narrow and wide views."
version: 1.0.0
author: "Daniel Miessler (LifeOS ApertureOscillation); Hermes port by Your Company"
license: MIT
platforms: [linux, macos, windows]
evals: "Verified by a reviewer, who compares the narrow and wide answers and checks that the synthesis keeps the real tactical and strategic tensions in the question. Proven wrong by: a material tension omitted, collapsed or misrepresented, or a wide answer that only restates the narrow one."
metadata:
  hermes:
    tags: [thinking, scope, design-tension, coherence, tactical, strategic]
    related_skills: [iterative-depth, superior, writing-plans]
---

# Aperture Oscillation

Hold one question constant and answer it at two zoom levels: narrow (what the
component wants to be on its own) and wide (what the system needs it to be). A
third pass names where the two answers disagree. That gap is the output. The
point is to catch a component that works alone but fights the system before the
build commits to it.

**Triggers:** "oscillate scope", "zoom in and out", "tactical vs strategic",
"is this the wrong scope", "does this fit the system".
`iterative-depth` varies the lens instead of the scope. When both apply, run it
first (understand the problem), then this (see where the solution fits).

## Inputs

- **Tactical target:** the specific thing being built, designed or decided.
- **Strategic context:** the bigger goal, system or purpose it serves.
- **Current state (optional):** criteria, decisions or constraints already set.

If they are not given, take them from the conversation and the project's own
docs (brief, `AGENTS.md`, current state), and state them before starting. It
fits best before acceptance criteria are written, or before an approach is
committed.

## Three passes

1. **Narrow, component first.** The system is background. Capture the thing's
   own logic, patterns, conventions and interfaces, and what a good
   implementation looks like in isolation.
2. **Wide, system first.** Answer the *same* question with the component derived
   from the system: coherence with adjacent pieces, alignment demands, and
   constraints that local thinking misses.
3. **Synthesis.** Name every divergence, with a resolution and a scope
   recommendation for each, and end on ALIGNED or DIVERGENT. If the answers
   agree, "no divergence" is the finding; say so.

## Never

- Let the wide answer restate the narrow one. That means the scope never
  shifted; redo the pass.
- Run when target and context are essentially the same thing. Stop and suggest
  `iterative-depth`.
- Add passes beyond three.

## Output

```
APERTURE OSCILLATION
Tactical target: [1-2 sentences]
Strategic context: [1-2 sentences]

Narrow (component first): [what the component wants to be]
Wide (system first): [what the system needs it to be]

Divergences: [each point where they disagree]
Design tensions: [each tension + recommended resolution and scope]
Criteria to add, refine or forbid: [what this changes in the definition of done]

Coherence: [ALIGNED | DIVERGENT, one-line verdict]
Key insight: [what a single scope would have missed]
```

## Example

Target: "Add webhook support to the feed system." Context: "the feed is one
pipeline inside a larger workflow engine."

- Narrow: a standard webhook receiver with queue and retries.
- Wide: webhooks must use the engine's action pattern and its existing queue.
- Synthesis: a standalone service conflicts with an engine action. Build it as
  an action, because pipeline coherence matters more here than independence.

---
Adapted from LifeOS v10.0.311.1, Copyright (c) 2025-2026 Daniel Miessler, MIT
License. Full text: `LICENSE-LifeOS.txt` in the parent `thinking/` folder.

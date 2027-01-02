---
name: iterative-depth
description: "Use when requirements feel thin. Examine via 2-8 lenses."
version: 1.0.0
author: "Daniel Miessler (LifeOS IterativeDepth); Hermes port by Your Company"
license: MIT
platforms: [linux, macos, windows]
evals: "Verified by a reviewer, who checks that each lens added at least one testable criterion that a single pass over the same problem missed. Proven wrong by: passes that repeat one lens, a missed material edge case, or a criterion with no support in the problem or its context."
metadata:
  hermes:
    tags: [thinking, requirements, edge-cases, lenses, acceptance-criteria]
    related_skills: [aperture-oscillation, before-you-build, writing-plans]
---

# Iterative Depth

Examine one problem through several structurally different lenses and merge what
each surfaces into acceptance criteria that a single pass misses.

**Triggers:** "explore deeper", "multi-angle", "blind spot check", "what am I
missing", "surface hidden requirements".
For zooming between component and system use `aperture-oscillation`.

## Steps

1. Gather the request, its context, and any criteria that already exist.
2. Choose lenses from [references/lenses.md](references/lenses.md) that fit the
   problem: failure for security, experiential for UX. Any order.
3. Run two to eight passes. Each later pass extends or refines earlier findings.
   **Stop at the first lens that only repeats them**, usually by about the
   fifth.
4. Merge: remove duplicates, keep the most specific version of each criterion,
   and list criteria found by several lenses first.
5. Return the result to whoever asked: the plan being written, the calling
   skill, or the operator. Run this before criteria are final, not after.

Passes can run inline, or as parallel `delegate_task` subagents when the user
wants depth. Parallel passes cannot build on each other, so the merge must do
that work.

## What good looks like

- Every criterion is testable with a yes or no, short (about 8-12 words), and
  phrased as a state, not an action.
- Changes to existing criteria say what changed and why.
- Anti-criteria (failures that must not happen) are included.
- At least one finding appeared only because two lenses collided. If there is
  none, say so; do not invent one.
- No lens is added for its own sake. A run that surfaces nothing new says so.

## Output

```
ITERATIVE DEPTH ({N} lenses)
Lenses used: [names]
Counts: [new] new, [refined] refined, [anti] anti-criteria

New criteria:
- [one line each]
Refined criteria:
- [one line each, with what changed]
Anti-criteria:
- [one line each: must not ...]

Key insight: [the finding a single pass would have missed]
```

## Background

[references/foundation.md](references/foundation.md) lists the 20 techniques the
method draws on. Read it only to justify or explain the method.

## Example

"Inline, no agents: 3 quick passes over the private vs public route for security
issues." → Three fitting lenses, new criteria and anti-criteria for each route,
and the cross-lens finding.

---
Adapted from LifeOS v10.0.311.1, Copyright (c) 2025-2026 Daniel Miessler, MIT
License. Full text: `LICENSE-LifeOS.txt` in the parent `thinking/` folder.

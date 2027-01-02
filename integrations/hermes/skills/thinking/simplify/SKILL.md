---
name: simplify
description: "Use when something is bloated. Survey, propose, prove cuts."
version: 1.0.0
author: "Daniel Miessler (LifeOS Simplify); Hermes port by Your Company"
license: MIT
platforms: [linux, macos, windows]
evals: "Verified by the target's own tests and probes, run before and after and compared by a reviewer, showing that every behaviour a dependent relies on survived. Proven wrong by: a baseline check that passes fewer cases after Apply than before, or a fresh reference search that finds a caller of a removed name."
metadata:
  hermes:
    tags: [thinking, simplify, refactor, dead-code, duplication, cleanup]
    related_skills: [test-driven-development, systematic-debugging, writing-plans]
---

# Simplify

Make a file, skill, tool, subsystem or repo smaller and clearer without breaking
anything that depends on it. The central rule: a cut never drops a behaviour a
dependent or requirement relies on, and anything the evidence cannot explain
stays.

**Triggers:** "simplify this", "remove cruft", "dedupe", "dead code", "this has
gotten bloated", "what can we delete", "strip this down without breaking it".
Not for bug hunting.

## Three stages

| Stage | Use when | File |
| --- | --- | --- |
| **Survey** (read-only) | "simplify X", "what can we delete", "is this dead" | [references/survey.md](references/survey.md) |
| **Propose** | follows Survey; "what would you cut" | [references/propose.md](references/propose.md) |
| **Apply** | the operator approved specific rows | [references/apply.md](references/apply.md) |

"Simplify X" runs Survey, then Propose, **and stops**. A request to simplify is
not approval of any particular cut. Survey-only requests stop after the survey.

## Records

Each stage writes its record so the next builds on evidence, not memory. Use one
folder, called `<records>` in the stage files: the project's existing plans or
docs folder plus `simplify/<slug>/`. If the project has neither, ask where.
These records are the only files Survey and Propose create.

## Rules

- No element is cut on looks. Each cut rests on a survey finding with its
  searches cited.
- Nothing changes until the operator approves the specific rows. Deleting
  anything irreplaceable needs its own yes.
- Fewer lines is not the goal. A change that makes the target harder to
  understand is not a simplification.

## Gotchas

- **Zero search hits does not mean dead.** Code is often called by string: cron
  jobs, hooks, systemd units, config keys, skill tables, spawned commands,
  dynamic imports.
- **Files can change mid-run.** Other agents write to the same trees. Re-read a
  file before editing it.
- **One pattern applied at many sites can change behaviour no test covers.**
  Read a sample of its diffs against the original, as well as running the tests.

## Example

"simplify scripts/report.py" → Survey, then Propose: purpose, every caller,
findings per function, test baseline, and a ranked table of cuts held for
approval. "Yes, but skip 4" → Apply lands the other rows as separate commits,
with the same pass count before and after.

---
Adapted from LifeOS v10.0.311.1, Copyright (c) 2025-2026 Daniel Miessler, MIT
License. Full text: `LICENSE-LifeOS.txt` in the parent `thinking/` folder.

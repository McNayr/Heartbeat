# DSRP

Read a system, plan, design or idea through four patterns: what it separates
from what (Distinctions), how it is grouped (Systems), what its links carry
(Relationships), and whose viewpoint built it (Perspectives). Report the gaps
that would change a decision. The framework is Derek and Laura Cabrera's.

## Done when

- **Distinctions.** Every boundary the conclusion rests on names both sides.
  Anything on an unexamined other side (an unmeasured surface, an out-of-scope
  bucket, a default category) is opened before it is read as empty.
- **Systems.** The subject is grouped at least two ways: as it arrived (owners,
  folders) and by what flows end to end (a request, a goal, one person's path).
  Anything healthy in one and failing in the other is reported.
- **Relationships.** Each one the conclusion depends on says what crosses it and
  which way, what each side assumes, who owns it, and how it fails.
- **Perspectives.** Name the viewpoint the subject was built from, then look
  from at least two others that really touch it: a first-time user, an
  adversary, a downstream caller, a later maintainer.
- Each proposed change is traced to what reacts to it: the cost to a neighbour,
  and other goals it feeds or starves.
- Findings come first, ranked by the decision each would change, tied to
  evidence read at its source. Inferred ones are marked.

## Never

- Fill four headings for completeness. A pattern that found nothing gets one
  line.
- Invent a viewpoint that does not touch the system, or a relationship that is
  only missing. Flag the gap.
- Let an alternative grouping blur who owns what. It is only a diagnostic view.
- Work out loops, delays or polarity here; use `causal-loop.md`.

## Output

```
DSRP READ: [subject]
BUILT FROM: [the viewpoint the subject assumes]

FINDINGS (ranked by the decision each changes):
1. [D|S|R|P] [finding] | evidence: [path or fact] | changes: [decision]

DISTINCTIONS: [boundary] | other side: [...] | [sorted / unexamined]
SYSTEMS: given grouping [...] | flow grouping [...] | mismatch [...]
RELATIONSHIPS: [A to B] | carries | assumes | owner | fails by
PERSPECTIVES: from [point]: [what exists only from here]
NOTHING NEW: [patterns that surfaced nothing]
```

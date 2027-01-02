# Concept Map

A Novak-style map that answers one focus question with labeled propositions and
cross-links between regions.

## Done when

- It answers one stated question with 10-30 concrete noun concepts at similar
  granularity. Split anything over 30-50 into regional maps.
- Every concept-link-concept reads as a meaningful statement.
- Cross-links show dependencies between regions that the hierarchy hides.
- Hierarchy runs general to specific. A flat map is fine when concepts share a
  level.
- Components come from the system's current docs or files, never from memory.

## Never

- Leave an unlabeled edge or an orphan concept.
- Fabricate a relationship because a cross-link seems missing. Flag it.
- Do dynamic causal analysis here; that belongs in `causal-loop.md`.

## Output

```
CONCEPT MAP: [topic]
FOCUS QUESTION: [...]

HIERARCHY:
  [C1]
    ├─ [C2]
    │   └─ [C5]
    └─ [C3]

PROPOSITIONS:
- [C1] → contains → [C2]
- [C2] → uses → [C5]

CROSS-LINKS:
- [C5] → feeds back into → [C3]: [what it reveals]

KEY INSIGHTS:
- [...]
```

The result seeds the structure layer of `iceberg.md` and the candidate variables
of `causal-loop.md`.

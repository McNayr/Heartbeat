# Causal Loop

A causal loop diagram (CLD) that explains repeated behaviour through named
feedback loops, and shows how a proposed intervention plays out.

## Done when

- It answers one stated question with 5-15 quantities that can rise or fall,
  preferably 5-7. Keep soft variables that matter, such as trust.
- Every arrow has a one-sentence mechanism, a polarity, and any delay that is
  significant relative to the system's rhythm.
- Every loop closes back to its start and is classified by counting negative
  arrows: even, including zero, is reinforcing (R); odd is balancing (B).
- Each R loop names what it amplifies and its limit. Each B loop names its goal
  and what sets that goal.
- Current and emerging dominant loops, and the effect of delays, are stated.
- The intervention is traced through first-order arrows, second-order loop
  changes, and the state after delays, including untargeted variables and
  balancing pushback.
- The recommendation names one feasible variable, arrow, loop or boundary.

## Never

- Collapse intermediate causes: A→C→B is not drawn as A→B.
- Invent a balancing loop because none was found. Recheck the model's boundary.
- Chart the event chain of one outage. The diagram explains behaviour over time.

## Notation

- (+) means same direction; (−) means opposite direction; `||` marks a delay.
- Mark outside variables (no incoming arrows) as exogenous.
- Use stock-and-flow notation when the CLD cannot determine the behaviour; see
  `foundation.md`.

## Output

```
CAUSAL LOOP DIAGRAM: [topic]
QUESTION: [what this answers]

VARIABLES: [list; mark exogenous]

ARROWS:
- [A] →(+) [B]: [mechanism]
- [B] →(−) [C] ||: [mechanism, delay]

LOOPS:
- R1 "[name]": A → B → C → A. Amplifies [...]; limited by [...]
- B1 "[name]": A → D → E → A. Goal [...]; set by [...]

DOMINANT NOW: [loop]
EMERGING: [loop, and when]

INTERVENTION:
- Proposed / intended effect:
- Pushback: [which loop resists]
- After delays:
- Recommended: [the one leverage point]
```

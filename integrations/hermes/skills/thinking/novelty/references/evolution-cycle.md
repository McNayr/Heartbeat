# Evolution Cycle

Produce an evolved portfolio of hard-to-vary causal explanations. Run the phases
in the order of the table in `SKILL.md`, for as many cycles as the budget
allows.

## Done when

- The phenomenon and its evidence boundary are stated, drawn from observations,
  anomalies, mechanisms, constraints and serious rivals in the input.
- Real variation reached selection: strange but structured hypotheses;
  candidates from counterfactuals, role reversals, scale changes and causal
  leaps; disciplines collided without early consensus; recombined causal
  families with mutated assumptions.
- Each cross-domain transfer is deliberately imperfect and states its useful
  mismatch.
- Every candidate's test status records its challenge against observations,
  constraints, evidence and feasible interventions.
- Explanatory selection ran before SELECT.
- Every survivor has the eight parts in `explanatory-selection.md`, plus its
  lineage and test status.
- The next population is seeded from survivors and from useful mechanisms in
  rejected lineages.
- The revised selection rule reflects what survived and what was falsely
  attractive.
- The run stops when the cycle budget is spent, evidence decisively favors a
  portfolio, constraints rule out the candidates, or cycles stop teaching
  anything. It says which, and what would justify resuming.

## Never

- Return a brainstorm in place of an evolved portfolio.
- Advance a candidate that merely fits, relabels or decorates the phenomenon.
- Discard useful mechanisms from rejected lineages.

## Running it

Work inline by default. When the user wants depth, independent parts (SALON
lenses, separate causal families) can go to parallel `delegate_task` subagents.
Dependent phases stay in order, and the main session alone selects survivors and
writes the result.

## Output

1. Phenomenon and evidence boundary
2. Survivor portfolio: causal core, lineage, necessary components, stress-test
   results, next experiment
3. Wildcards and retired mechanisms
4. Evolution report: cycles run, what changed, why it stopped
5. Revised selection rule

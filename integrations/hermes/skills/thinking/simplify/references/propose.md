# Propose

A ranked set of simplifications built on the survey, held for the operator's
yes. If `<records>/survey.md` is missing any of its four headings, finish Survey
first.

## Done when

- Every change cites the survey finding it acts on and names its move:

| Move | Meaning |
|---|---|
| delete | remove dead code or cruft |
| merge | fold duplicates into one survivor |
| inline | collapse an over-abstraction |
| relocate | move rarely used detail to an on-demand reference, behind a pointer |
| tighten | same behaviour in less code or prose |

- Each also gives the exact text or code touched, estimated size saved, and risk.
- Each lists what it preserves: every dependent and requirement touching the
  element, how it stays served, and the check that proves it (a baseline command
  or a new probe for an uncovered behaviour).
- Changes are ranked with the largest reduction at the lowest risk first, in
  groups that can land and be verified alone.
- `<records>/proposal.md` has non-empty `CHANGES`, `PRESERVED` and `PARITY`
  headings, and the proposal is shown to the operator.

## Never

- Apply anything in this stage.
- Touch a load-bearing or unknown element without saying which dependent moves
  and how it stays served.
- Propose a merge that loses a distinct behaviour, option, path or name. If the
  survivor cannot carry them all, the originals stay.

## Output

1. A table: number, move, target, saved, risk, parity check.
2. Every unknown element left untouched.
3. The proposal's path.

## Approval

- The proposal ends the turn. The operator approves rows by number, or all.
- Mark **IRREPLACEABLE** any row that deletes the operator's own words, a data
  store, live infrastructure, or anything that cannot be regenerated. Approving
  "all" does not cover these. Each needs its own explicit yes.

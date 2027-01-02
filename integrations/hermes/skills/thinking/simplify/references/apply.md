# Apply

Land the approved simplifications with before-and-after parity proven. Requires
`<records>/proposal.md` and the operator's approval of specific rows.

## Before the first edit

- Run `git status`. Leave other people's changes alone and never stage them.
- Re-read any file that changed since the survey, and re-check its finding.

## Done when

- The diff contains only approved changes, each mapped to a proposal row.
- Every baseline check passes with at least the same count as before, and every
  parity probe in the proposal ran and passed.
- Interfaces are captured again in `<records>/interfaces-after/`, and
  `diff -r interfaces interfaces-after` is empty, except for differences an
  approved row named. Any other difference reverts its group.
- After a delete, merge or inline, a fresh search for each removed name finds no
  remaining caller.
- Each approved group is its own commit, staged by explicit path, with a message
  naming its rows. If the operator has not asked for commits, leave the groups
  uncommitted and say so.

## Never

- Land a group whose parity check failed or did not run. Revert only that
  group's own edits, report it, and continue with the rest.
- Edit a test or probe to make a simplification pass. A failing check means the
  change was wrong.
- Push or deploy. This stage ends in the local repo.
- Add a cut found along the way. It goes back through Propose.
- Delete an IRREPLACEABLE row without the operator's yes for that row by name.

## Output

- One line per proposal row: landed, reverted or skipped, with its commit hash.
- Each check before and after, side by side.
- The measured reduction (bytes, lines, files, symbols) next to the estimate.

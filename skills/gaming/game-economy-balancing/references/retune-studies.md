# Retune studies

Read with step 5 of `SKILL.md` when a retune needs a measured pick before any code is written: a ceiling or pace target is missed, and there are candidate cures to compare. The study stage commits nothing. Once the rule-maker has ruled the pick, the apply stage pins it test-first.

## Stage A: inventory and screen

1. From the code at the head, list every rule that moves the target once the cure's branch can bind. Give each its file:line and its formula in plain words. Also list each one-time multiplier on the whole payout (step 6).
   - Read the code, not the docs: the docs go stale under the tasks that built the rule.
2. Write the candidates, rules first and then numbers.
   - Each candidate is one change on an archive copy (`git archive <head> | tar -x -C <scratch>`), kept as a patch that applies to a fresh copy.
   - Name each candidate that breaks one of the owner's calls. It may be measured as a bound, but never picked.
3. Screen each candidate on the set that misses at that head. Judge the other verdicts and the first-hour report there too.
   - A cure that binds only past a late milestone leaves the first-hour report byte-identical. Verify that once, on the lead candidate.
4. Stop and report the table. A screen ranks cures; it does not size them for another tree.

## Stage B: judge on the merged tree

- Build the tree the cure must survive in: the integration head merged with every pending task that changes the target's inputs.
  - Use `T=$(git merge-tree --write-tree <integration> <task tip> | head -1)`, then `git archive "$T"`.
  - Build it once, and keep it for the whole stage. Name both heads and the tree id in every sidecar.
  - If a pending task's sim code changes before it lands, the controller says whether to replay.
  - Why: a task that adds income changes which set binds. Seen: on the screen's tree the save-for-wall set missed. With the creds-to-keys sink merged, the calibrated set needed a cut of over x26.6, while save-for-wall needed only x1.49 (`task-22.8c-study-report.md`, A4).
- Play the no-cure baseline on every set first. It holds the verdicts the pick must keep, and it names the binding set.
- Climb in notches.
  - Start at the screen's likely pick, and climb one notch at a time until a notch misses under any judging set. Then play one notch below the start.
  - The passing notches then run without a gap, and each one has played neighbours.
  - Play the binding set first at each notch. A miss there ends the climb, and the other sets need not be played at that notch.
  - Several notches' binding plays may run at once.
- Some sets never enter the cure's branch: under that player the milestone never comes. Play such a set on the base and on the pick only, and compare the two plays byte for byte.
- Apply the pick rule in this order, and write it down as applied, tie-breaks included:
  1. The target is met under every set.
  2. Every other verdict of the merged baseline is kept.
     - That includes a target the base already misses: it prints as it did, and curing it is not this retune's job.
     - Read the base's verdict before calling any miss new.
  3. The first-hour report stays byte-identical, and its pinned figures are unchanged.
  4. Among the passing notches, take the one whose one-notch neighbours pass most often. A neighbour that was not played counts as failing.
  5. Ties go to the smallest departure from the plan's figure.
- Fix the pick as soon as no pending play can change it, and start the pick-only plays then (the sets that never enter the branch, and the first-hour report), beside the neighbour plays still running.
  - A notch whose two neighbours both pass, and which wins any tie on departure, cannot be overtaken: a pending play can at most make another notch tie it.
  - Start a one-off engine by hand only once the driver's queue has nothing left to start, so that the two never race for the last slot.
  - Seen: once 0.20's wall met, 0.15 had both neighbours passing. 0.05's wall could only make 0.10 tie, and the tie went to 0.15 as nearer the plan's 0.5. So the pick's every8, double and first-hour report ran beside 0.05's wall, not after it (`task-22.8c-study-report.md`, B5).
- When the same tree plays byte-identical sets (the plays are deterministic), repeat plays add nothing. The neighbour rule is the margin against a figure that sits near the line.
- A study child with a long context pays for every look it takes. Have it drive all plays from one background script that waits for engine slots (the host's cap, and free memory), and have it look every ten minutes.

## The apply stage

- Rule the study's arithmetic into the apply's brief in its order of operations, with the study's patch as the reference (its scratch doc lines stay out). Floating-point sums and products depend on their order, so the same formula written another way can move a late figure and break the byte comparison below.
- Hold the apply's plays to the study's plays at the pick, byte for byte. Cut each set's runs report on both sides and `cmp` the cuts: `awk '/runs report:/{f=1} f{ if ($0=="") exit; print }' <file>`. Whole probe outputs differ in their banner and engine-time lines, so an uncut compare reads DIFFERENT for nothing.
  - A difference is a finding the apply reports. The TR table against the integration head then decides acceptance.
  - Seen: all four sets at the apply's head matched the study's plays at the pick, and each whole probe output differed by one engine-time line (`task-22.8c-evidence/sets/whole-diff-k015-run1.txt`).
- The sets that never enter the cure's branch, and the first-hour report, must also equal the integration head's tagged set: `cmp` them against it.

## Which cure

- Prefer the cure that keeps late progression.
  - A smaller step per level past a milestone keeps runs getting deeper.
  - A bend on the held currency's income meets a ceiling at a cost no target catches: runs that stop getting deeper.
  - Seen: the bend met with x6.18e4 of headroom, but held late depth at 2,050 to 2,150 m from 5:00 to 10:00. The kit step at 0.1 a Mk met with x112, and reached 2,550 to 2,650 m by 10:00, against the base's 2,750 m (`task-22.8c-study-report.md`, A3 and its concerns).
- A cure that rewrites a design section is the owner's call.
  - Hold it as the fallback, and do not play it.
  - Stop only once the cures within your remit are exhausted, and put it to him then.
- A cure that amends one of the controller's own calls, which the owner can veto, goes ahead. It joins his veto list, with its measured figure, when the pick is ruled.
- Size every cure by playing it (step 5), never by replaying its payouts.

## Rulings around the study

- A content task that breaks a ceiling target owned by a downstream retune does not retune inside itself.
  - Bind its miss to the retune, which measures with the content merged, so the cure is tuned once.
  - Give the build a dated revert line: if the retune has not landed by the cut, revert the content's landing before the device build. The exception is a retune whose review has passed and whose landing alone remains.
  - Name that revert in the content's landed block as `git revert -m 1 <the merge of the task branch>` on the integration branch. A landing that merges main after the task leaves main's merge at the head, so a revert of the head undoes main's docs and leaves the content in.
- A later retune of a sink's pace re-judges an extrapolated ceiling on every set. The two-point extrapolation reads the slope between its anchors (step 6), so a slower sink can raise the figure.
- Give the owner a ceiling as the hour of play at which each set crosses it, beside the 100 h figure and its headroom (the ceiling over the figure). A plain-language status reads "about 56 hours of play", not 6.6e17.
  - The 100 h figure is a power law through E5 and E10, the Echoes paid by 5:00 and by 10:00: k = log2(E10/E5), and t hours pay E10 x (t/10)^k.
  - A set with headroom H at 100 h then crosses the ceiling at 100 h x H^(1/k). Seen: headroom x0.0137 under the calibrated play and x0.411 under save-for-wall gave crossings at 56.1 h and 81.2 h, and the cure needed about a 73-fold cut (1/0.0137) (`baseline/pace-runs-his-de91d0c.txt`, `pace-runs-wall-de91d0c.txt`).
  - Quote the hours again from each landing's tagged set, naming the head: they move at every landing that moves the pace (step 5). Seen: the sink's landing took the calibrated play from 158.1 h to 56.1 h, and save-for-wall from 74.6 h to 81.2 h.
- While the study runs, keep the sim it measures still.
  - Limit the fix rounds of the tasks in its tree to tests, docs, and UI the scripted player never calls. Grep the player for the page's functions to confirm that.
  - Defer behaviour-neutral sim refactors to the fix wave.
  - Otherwise the tree the study measured is not the tree that lands.
  - At each such task's landing, diff the study's tree against the landed head over the code dirs (`git diff --stat <tree> <landed head> -- game tools`). When it lists only those files, the study's plays stand for the landed head: ledger the diff as that basis instead of replaying them. Seen: after a fix round of test helpers, test asserts and a UI buy cap, the merged tree's four no-cure sets matched the landed head's byte for byte.

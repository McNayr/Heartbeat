# Calibrating the scripted player to his saves

Part of `game-economy-balancing`, procedure step 3. Use it when a reset loop's
payout steps are judged against his saves and the scripted player does not
reproduce them. Start from SKILL.md's reset-loop rule: set the player's reset
rule beside his save's run log, run by run, before judging any payout-step
target.

## Procedure

1. Probe one hypothesis per run (a hook constant in a throwaway copy, its
   default the committed behaviour), combine only what moved the measure
   alone, and judge the step over as many resets as his saves hold. A median
   over fewer resets reads the early regime alone: the steps fall once each
   run's depth reaches walls its income cannot outgrow, so a short window
   passes where the whole record fails. Seen: six hypotheses together tracked
   his first seven payouts within 2x, then stepped a median x2.19 from the 8th
   reset on against his x7.89; their median from the 4th read x3.35 over 10
   resets and x2.37 over his 17 (`task-21.6-evidence/fix1/probes/table-run1.txt`,
   `windows-run1.txt`).

2. Keep the hooks that reproduced part of his record as named options of the
   scripted player and the pace tool, off by default and added test-first.
   With them off, every committed baseline must stay byte-identical: the
   targets and their tests were set on the default player, so a default that
   moved would move them all mid-plan. Save the calibrated run as a baseline of
   its own, and state at its head which regime it reproduces and which it does
   not. A later retune then knows which rows are evidence and which show the
   player's limit.

3. When the calibrated player tracks his early resets but not his late ones,
   judge which regime matters by where his next build starts. A build that
   loads his save continues from his last reset, so the regime the player
   misses is the one he will play. Before tuning against that regime, play the
   sim from his own save (decoded through the save codec in a throwaway copy,
   never copied into code), and set each step beside his record's at the same
   reset. Steps that match put the gap in the player's trajectory (what it buys
   on the way there), so candidates can be judged from his save too. Steps that
   miss mean the sim's run at his stage differs from his own, and a tuning made
   there inherits that difference.
   - A table of his saves' state beside the player's at the nearest reset
     (depth, each generator's level, the stats the gates read, the prestige
     currency held and spent), with the largest ratios marked, shows where to
     look.
   - Read its purchases and its currencies apart. Purchases within a small
     factor of his, while his currencies run orders of magnitude ahead, put
     the gap in what he earns at equal purchases, not in what the player buys.
     Next, list each way he earns that the scripted player never uses (a
     gesture it never makes, a reward it never takes) and how the save counts
     each currency, and probe them one per run before any retune. Seen: bought
     counts within about x1.5 of his at his 11th and 17th resets, while the
     Echoes he held ran x19 and x81,000 ahead of the player's
     (`task-21.6-report.md`, its R8 table).
   - Compare levels bought on an exponential ladder as their factor, the
     ladder's ratio to the power of the level gap, never as level over level.
     Level counts are logarithms, so a level ratio near 1 can hide the whole
     currency gap. Seen: power level 288 against 216 read x1.3, but it is
     1.35^72, about 2.4e9 times the price, the order of his x9.2e9 lead in
     lifetime creds (`task-21.6-review.md`, RC1).
   - Before probing a missed income source, split one run's lifetime gain by
     source in a probe dump (the main loop, each generator, the stay, the
     rewards). A reward sized as seconds of passive income cannot move a run
     whose income is nearly all main loop, and the split shows that without a
     probe. Seen: the shaft's pay was 99.8% of a run's creds, and a chip paid
     0.0006% (`task-21.6-evidence/review-probes/rc1-steps-run1.txt`).
   - Before a status, a ruling or a question to him names a cause of his
     record, read his saves for the state that cause needs. A cause read off
     the sim alone can rest on a state he never reached. Seen: a late runaway
     blamed on the 8th rig module, which the sim restored by 2:17, while his
     saves held 6 modules at his 11th reset and 7 at his 17th; the question
     already sent to him had to be withdrawn.

4. When the steps from his save miss, read his cadence from the saves before
   probing time levers: the strike count between two saves over the strike
   rate gives his play time per reset, and the save stamps give his clock
   time. Then check what holds each run at his state at its end (the gate's
   need against the stat, the run's creds against the next level): a run that
   a gate holds within its first minutes earns no more from longer play,
   longer stays, or a stay moved to the run's start. Seen: 24,011 strikes
   (50 min at 8 a second) over 6 resets in 30 h 53 min, so about 8 min of play
   and 5 h away a reset. From his save the sim stepped x2.28 against his
   x10.21 under 60- and 300-minute stays, 8- and 30-minute runs, saving for
   the wall's power once held at it, and the stay after the reset, every run
   stopping at the same power level (`task-21.6-evidence/fix2/probes/`).

5. When a gate holds the sim's runs short of his depth, compare the float each
   run brings to the gate against the gate's price. Measure it in steps of pay
   and as a share of the pay since the last gate.
   - A buyer that spends every step by payback arrives with one step's pay. It
     stalls wherever a gate needs more.
   - Saving only once held at the gate earns the passive trickle, which needs
     hours. Test saving from the last gate on instead.
   - Check such a rule one run at a time. Cut the play's run k at his recorded
     depth (read from his later save at run time), then judge run k+1 alone.
   Seen: the payback player reached the 2100 m wall with exactly one step's
   pay, 1.079e28, against 1.290e28 for its levels, and was held there 431 s.
   Saving on the way down, from his 12th's end, played his 13th to his 2450 m.
   It paid 1.1524e12 against his 1.1523e12
   (`task-21.6-evidence/trace-probes/float-needs-run1.txt`, `strikes-run1.txt`,
   `summary-run1.txt`).

6. When one player reproduces part of his record and an option reproduces
   another part (the payback player falls short of his late runs; saving for
   the wall plays his next run to his depth and pay), keep both and judge the
   retune under each, never under one model of him: each misses the part the
   other fits, so a tuning fitted to one goes unchecked there.
   - Bound the payout steps under both. The saver brings the most float to
     each gate, so its steps run away first. Seen: over the same two resets
     from one state, saving for the wall stepped x13.39 and x10.78 where the
     payback player stepped x1.39 and x2.14.
   - Judge the step floor under the player without the option, which stalls
     first.
   - Judge the hard limits (the prestige currency's ceiling, the overflow
     line) under both as well. The saver reaches them first, and a play at a
     ceiling stalls: a reset that pays nothing is never taken, so nothing new
     comes in reach. Seen: from a new game the saver reached the Echo ceiling
     at its 14th reset (2:25), then made no reset and found nothing new to
     buy for the run's last 30 minutes
     (`task-21.7-evidence/c13/pace-runs-3h-save-for-wall-run1.txt`).
   - Have the tuning task report and stop for a ruling when no candidate
     meets both.

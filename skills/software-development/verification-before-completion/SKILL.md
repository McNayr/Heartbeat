---
name: verification-before-completion
description: "Use when about to claim done. Run the proof, show output."
version: 1.1.0
author: Hermes Agent (adapted from obra/superpowers)
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [verification, evidence, quality, completion, testing]
    related_skills: [test-driven-development, systematic-debugging, requesting-code-review, executing-plans]
    upstream: https://github.com/obra/superpowers/tree/main/skills/verification-before-completion
---

# Verification Before Completion

## Overview

**Core principle:** Evidence before claims, always.

**Violating the letter of this rule is violating the spirit of this rule.**

## The Iron Law

```
NO COMPLETION CLAIMS WITHOUT FRESH VERIFICATION EVIDENCE
```

If you haven't run the verification command in this message, you cannot claim it passes.

## The Gate Function

```
BEFORE claiming any status or expressing satisfaction:

1. IDENTIFY: What command proves this claim?
2. RUN: Execute the FULL command (fresh, complete)
3. READ: Full output, check exit code, count failures
4. VERIFY: Does output confirm the claim?
   - If NO: State actual status with evidence
   - If YES: State claim WITH evidence
5. ONLY THEN: Make the claim

Skip any step = lying, not verifying
```

## Common Failures

| Claim | Requires | Not Sufficient |
|-------|----------|----------------|
| Tests pass | Test command output: 0 failures | Previous run, "should pass" |
| Linter clean | Linter output: 0 errors | Partial check, extrapolation |
| Build succeeds | Build command: exit 0 | Linter passing, logs look good |
| Bug fixed | Test original symptom: passes | Code changed, assumed fixed |
| Regression test works | Red-green cycle verified | Test passes once |
| Subagent completed | `git diff`/`git status` shows the changes | Subagent summary says "success" |
| Requirements met | Line-by-line checklist | Tests passing |

## Red Flags - STOP

- Using "should", "probably", "seems to"
- Expressing satisfaction before verification ("Great!", "Perfect!", "Done!", etc.)
- About to commit/push/PR without verification
- Trusting agent success reports
- Relying on partial verification
- Thinking "just this once"
- Tired and wanting work over
- **ANY wording implying success without having run verification**

## Rationalization Prevention

| Excuse | Reality |
|--------|---------|
| "Should work now" | RUN the verification |
| "I'm confident" | Confidence ≠ evidence |
| "Just this once" | No exceptions |
| "Linter passed" | Linter ≠ compiler |
| "Agent said success" | Verify independently |
| "I'm tired" | Exhaustion ≠ excuse |
| "Partial check is enough" | Partial proves nothing |
| "Different words so rule doesn't apply" | Spirit over letter |

## Key Patterns

**Tests:**
```
✅ [Run test command] [See: 34/34 pass] "All tests pass"
❌ "Should pass now" / "Looks correct"
```

**Regression tests (TDD Red-Green):**
```
✅ Write → Run (pass) → Revert fix → Run (MUST FAIL) → Restore → Run (pass)
❌ "I've written a regression test" (without red-green verification)
```

**Build:**
```
✅ [Run build] [See: exit 0] "Build passes"
❌ "Linter passed" (linter doesn't check compilation)
```

**Requirements:**
```
✅ Re-read plan → Create checklist → Verify each → Report gaps or completion
❌ "Tests pass, phase complete"
```

**Agent delegation:**
```
✅ Agent reports success → Check VCS diff → Verify changes → Report actual state
❌ Trust agent report
```

## When To Apply

**ALWAYS before:**
- ANY variation of success/completion claims
- ANY expression of satisfaction
- ANY positive statement about work state
- Committing, PR creation, task completion
- Moving to next task
- Delegating to agents

**Rule applies to:**
- Exact phrases
- Paraphrases and synonyms
- Implications of success
- ANY communication suggesting completion/correctness

## Hermes Agent Integration

- The evidence is a `terminal` (or `execute_code`) result in THIS message: run the command, read the exit code and the tail of the output, then quote the line that proves the claim ("`pytest -q` → 34 passed").
- A `delegate_task` child's summary is a self-report. Before repeating it, check `git status`/`git diff --stat` or the files it says it changed. Generated artifacts from a child or a kanban worker (images, renders, data files) get the recipe in `references/delegated-artifacts.md` before they are committed: wait for done, a re-run in scratch with hash comparison, content and licence checks, a visual check, then a commit of their own.
- Reports to the user separate three layers: **actual work** (artifacts changed), **canonical evidence** (test/build/lint commands that really ran), **ad-hoc evidence** (temporary verifier scripts, see `test-driven-development` → "Hermes Ad-Hoc Verification Fallback"). Never let the third substitute for the second.
- Anything you could not run is reported as *unverified*, with the blocker, not omitted.
- A repeat run's evidence (a concurrency or flaky-test repeat) names what ran: write HEAD, each interpreter's version, the collected node ids (`pytest --collect-only -q -k '<filter>'`) and the exact command at the top of the file, then run by those node ids. Why: a file of bare `6 passed` lines can't show a reviewer which tests ran, and a `-k` filter quietly takes in later tests whose names match.
- A probe that loads another worktree's file by path tests whatever that worktree holds when it runs. Extract the revision under review (`git show <sha>:<path> > <scratch copy>`), load the copy, and print its hash in the output. Why: sibling worktrees keep committing during a review, so a by-path load can silently test a newer revision than the one named.
- Run the check of record (the full check on your final commit) on a tree nothing touches until it ends: commit everything first, then start it. An edit that can't wait voids the run, so run it again on the new HEAD. Why: the log names the commit it started on, but each later stage reads the files when it reaches them, so a commit that lands mid-run leaves a log of neither commit. Seen in nebula-idle Task 22.2's fix round: a check started at 05:26:43, and a comment-only commit landed at 05:37:46, after check.sh's 604 s and during the direct suite run, so the check ran again (`task-22.2-evidence/fix1/check-final-16600a6-run1.run`, `commits-run1.txt`, and the log's marker line).
- In a checkout you must leave untouched (a review that is read-only on another lane's worktree), run every git command with `GIT_OPTIONAL_LOCKS=0` (or `git --no-optional-locks`). A plain `git status` rewrites the index file whenever an entry's cached stat data is stale or racy. Probed on git 2.56.1: after a `touch`, status rewrote the index, and a second status rewrote it again with the same content; with the variable set it wrote nothing, and tree-to-tree `git diff A B` and `git show` never wrote it (nebula-idle `task-21.7-evidence/fix1-rereview-probes/git_status_lock_probe-run1.out`). Why: the rewrite takes `index.lock`, so it can collide with the owner's own git command and breaks the read-only promise.
- Scope test overrides to the one command (`VAR=x ./script`), never `export` them: the terminal keeps exported variables across calls, so the next "real" run silently reuses the test value. Before calling a run verified, check the paths and targets its output names.
- A "behavior unchanged" claim (a refactor, a delegated slice that adds a mode) is proven by a differential run, not by green tests: extract the old code with `git archive HEAD <pkg> | tar -x -C <scratch>`, run old and new on the same live inputs, and `cmp` the outputs for each command variant. Run each copy from its own directory (`python -m` imports the current directory first, so `PYTHONPATH` alone runs the new code twice); pass every path-valued option explicitly (defaults resolve relative to each copy's location, so the old copy reads a missing or empty directory and reports a false diff); pin time- or usage-dependent inputs (e.g. a `--mode` flag) so both runs see the same state.
- When a refactor replaces a copied rule with a call that gains an optional parameter, feed the old wrapper the parameter's default value (its sentinel: `""`, `-1`, `null`) in the differential run, beside the values callers pass. Why: the wrapper used to treat that value as one more input, and it now takes the default's branch, so its answer changes even where no caller passes it, and only an enumerated sentinel shows that. Seen in a GDScript review: `RigMove.missing_layer(g, "")` went from "" to the walked answer in 1,577 of 3,000 probe games, with every real tag unchanged (nebula-idle `task-cwd-evidence/review1-probes/probe_equiv-run1.out`).
- A corrected measurement method must reach every copy of the old figure. Run old and new code side by side on the same input (the differential run above), so each case gets its old score and its real value. Then search every doc, plus any brief or index outside the repo that cites them, for each affected number in all its spellings (`12,345`, `12K`, a range that contains it). In evidence records (decision logs, metric tables, chronologies) add a dated correction beside the old figure rather than overwrite it, so the record stays true at its date and every citation of it can be reconciled; current-state docs take the corrected figure.
- A citation in a committed comment or report ("plan Task N, its amendment from X's review") is a claim: before committing, grep the source for the block's exact title and print the section heading above it (`awk -v n=<line> 'NR<=n && /^#+ Task /{h=$0} NR==n{print h}' <plan>`). Why: amendment blocks are often named for the task whose review raised them but filed under the task they change, so the task in the title is not the section the block sits in, and a wrong section survives every test.
- Compaction erases evidence. After a context compaction, a check whose output you can no longer see (the summary lists it as unverified, or keeps only the command and its exit code) has not run in this context, and neither have the figures, quotes or identifiers you would copy from it. Re-run it before "verified", "matched" or "checked live" goes into a doc, a commit message or the reply; a spot-check is usually one call. If it cannot be re-run, write it as unverified. A report drafted from memory after a compaction is the same case: before replying, check each count, quoted failure line and account of what a test asserts against its evidence file or the code as it is now. Why: such drafts drift in small, plausible ways (an off-by-one count, a value moved to the wrong list, a fix that can't be traced), and the summary's own figures can be wrong.
- To prove a uv project's tests on a second Python version, run them in a scratch copy (`git archive HEAD | tar -x -C <scratch>/tree`) with the environment pointed at scratch too: `UV_PROJECT_ENVIRONMENT=<scratch>/venv uv run --python <version> --frozen pytest ...`. Why: run in the worktree, a `--python` other than the venv's can make uv re-create the project's own venv for that interpreter, so later plain runs may no longer test the version the project pins; `--frozen` keeps the lock as it is, and the uv cache usually installs offline. Name the interpreter (`python -VV`) and the copy's HEAD at the top of the evidence file, and say which allowed versions aren't installed rather than skipping them silently.

---
name: using-git-worktrees
description: "Use when work needs isolation. Detect, then create worktree."
version: 1.2.1
author: Hermes Agent (adapted from obra/superpowers)
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [git, worktree, isolation, workspace, parallel]
    related_skills: [finishing-a-development-branch, subagent-driven-development, executing-plans, dispatching-parallel-agents]
    upstream: https://github.com/obra/superpowers/tree/main/skills/using-git-worktrees
---

# Using Git Worktrees

## Overview

Ensure work happens in an isolated workspace. Prefer your platform's native worktree tools. Fall back to manual git worktrees only when no native tool is available.

**Core principle:** Detect existing isolation first. Then use native tools. Then fall back to git. Never fight the harness.

**Announce at start:** "I'm using the using-git-worktrees skill to set up an isolated workspace."

## Step 0: Detect Existing Isolation

**Before creating anything, check if you are already in an isolated workspace.**

```bash
GIT_DIR=$(cd "$(git rev-parse --git-dir)" 2>/dev/null && pwd -P)
GIT_COMMON=$(cd "$(git rev-parse --git-common-dir)" 2>/dev/null && pwd -P)
BRANCH=$(git branch --show-current)
```

**Submodule guard:** `GIT_DIR != GIT_COMMON` is also true inside git submodules. Before concluding "already in a worktree," verify you are not in a submodule:

```bash
# If this returns a path, you're in a submodule, not a worktree — treat as normal repo
git rev-parse --show-superproject-working-tree 2>/dev/null
```

**If `GIT_DIR != GIT_COMMON` (and not a submodule):** You are already in a linked worktree. Skip to Step 2 (Project Setup). Do NOT create another worktree.

Report with branch state:
- On a branch: "Already in isolated workspace at `<path>` on branch `<name>`."
- Detached HEAD: "Already in isolated workspace at `<path>` (detached HEAD, externally managed). Branch creation needed at finish time."

**If `GIT_DIR == GIT_COMMON` (or in a submodule):** You are in a normal repo checkout.

Has the user already indicated their worktree preference in your instructions? If not, ask for consent before creating a worktree:

> "Would you like me to set up an isolated worktree? It protects your current branch from changes."

Honor any existing declared preference without asking. This operator's standing rule to decide low-stakes calls yourself counts as consent for a project-local worktree: create it, then report it in one line. If the user declines consent, work in place and skip to Step 2.

## Step 1: Create Isolated Workspace

**You have two mechanisms. Try them in this order.**

### 1a. Native Worktree Tools (preferred)

The user has asked for an isolated workspace (Step 0 consent). Hermes' native mechanism is the session flag: `hermes --worktree` / `hermes -w` starts the whole session inside a Hermes-managed git worktree (Step 0 then detects it). There is no in-session worktree tool, so if the current session was not started with `-w`, either spawn the implementation as a new session (`hermes -w chat -q "..."` or a kanban worker) or proceed to Step 1b.

Native modes handle directory placement, branch creation, and cleanup automatically. Do not `git worktree add` on top of a `-w` session — that creates phantom state the harness can't see or manage.

Only proceed to Step 1b if the session is not already isolated.

### 1b. Git Worktree Fallback

**Only use this if Step 1a does not apply** — the session is not already isolated. Create a worktree manually using git.

#### Directory Selection

Follow this priority order. Explicit user preference always beats observed filesystem state.

1. **Check your instructions for a declared worktree directory preference.** If the user has already specified one, use it without asking.

2. **Check for an existing project-local worktree directory:**
   ```bash
   ls -d .worktrees 2>/dev/null     # Preferred (hidden)
   ls -d worktrees 2>/dev/null      # Alternative
   ```
   If found, use it. If both exist, `.worktrees` wins.

3. **If there is no other guidance available**, default to `.worktrees/` at the project root.

#### Safety Verification (project-local directories only)

**MUST verify directory is ignored before creating worktree:**

```bash
git check-ignore -q .worktrees/x 2>/dev/null || git check-ignore -q worktrees/x 2>/dev/null
```

Check a path inside the directory: a directory-only pattern such as `.worktrees/` does not match the bare name while the directory does not exist yet, so checking `.worktrees` reports it unignored and the line gets added again.

**If NOT ignored:** Add to .gitignore, commit the change, then proceed.

**Why critical:** Prevents accidentally committing worktree contents to repository.

#### Create the Worktree

```bash
# Determine path based on chosen location
path="$LOCATION/$BRANCH_NAME"

git worktree add "$path" -b "$BRANCH_NAME"
cd "$path"
```

**Sandbox fallback:** If `git worktree add` fails with a permission error (sandbox denial), tell the user the sandbox blocked worktree creation and you're working in the current directory instead. Then run setup and baseline tests in place.

## Step 2: Project Setup

Auto-detect and run appropriate setup:

```bash
# Node.js
if [ -f package.json ]; then npm install; fi

# Rust
if [ -f Cargo.toml ]; then cargo build; fi

# Python
if [ -f requirements.txt ]; then pip install -r requirements.txt; fi
if [ -f pyproject.toml ]; then (command -v uv >/dev/null && uv sync) || (command -v poetry >/dev/null && poetry install) || pip install -e .; fi

# Go
if [ -f go.mod ]; then go mod download; fi
```

## Step 3: Verify Clean Baseline

Run tests to ensure workspace starts clean:

```bash
# Use project-appropriate command
npm test / cargo test / pytest / go test ./...
```

**If tests fail:** Report failures, ask whether to proceed or investigate.

**If tests pass:** Report ready.

### Report

```
Worktree ready at <full-path>
Tests passing (<N> tests, 0 failures)
Ready to implement <feature-name>
```

## Sibling Edits in the Same Files

Use when another session (or the user) has uncommitted changes in files your task must also change: `git status` lists modified or untracked paths you never touched, and your slice needs some of them. Editing in place mixes both changes in one file, and a pathspec commit takes whole files, so one owner's commit would carry the other's hunks.

1. **Leave the main checkout alone.** Create a detached worktree at HEAD outside the repo: `git worktree add --detach "$TMPDIR/<repo>-<slice>" HEAD`. Detached leaves no branch to clean up; outside the repo needs no `.gitignore` commit (Step 1b) in a repo whose commits may need someone else's go, and adds nothing to the sibling's `git status`.
2. **Build and test from the worktree root.** Check once which tree runs (Python: `python -c 'import <pkg>; print(<pkg>.__file__)'` from the root): a `PYTHONPATH` entry, an editable install's console script, or a `cd` back into the main checkout silently tests the main checkout's code.
3. **Export and keep the slice.** `git add -A && git diff --cached -M --binary HEAD > <slice>.patch` (`-M` keeps `git mv` renames, `--binary` keeps binary files). Copy the patch to a git-ignored path inside the repo (`git check-ignore -q <path>`): scratch directories get pruned (Hermes prunes `$TMPDIR` entries idle 24 h), and the patch alone rebuilds both trees.
4. **Rehearse the merge before calling the slice done.** Create a second detached worktree at HEAD and, inside it: `git -C <main> diff HEAD --binary > sibling.patch && git apply sibling.patch`; copy the sibling's untracked files (`git -C <main> ls-files --others --exclude-standard`), which `git diff HEAD` omits; `git add -A`; then `git apply --3way <slice>.patch`. Conflict markers read `<<<<<<< ours` (the sibling's tree) and `>>>>>>> theirs` (your patch). Choose one rule per file from its convention and apply it with a small script, so a rebuilt rehearsal resolves identically: imports keep both sides' additions minus the lines your slice deletes; append-only logs keep both entries in time order; newest-first sections keep both, newest first. Run the full suite and linters there, and report both totals: the slice alone (what you commit) and the rehearsal (what the repo holds once both land).
5. **Fingerprint what you rehearsed against.** Save the `sha256sum` of `sibling.patch` and of each copied untracked file beside your patch, with a short landing note (conflict rules, commands). A mismatch at landing means the sibling moved on: rebuild the rehearsal. Never copy rehearsal files over the sibling's live files without a match, or its newer edits are lost. Leave out of the fingerprint any file only your lane edits in the main checkout (your own handoff or pause notes; `git diff HEAD -- <file>` shows only your lines), or every note you write invalidates it; land such a file from the slice tree, keeping any of your notes that still apply.
6. **Carry later changes into both trees.** A review fix or doc edit made in the slice tree goes to the rehearsal with `git -C <slice> diff --binary > fix.patch && git -C <rehearsal> apply --3way fix.patch`: linked worktrees share one object store, so the 3-way merge finds the pre-images even in files the sibling changed. That `git diff` is the fix alone only while the reviewed slice sits staged in the slice tree (stage it before the review goes out, `requesting-code-review`); with the slice unstaged it holds the whole slice, so rebuild the rehearsal from the re-exported patch instead. Apply a multi-file doc edit to both trees from one exact-match edit list that checks every old text occurs exactly once in each tree before writing anything. Rerun both suites, then re-export the slice patch (step 3).
7. **Land only with the commit owner's go, and commit only your hunks.** Sibling already committed: `git apply --3way <slice>.patch` in the main checkout and resolve with the same rules. Sibling still uncommitted and the fingerprint matches: `git apply --cached <slice>.patch` stages your slice alone, and `git write-tree` in the main checkout must print the same hash as `git -C <slice> write-tree` (one object store: equal hashes prove the staged tree is exactly the reviewed one); then bring the working tree to the rehearsed files (renamed-away paths deleted). Script it with a dry run that touches nothing first: the rehearsal's `git diff --name-only <slice-tree>` must list exactly the sibling's paths, and per file the multiset of `+`/`-` lines in `git -C <main> diff -U0 HEAD -- <f>` must equal the one in `git -C <rehearsal> diff -U0 <slice-tree> -- <f>` (the sibling's lines survive the merge unchanged). In the real run, back up every touched file first and restore them plus `git reset -q` on any failed check; afterwards byte-compare every tracked and untracked file with the rehearsal and run the suite in the main checkout before committing (the commit takes the index, so the sibling's working-tree hunks stay out). Either way, before committing, `git diff --cached` must show only your slice and `git diff` only the sibling's. Script these checks with `git -c diff.mnemonicPrefix=false`: a config that sets it writes `c/ w/` headers for the working tree and `c/ i/` for the index, so no export byte-matches its staged twin and a parser keyed on ` b/` breaks; compare exports with the one-letter prefixes stripped, and take the fingerprint with the same config every time. Gate on verdicts (`PASS`, `0` hits), never on counts: the main checkout also holds git-ignored files the trees lack (a lane index a doc linter scans), so an exact file count fails a good landing. Then `git worktree remove` both trees (`--force` for the rehearsal tree; `git worktree prune` when scratch cleanup already deleted one). A slice parked for days: keep dated log entries at the numbers true at their timestamp, add a dated landing entry for what changed since, and give current-state docs the landing numbers.

## Live Checkouts

Sometimes the main checkout is also the live install: a bar plugin, a script or a unit runs straight from it. Then make even a one-line change in a worktree, test it there, and fast-forward main to the tested commit. Otherwise a live caller that fires mid-edit runs half-edited code.

For a long-lived branch, rehearse the merge in a detached scratch worktree (`git worktree add --detach "$TMPDIR/<repo>-int" main`). Merge there and run the full suite. Only when it passes, `git merge --ff-only <rehearsed SHA>` on main, then remove the scratch tree.

## Quick Reference

| Situation | Action |
|-----------|--------|
| Already in linked worktree | Skip creation (Step 0) |
| In a submodule | Treat as normal repo (Step 0 guard) |
| Native worktree tool available | Use it (Step 1a) |
| No native tool | Git worktree fallback (Step 1b) |
| `.worktrees/` exists | Use it (verify ignored) |
| `worktrees/` exists | Use it (verify ignored) |
| Both exist | Use `.worktrees/` |
| Neither exists | Check instruction file, then default `.worktrees/` |
| Directory not ignored | Add to .gitignore + commit |
| Permission error on create | Sandbox fallback, work in place |
| Tests fail during baseline | Report failures + ask |
| No package.json/Cargo.toml | Skip dependency install |
| Another session's uncommitted edits in files you must change | Detached worktree outside the repo, rehearsed merge (Sibling Edits section) |
| Main checkout is the live install | Change in a worktree; ff-merge only after the suite passes (Live Checkouts) |

## Common Rationalizations

| Excuse | Reality |
|--------|---------|
| "I'm obviously not in a worktree — no need to check" | Run Step 0. Harness-created isolation and submodules both fool eyeballing; the detection commands settle it. |
| "`git worktree add` is quicker than checking how the session was started" | A `hermes -w` session already owns placement, branching, and cleanup. Adding a second worktree inside it creates phantom state the harness can't see or manage. |
| "The worktree directory is surely ignored already" | Run `git check-ignore`. An unignored worktree directory commits the whole tree into the repo. |
| "Any directory name works" | Explicit instructions beat an existing project-local directory, which beats the `.worktrees/` default. |
| "The workspace is fresh — baseline tests can wait" | A dirty baseline makes every later failure ambiguous. Run the tests now; proceeding past failures is the user's call. |
| "I'll edit the shared file in place and commit only my paths" | A pathspec commits whole files: your commit carries the sibling's hunks, or its commit carries yours. Build the slice in a detached worktree (Sibling Edits section). |

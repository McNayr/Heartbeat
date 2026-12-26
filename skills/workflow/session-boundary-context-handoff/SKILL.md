---
name: session-boundary-context-handoff
description: Use when a Hermes/Heartbeat session is large, phase-complete, near compaction, or resuming project work; decide when to checkpoint and recommend /new, and retrieve context from source files in the right order.
version: 0.1.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [session-boundary, checkpoint, context-retrieval, handoff, heartbeat, hermes-bag]
    related_skills: [heartbeat, project-docs-reference]
---

# Session Boundary Context Handoff

## Overview

Use this skill to avoid dragging a large Hermes context forward after the useful work is already captured in durable files. The goal is not to preserve every chat turn; the goal is to leave a compact, verifiable handoff and start the next session from source-of-truth files.

This is especially important for Heartbeat and Hermes bag work, where project markdown files are the source of truth and chat compression can be expensive or lossy.

## When To Use

Use this when any of these are true:

- A phase, verification pass, or named slice is complete.
- The next task is different from the current task.
- Tool output or long markdown readbacks have made the conversation large.
- Hermes bag status says `SAFE_HANDOFF`, low/conserve/critical/exhausted usage, or critical logs.
- A compression attempt failed, timed out, or would hide important decisions.
- The user asks to restart, open from a clean session, checkpoint, hand off to phone/Matrix, or avoid compaction.

Do not use it as an excuse to stop before finishing a requested artifact. First finish the smallest safe deliverable, verify it, then checkpoint and recommend `/new` when appropriate.

## Boundary Decision

Prefer a fresh `/new` session over compaction when all are true:

1. The current slice has a durable result: changed files, command outputs, or documented blockers.
2. The next action can be expressed in one concise prompt plus files to open.
3. No active interactive state would be lost, such as a browser login, REPL, running server, or foreground approval flow.
4. The next slice does not need the full chat transcript; it needs source docs and current runtime checks.

Continue in the same session only when one of these is true:

- You are mid-edit or mid-verification and stopping would leave a broken artifact.
- A live process, browser/account session, or approval flow is active and must be completed now.
- The user explicitly says to continue despite the handoff recommendation.

## Checkpoint Contents

A useful checkpoint must include:

- Active task in one line.
- Completed work as concrete bullets.
- Absolute modified file paths.
- Verification commands or readbacks that actually ran.
- Blockers or approval gates, if any.
- Next files to open.
- Exact next step.
- Explicit non-actions when they matter, such as no cron resume, no service mutation, no Matrix smoke, or no default-profile context-engine activation.

For Hermes bag, always pass the lane (the project slug: `hermes-bag`, `heartbeat-console`, `cove`, ...):

```bash
cd $HEARTBEAT_HOME/hermes-bag && python -m hermes_bag.cli checkpoint --lane <lane> --active-task 'Current task' --next-step 'Exact next action'
```

`--lane` writes the full handoff to `$HEARTBEAT_HOME/hermes-bag/checkpoints/<lane>.md` and regenerates `SESSION_CONTEXT_CHECKPOINT.md` as a newest-first lane index, so sessions running side by side in Herdr cannot overwrite each other's handoff. Once any lane file exists, a lane-less `checkpoint` lands in `checkpoints/default.md` instead of replacing the index — an unnamed write is a smell (readers look for the project slug), not a loss. Lane files are git-ignored runtime state, never committed project truth. A project repo used as `--target` needs `checkpoints/` and `SESSION_CONTEXT_CHECKPOINT.md` in its `.gitignore` too. Otherwise they show up as uncommitted work in every `git status` and every commit check.

For rich checkpoints with several modified files or verification lines, write a temporary JSON payload under `$TMPDIR/hermes-verify-*` (the Hermes scratch dir `~/.hermes/cache/scratch`, never `/tmp`), run `python -m hermes_bag.cli checkpoint --json <payload> --lane <lane>`, remove the payload, then read back `checkpoints/<lane>.md` and glance at the index. Payload keys are plural internal names: `active_task`, `next_step`, `completed`, `modified_files`, `verification`, `blockers`, `next_files` (optional `lane`); `checkpoint` does not accept `--format`. One `execute_code` call can do the whole closeout: `json.dump` the payload, run the checkpoint with `terminal()`, count a few strings the payload must have put in `checkpoints/<lane>.md`, and `os.remove` the payload only when the command exited 0 and every count is non-zero. A turn started by a background or delegation result has no `execute_code`; use `write_file` and `terminal` there.

Three more Hermes bag commands keep the handoff generated instead of hand-written:

```bash
python -m hermes_bag.cli handoff --lane <lane> --for new        # paste-ready /new brief: goal, done, files, verified, next step, do-not, recent failures, open TODO, previous session id + session_search anchors
python -m hermes_bag.cli handoff --lane <lane> --for subagent   # same brief plus the report-back contract, for delegate_task context (--for codex: no Hermes lines)
python -m hermes_bag.cli compact-block --lane <lane>           # compaction contract: what any summarizer must preserve; --format focus for a one-paragraph string
python -m hermes_bag.cli checkpoint --lane <lane> --failed "what failed and why"   # docs/FAILURES.md ledger; the focused packet lists the lane's last 5 before its Recite block
```

All of them read only the lane checkpoint, `docs/FAILURES.md`, and the open `## Now` TODO, so they are exactly as fresh as the last `checkpoint` run — write the checkpoint first, then generate. Record a blocked or failed command with `--failed` the moment it happens: the next session reads the ledger before the brief and will not retry it blind.

If verification continues after the first checkpoint write, rewrite a final checkpoint after readbacks and marker scans so the durable handoff does not contain intermediate wording. Scope marker scans to current-turn touched project docs and newly touched skill/reference files; mature support-reference trees may intentionally contain examples like `[truncated]` or `readback pending`. See `references/final-checkpoint-marker-scan-2026-07-13.md` for the exact closeout pattern.

## Resume Prompt Shape

When recommending `/new`, give the user a copyable prompt shaped like:

```text
Open Heartbeat / Hermes bag from a clean session.
Start with the heartbeat skill and use compact startup only:
1. Run: cd $HEARTBEAT_HOME/hermes-bag && python -m hermes_bag.cli status --format markdown
2. Run: cd $HEARTBEAT_HOME/hermes-bag && python -m hermes_bag.cli handoff --lane <lane> --for new   (generated brief; fallback: read checkpoints/<lane>.md — SESSION_CONTEXT_CHECKPOINT.md is only the lane index)
3. Run: cd $HEARTBEAT_HOME/hermes-bag && python -m hermes_bag.cli packet --project '<project>' --format markdown
Do not broad-reread Heartbeat root docs unless compact evidence conflicts.
Current state / next task: only what the generated brief cannot know — decisions made in chat, approvals granted or refused, the operator's current direction
Constraints: <no cron/service/Matrix/context-engine/etc. as applicable>
```

## Autonomous Slice Cadence

When the operator grants continuation and steps away ("go ahead and continue",
AFK, asleep), work in bounded slices and make the lane checkpoint — not the
commit — the durability mechanism:

1. One slice = one named feature or doc pass: tests first (load
   `test-driven-development`), `compileall` + the full suite, then the project
   docs (`CURRENT_STATE`, `CHRONOLOGY`, `SESSION_SAVE` "What Changed", `TODO`,
   the Heartbeat brief) in the same slice, never deferred to "later".
2. End every slice with `checkpoint --json <payload> --lane <lane>` and read the
   lane file back; nothing may depend on the chat surviving compaction.
3. Commit cadence is the operator's call and the standing preference is fewer
   commits: batch slices into one milestone commit, ask for approval once, never
   push. Carry the uncommitted set in the checkpoint's `blockers` (file count,
   `git diff HEAD --stat` tail, proposed commit message) so the next session
   asks for the commit first instead of rediscovering it.
4. The final reply states the uncommitted state plainly; uncommitted work is
   never described as shipped-and-committed.
5. Stop at a slice boundary, not mid-edit, when usage or the hour says so; the
   last act is a checkpoint whose `next_step` names the next slice and its
   first file.

## Priority Save Requests

A message that starts `LUMEN GAME MODE` or `LUMEN SHUTDOWN PREP` is a priority save. Lumen, the Game / Work switch, waits for every agent's ack.

1. Do the `SESSION_SHUTDOWN.md` section the message names:
   - "Pause Save": no commits, and the same session continues later;
   - "Shutdown Save": a closeout with commits of your own paths, and the session ends at the restart.
2. Do it in one `execute_code` call:
   - a read-only re-check of each live fact the save repeats (pitfall 4);
   - an insert-only `SESSION_SAVE.md` section, checked with asserts;
   - the lane checkpoint, read back;
   - the ack command, run only when both writes landed.
3. Stop. Start no new work, even when the chat has a request open.
4. When told to continue, do the save's own next step first, such as reading the switch log the save named.

## Cross-pane save when a provider is rate-limited

Cross-check Herdr's agent list with the user's TTY-bound Hermes processes and their `HC_TERMINAL_ID`: a pane labelled `bash` can still hold a resumed or empty Hermes. Exclude gateways and the requesting pane; distinguish duplicate views of one paused session from distinct projects. Do not discard pending turns or send retries just to get a save.

Compare the latest pane outcome and every linked Git worktree with the lane checkpoint. A failed worker can leave a commit, ignored evidence, or untracked files. On stale lanes, privately save prior checkpoint text, named branch refs, and the specific uncommitted work/evidence outside the repositories; don't sweep credentials or account state. Restore Git bundles in temporary mirrors and check exact tips, verify archived files against source hashes, then refresh only stale canonical checkpoints. Record the resume path, pending verification, snapshot scope and local-only limitation separately from whether the task itself passed. Leave live processes, working trees and pending approvals untouched.

## Handing A Lane To Herdr

Two different programs answer to "Herdr" on this machine. The operator looks
at **herdr-app** (spaces > tabs > terminals; `herdr-app ls`, `herdr-app do
space.new '{"name":"<slug>","folder":"<project home>","tab":"<task>"}'`;
load the `herdr-app` skill). The `herdr` CLI (`herdr workspace create`,
`w1:p1` ids) talks to the legacy TUI server, which may also be running: a
workspace created there is invisible in herdr-app. Check `herdr-app ls`
first and never guess from a doc that says `herdr workspace create`.

When the operator moves a lane into Herdr: finish the slice, commit only with
approval, refresh the project's Heartbeat brief `## Current Summary`, and put
the copyable resume prompt plus the space/tab/terminal (e.g. `hermes-bag /
improvement-plan / t4`) in the project's own `docs/SESSION_SAVE.md`.
Checkpoint with `--lane <lane>` (see above) so the handoff survives the other
lanes; keep the copyable resume prompt in the project's `docs/SESSION_SAVE.md`
as well, because the operator reads that pane, not the index. Creating a space
is fine when the operator asked for it; never drive the operator's own shell
(`hc send`) without asking.

## Working Beside Live Lanes

Several Hermes sessions run at once in Herdr, one per lane. Before taking a lane:

1. Find out who is live, read-only: `sqlite3 -readonly ~/.hermes/state.db "select substr(id,1,24) id, title, source, datetime(started_at,'unixepoch','localtime') started from sessions where ended_at is null order by started_at desc limit 12"`. `Open heartbeat #N` rows are lanes; `subagent` rows show what a lane is doing right now. A commit or diff that appears between two of your own calls means another session is writing to that repo — re-read before editing; your first `git status` is already stale.
2. Stay inside the lane's own repo. Anything another live lane owns (its repo, its working tree, a skill it is syncing) gets a handoff line in that project's `TODO.md` and Heartbeat brief instead of an edit from you — concurrent edits to one working tree get swept into the other lane's commits or conflict with them.
3. Never patch a synced artifact in place. The installed `heartbeat` skill is generated from the Heartbeat repo's `integrations/hermes/skills/heartbeat/` by `install_heartbeat_skill.sh`: editing only `~/.hermes/skills/workflow/heartbeat` is reverted on the next install and trips the self-test sync check. Edit the repo source (or hand it to the lane that owns the repo) and reinstall.
4. A project's brief `projects/<project>.md` lives in the Heartbeat repo but belongs to the project's lane: refresh its `## Current Summary` (older briefs: `## Current State`) as an uncommitted edit, keep the headings the packet parses, and say the Heartbeat lane commits it. Put the newest state in the section's first bullet and bump `Last Heartbeat Review`: the focused packet's `State:` line shows only the start of that section, so a brief that opens with its creation date resumes as if the project were new.
5. Keep old command names working while another lane's docs still cite them (a hidden redirect that prints a notice, a thin shim at the old path) and record the removal as a follow-up — a renamed CLI that breaks a skill you cannot edit is a regression for the operator, not hygiene.

## Context Retrieval Order

When resuming, pull context in this order and stop as soon as the next action is grounded:

1. `status`: current usage/log policy and fan-out constraints.
2. `SESSION_CONTEXT_CHECKPOINT.md` is the lane index; open only `checkpoints/<lane>.md` for the lane being resumed. If the index shows another lane as newest, that is not your handoff — do not follow it.
3. Focused `packet --project <p>`: workspace/project context from Hermes bag. It ends with the lane's `## Recent failures` and `## Recite` blocks; a `STALE:` line names a file changed after the checkpoint — open that first — and nothing under Recent failures is retried blind.
4. Heartbeat project brief: `$HEARTBEAT_HOME/projects/<project>.md`.
5. Selected project docs: `README`, `CURRENT_STATE`, `SESSION_SAVE`, `TODO`, `CHRONOLOGY`, then the active plan/runbook named by those docs.
6. Heartbeat root docs only when compact evidence conflicts, the user asks for portfolio/root state, or a root policy is the source of truth.
7. `session_search` only for prior chat history, not as primary project truth when source files exist.

If the source order conflicts, prefer the newest project `CURRENT_STATE`/`SESSION_SAVE` or the most specific runbook over older board ordering. Say which files conflict.

For Heartbeat startup/context optimization work, use the compact optimization pattern in `references/heartbeat-startup-optimization-phases-2-6-2026-07-14.md`: align root policy docs around `status -> checkpoint -> packet -> selected docs`, prefer `## Current Summary` blocks in long briefs, add no-mutation audit helpers, and verify packet/audit/query behavior before checkpointing.

## Recovering A Lost Or Crashed Prior Session

When a prior session's work was never written to project docs (it crashed or was compacted away), recover it from chat history with `session_search` — but use the right method or you will wrongly conclude the history is gone:

1. Browse first with no query (just a `limit`): it lists recent sessions with titles/previews, and `message_count: 0` rows are sessions that died before saving anything.
2. Then search a SINGLE plain term (a hostname, a tool name). A multi-keyword query can return `sessions_searched: 0` on an FTS match-miss even when matching sessions exist — a zero result is not proof there is no history.
3. Open a match and scroll: `session_search(session_id=…, around_message_id=…)`, re-calling with the window's last id to go forward or its first id to go back. Tool-call arguments and outputs are preserved, so you recover the exact script/command/IP a lost session used, not just its prose.

Durable artifacts (SSH keys, provisioned files, a running container's config) survive a crash on disk even when the chat does not. Recover the procedure from history, then re-verify those artifacts against the live system before trusting them — a recalled IP or key may already be stale.

## Common Pitfalls

1. Compacting after a phase is already complete instead of writing a checkpoint and recommending `/new`.
2. Treating `session_search` as source truth for project state when local docs are available.
3. Broad-rereading root Heartbeat docs before status/checkpoint/packet/project brief.
4. Leaving a checkpoint or save with `None`, stale blockers, or readback still pending after doing meaningful work. Before writing one, re-check each live fact it carries forward (a mount, a unit, an operator step still pending) with one read-only command: a block copied from the previous save can report a blocker that cleared while the lane sat idle, and the next session acts on it.
5. Recommending `/new` while a required verification or cleanup step is still unfinished.
6. Omitting non-actions that matter for safety, such as no cron resume or no default-profile context-engine activation.
7. Writing a lane-less checkpoint from a multi-lane session: it lands in `default` and the next session looking for the project slug will not find it.
8. Anchoring a doc patch on a `Last updated:` line together with the heading below it: fuzzy matching can merge the two lines into one. Move the stamp with an exact-line substitution across every doc that carries it — `sed -i 's/^Last updated: <old>$/Last updated: <new>/' docs/CURRENT_STATE.md docs/TODO.md docs/SESSION_SAVE.md` — then read the header back. A later `patch` warning that the file "changed on disk" is the expected echo of that `sed`, not a conflict.
9. Ending the checkpoint closeout with `grep -c None checkpoints/<lane>.md && rm <payload>`: grep exits 1 when the count is 0 (the good outcome), so the chain stops and the payload stays behind. Write `grep -c … || true`, or run the `rm` as its own step.
10. Pausing with delegated children still running (the operator packs up the laptop). Steer each live child to write its output file within 2–3 tool calls, marking gaps `[TODO: not yet verified]`. Put the output paths and live transcript paths in the checkpoint, then end the turn. On resume, `delegate_task list` may show nothing live, and no completion message may have arrived in the chat. Don't wait for one: read the output files and the transcript tails (each child's `final` line lists its own gaps), then verify the files yourself before publishing them. If the children have only just started, finishing early yields near-empty drafts: ask them instead to write a skeleton file now, rewrite it after each finding, and finish (file saved) if the network drops.
11. Replacing a `SESSION_SAVE.md` section from code, when a missing end marker falls back to the end of the file: the edit deletes every later section. Require both markers, or insert a new section before the first `## ` heading. Before writing, compare the section count and the file size against the original.
12. Leaving every save to closeout in one long turn (a new repo, or two requests in one message). The per-turn tool-iteration cap can end the turn mid-build: the forced final reply then lists work that is unrecorded and uncommitted, and the next session inherits only a compaction summary. At each verified milestone (tests green, end-to-end green, a job scheduled), write the lane checkpoint and a `CHRONOLOGY.md` line, as Autonomous Slice Cadence does for AFK work.
13. Holding for an exhausted usage reading without dating the week. Hold as the operator's rule says and write the checkpoint, but put the reading and its reset time in the hold line (`hermes usage --provider <p>` prints the next reset; the week began 7 days earlier). When the week began only hours ago, say the reading looks stale, so he can lift the hold in one word. His explicit word that the meter is wrong lifts the hold; a limit error from the provider brings it back.

## Verification Checklist

- [ ] Current status or policy checked when usage/log risk matters.
- [ ] Durable checkpoint written or refreshed after meaningful work.
- [ ] Checkpoint read back from disk.
- [ ] Touched project docs read back in the edited window.
- [ ] Next prompt or next step is specific enough for a clean session.
- [ ] Source files, not chat memory, are named as the resume authority.

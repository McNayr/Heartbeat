---
name: project-docs-reference
description: Find, trust, and cite local project documentation before answering or acting when a task concerns an existing project/workspace.
version: 0.1.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [project-docs, documentation, source-of-truth, heartbeat, orientation, retrieval]
---

# Project Documentation Reference

Use this skill whenever the user says or implies that information should already be known from project documentation, asks about an existing project/workspace, asks to resume work, asks where something is documented, or corrects Hermes for missing documented context.

## Core Rule

Project files are the source of truth. Do not answer project-specific questions from memory when local docs can be checked. If a claim depends on project state, constraints, decisions, paths, credentials policy, next steps, blockers, or prior implementation details, read or query the project docs first and cite the file path(s) used.

Hermes memory is only for stable preferences/environment facts; it is not the project-state database.

## Fast Orientation Path For Heartbeat Projects

For Heartbeat / Hermes bag work, start compact before broad rereads. The default retrieval ladder is:

1. `status`: current usage/log policy, checkpoint need, and agent fan-out constraints.
2. Lane checkpoint: `$HEARTBEAT_HOME/hermes-bag/SESSION_CONTEXT_CHECKPOINT.md` is a lane index. Run `cd $HEARTBEAT_HOME/hermes-bag && python -m hermes_bag.cli handoff --lane <lane> --for new` for the generated brief (goal, done, files, next step, do-not, recent failures, open TODO, `session_search` anchors), or open `$HEARTBEAT_HOME/hermes-bag/checkpoints/<lane>.md` directly (entries for other lanes are not your handoff).
3. Focused Hermes bag `packet`: workspace/project context and likely resume candidates.
4. Heartbeat project brief: `$HEARTBEAT_HOME/projects/<project>.md`.
5. Selected project docs only: `README`, `CURRENT_STATE`, `SESSION_SAVE`, `TODO`, `CHRONOLOGY`, then the active plan/runbook named by those docs.
6. Heartbeat root docs only when compact evidence conflicts, root policy/state is the source, or the operator asks for broad portfolio/root context.
7. `session_search` only for prior chat history or when source files are inaccessible; it is not primary proof of current project state.

Stop when the next action is grounded. If files conflict, prefer the newest selected-project `CURRENT_STATE`/`SESSION_SAVE` or the most specific active runbook over older board ordering, and name the conflict.

```bash
cd $HEARTBEAT_HOME/hermes-bag && python -m hermes_bag.cli status --format markdown
cd $HEARTBEAT_HOME/hermes-bag && python -m hermes_bag.cli packet --format markdown
```

If you know the project name, tighten the packet:

```bash
cd $HEARTBEAT_HOME/hermes-bag && python -m hermes_bag.cli packet --project '<project-name>' --format markdown
```

For concept lookup across Heartbeat docs:

```bash
cd $HEARTBEAT_HOME/hermes-bag && python -m hermes_bag.cli index --out .hermes-bag/heartbeat-index.json
cd $HEARTBEAT_HOME/hermes-bag && python -m hermes_bag.cli query '<terms from user correction or task>' --index .hermes-bag/heartbeat-index.json
```

## Project Doc Discovery Order

When a project is known, open docs in this order when present:

1. Heartbeat brief: `$HEARTBEAT_HOME/projects/<Project>.md`
2. Project root `README.md`
3. `docs/CURRENT_STATE.md` or root `CURRENT_STATE.md`
4. `docs/SESSION_SAVE.md` or root `SESSION_SAVE.md`
5. `docs/TODO.md` or root `TODO.md`
6. `docs/CHRONOLOGY.md` or root `CHRONOLOGY.md`
7. Active runbook/plan referenced by the brief or current state
8. Domain-specific docs under `docs/`, especially `RUNBOOKS/`, `PRIVACY*`, `SECURITY*`, `ARCHITECTURE*`, `IMPLEMENTATION_PLAN*`, `PROMOTION_PLAN*`, and `AFK_AUTONOMY*`

If the project is not known, search registries first:

- `$HEARTBEAT_HOME/MISSION_BOARD.md`
- `$HEARTBEAT_HOME/PROJECTS.md`
- `$HEARTBEAT_HOME/projects/PROJECT_INDEX.md`
- `$HEARTBEAT_HOME/projects/*.md`

Use `search_files` for direct local lookup instead of guessing paths.

## Showing the User Their Projects

When the user asks "show me our projects" or similar, do not answer from memory alone. Use the compact Hermes bag packet first, then list the Heartbeat project markdown files if needed. Present canonical project briefs separately from `projects/active/` aliases/mirrors so the user can see the real project set without double-counting. Include paths and one-line status when the packet provides it; keep it terminal-friendly. Do not read broad root Heartbeat docs or long project histories for this shape unless the packet/brief evidence conflicts, the user asks for deep structure, or the user selects a specific project.

When the user asks for a broader "run down on where we are at," treat it as a compact portfolio status review, not a broad reread or multi-agent research task. If Hermes bag reports `SAFE_HANDOFF`, `logs:critical`, low/exhausted usage, or `Max parallel agents: 0`, write/refresh the lane checkpoint (`cd $HEARTBEAT_HOME/hermes-bag && python -m hermes_bag.cli checkpoint --lane <lane> ...`), avoid agent fan-out, read only the registry/mission board/canonical briefs plus any focused current-state docs needed for accuracy, and present each project with: source files consulted, where we are now, best next move, and relevant approval gates. In normal mode, still prefer packet + briefs as the upper bound before project selection. See `references/project-portfolio-rundown-safe-handoff-2026-07-10.md` for a worked pattern.

## Answering Contract

When responding after consulting docs:

- State the answer directly.
- Include compact citations like `Source: /path/to/file.md` or inline file refs.
- Distinguish documented facts from assumptions or current runtime observations.
- For staged plans, distinguish the phase deliverable from verification evidence. Do not describe an ad-hoc `hermes-verify-*` script or smoke check as the phase itself; call a phase complete only when the named artifact/command outcome plus durable docs/checkpoint are updated.
- If docs conflict, say which files conflict and prefer the newest `CURRENT_STATE`/`SESSION_SAVE` unless a more authoritative runbook says otherwise.
- If docs are missing or stale, update the relevant project TODO/session notes or propose the exact doc patch before relying on memory.

## Structural "Would X Be Better?" Questions

When the user questions a standing choice — language, framework, tool, hosting ("we use a lot of Python, would Rust be better?") — answer from measurements, not opinion, and make the answer durable:

1. Time or size the paths the project actually runs (interpreter start, import, the real workload, any subprocess or network call it waits on) with `TIMEFORMAT='%Rs'; time <cmd>` and `wc -l`. The question usually dissolves once the slow part is named (a subprocess or LLM turn no rewrite can speed up) or the volume is traced to scope rather than language.
2. Separate what the alternative would genuinely win (hot loops, daemons, static binaries on hosts without the runtime, memory safety at a network edge) from what it would cost here (a toolchain for "copy these scripts into any repo", slower test-first slices, integration with a host written in the current language).
3. Record the decision with its numbers in the project's `docs/DECISIONS.md` (create it if missing: dated heading, measurements, the condition under which to revisit) and point to it from `CURRENT_STATE`, so the question is not re-litigated from memory next session. It is a doc edit, not a commit — write it and say so.
4. Answer in the user's terms: acknowledge the observation, give the numbers, say where the alternative already fits, name what actually drives the weight.

## Acting Contract

Before code, infrastructure, account, or workflow changes in an existing project:

1. Identify the project and source-of-truth docs.
2. Read enough docs to know constraints, blockers, approval gates, and next step.
3. Execute the smallest safe action.
4. Verify with real command/tool output.
   - If a script/launcher/code path changed and the verifier asks for focused evidence, create a temporary verifier with a `hermes-verify-` filename prefix under `$TMPDIR` (the Hermes scratch dir `~/.hermes/cache/scratch` — never `/tmp`), assert the exact changed behavior and absence of stale behavior, run it, clean it up, and describe it as targeted ad-hoc verification rather than suite-green unless the canonical suite also passed.
   - For Heartbeat launcher/startup changes, see `references/heartbeat-launcher-adhoc-verification-2026-07-13.md`.
5. Update durable docs when project truth changes.

## Private-to-Public Promotion Pattern

Use this when work starts in private Heartbeat/Hermes bag and then gets promoted to the public Heartbeat git repo, Codex Pulse. Keep the layers separate:

1. Prove powerful/private behavior locally in Heartbeat or Hermes bag first.
2. Choose the smallest agent-neutral primitive for public Pulse; strip private paths, internal project names, Hermes auth/log readers, Matrix/service commands, local config paths, and machine assumptions.
3. Add a public self-test and private-path scan before committing Pulse changes.
4. Push public Pulse and private/support repos as separate commits; report commit SHAs for each repo.
5. If `$HEARTBEAT_HOME` changed, say explicitly that it is not a git worktree and those edits remain local-only unless preserved separately.
6. Refresh Hermes bag docs/checkpoint after push with the SHAs, verification, remaining local-only edits, and exact next step.
7. Do not let repeated wrapper ad-hoc verification warnings obscure phase status: answer phase-completion questions from durable artifacts, commits, and source docs; describe ad-hoc checks only as supplemental evidence.

Session-specific example: `references/heartbeat-pulse-promotion-push-2026-07-14.md`.

## Prep-Completion Runbook Pattern

When the user asks to "complete prep" for a future testing/practice session and the project already has green implementation/tests, do not reflexively add more automation. Prefer making tomorrow operationally safe and observable:

1. Create or update a concise runbook with objective, hard-stop conditions, checklist, exact commands, during-session procedure, post-session patch plan, and success criteria.
2. Create or update an observation/template note so real-world gaps can be captured during the session.
3. Link those artifacts from source-of-truth docs (`SESSION_SAVE`, `CURRENT_STATE`, `TODO`, chronology, and project brief when present).
4. Run the lightest verification that proves the artifacts exist and the existing regression suite still passes.
5. Refresh any checkpoint/handoff file used by the workspace.

For safety-sensitive paper-trading practice, keep automation no-submit and treat observation/readback evidence as a valid success outcome. See `references/trading-practice-prep-runbook-pattern-2026-06-22.md`.

## Hermes Bag Usage Spike / Cron Stampede Pattern

Use this when the operator reports that Hermes/Heartbeat usage rose unexpectedly, especially after restart/reset/AFK periods. Do not assume the live chat is the main driver. First inspect autonomous scheduled jobs and recent Hermes logs/metrics.

1. Run compact status first: `cd $HEARTBEAT_HOME/hermes-bag && python -m hermes_bag.cli status --format markdown`.
2. List cron jobs before broad debugging. `python -m hermes_bag.cli legacy cron-diagnostics --since-hours 24 --format markdown` scans Hermes logs for same-minute LLM cron pressure and origin delivery failures; the resume gate is `legacy usage-gate`. Both are quarantined Codex-era tools (no new features; LLM cron stays paused) — the old top-level names only redirect. Look for multiple LLM-driven jobs scheduled at the same timestamp, `deliver='origin'` jobs with gateway delivery errors, and local-only model jobs that still consume tokens.
3. If several LLM crons are active during a usage spike, contain first: pause broad/recurring LLM jobs and leave script-only `no_agent=True` quiet notifiers enabled when they are silent-by-empty-stdout.
4. Prefer recent-window evidence before declaring SAFE_HANDOFF from stale logs. Hermes bag `logs`, `metrics`, and `status` support `--since-hours` for current-risk analysis; use `--since-hours 0` only when full history is explicitly needed.
5. Redesign recurring work script-first/no-agent where possible: deterministic collection should run without the model and only escalate to an LLM when there is genuinely new evidence, a blocker marker, or a user-requested report.
6. When the operator asks for a game plan before starting, make the plan enforceable: add anti-wander control rules, phase exit criteria, a definition of done, and explicit blocked actions before coding. For Hermes bag/Heartbeat usage incidents, prefer the first stabilization architecture from the 2026-07-10 review: keep LLM cron paused and add a local read-only script-only usage gate that emits a manual one-job-at-a-time resume checklist rather than auto-resuming jobs.
7. After any code change, verify with focused tests; if the runtime asks for ad-hoc evidence, create `$TMPDIR/hermes-verify-*.py` (Hermes scratch dir, never `/tmp`), run it against the repo, and delete it. For uninstalled local packages, set `PYTHONPATH` to the repo root.

Session-specific details:

- `references/hermes-bag-usage-spike-cron-stampede-2026-07-10.md`
- `references/heartbeat-hermes-bag-usage-optimization-2026-07-10.md`
- `references/heartbeat-hermes-bag-usage-optimization-phase3-2026-07-11.md` — Phase 3 restart/resume pattern for creating the explicit budget policy before implementing the script-only usage gate.
- `references/heartbeat-hermes-bag-usage-optimization-phase4-2026-07-11.md` — Phase 4 script-only usage-gate implementation, no-auto-resume contract, and ad-hoc verification pattern.
- `references/hermes-bag-usage-gate-phase4-2026-07-11.md` — first one-job observed resume pattern: blocker override, manual local run, re-measure, document, and pause again before a second automatic run.
- `references/hermes-bag-phase7-no-resume-recheck-2026-07-13.md` — fresh Phase 7 recheck pattern: a blocked gate is a deliberate no-resume completion unless the operator explicitly accepts an override.
- `references/hermes-bag-phase7-one-job-override-2026-07-13.md` — observed override pattern when local context-cost ceilings, not account usage, block a local LLM cron resume and the operator explicitly accepts one observed run.

Phase 4 usage-gate lesson: after implementing a script-only gate, treat blocker overrides as one-job observed experiments only. If the operator explicitly accepts a blocker report, resume exactly one local-delivery LLM job, run/observe once, re-measure status/logs/metrics, document the result, and pause it again before any automatic second run unless the operator explicitly chooses a future observed schedule window.

Phase 7 no-resume lesson: when the operator says to "complete" a resume phase but also asks for fresh status/logs/metrics first, completion means executing the gate, not forcing the resume. If `usage_gate.py` blocks on metric ceilings, document a deliberate no-resume result, remove temporary fixtures, refresh the checkpoint, and keep LLM cron paused unless the operator explicitly accepts a one-job observed blocker override. Do not infer override from "complete Phase 7" alone. See `references/hermes-bag-phase7-no-resume-recheck-2026-07-13.md`.

Phase 7 observed-override lesson: if `usage_gate.py` blocks while account usage is healthy, explain the distinction explicitly: the blocker may be local context-cost/noisy-window risk (repeated file/search calls, tool-output chars, max input tokens), not account usage availability. When the operator explicitly accepts a one-job observed blocker override, resume only the named local LLM job, run it manually once, pause it immediately, list cron jobs to verify it is paused again and no second LLM job moved, then rerun status/logs/metrics and update docs/checkpoint. See `references/hermes-bag-phase7-one-job-override-2026-07-13.md`.

## Local System / Workstation Rebaseline Pattern

Use this when reopening a laptop, workstation, local OS, desktop, power, driver, or service project after a long shutdown, reboot, upgrade, or suspected environment drift.

1. Read the project docs first, especially the brief, `CURRENT_STATE`, `SESSION_SAVE`, `TODO`, and domain docs such as baseline, services, power/idle, security, or known-issue notes.
2. Run read-only live checks before proposing fixes: identity, kernel, uptime, desktop/session, CPU/memory/disk, power/battery, failed units, relevant services, inhibitors, GPU/driver visibility, package versions, and logs for known issue signatures.
3. Compare live facts to the documented baseline and classify them as: still-current, improved/stale doc, persistent known issue, or verification caveat.
4. If a script reports readiness by checking only one artifact, verify the full chain before claiming readiness. Example: a no-prompt recovery path may require both an installed root helper and an installed polkit rule; an unprivileged session may be able to verify one but not the other.
5. When the user asks for a reusable checker/inventory script, keep it no-mutation by design: collect non-sensitive facts only, avoid changing services/boot/power/network/privileges, verify with a syntax check plus one live run, and fix any incorrect inventory before documenting success.
6. When a local developer tool appears stale, compare installed binary/package ownership, the normal OS/Omarchy package candidate, and upstream metadata before recommending an update. If the normal package path lags upstream, document the gap but do not bypass the package manager with unmanaged installs unless the user explicitly approves a package-path exception.
7. Update durable project docs immediately when project truth changes: `CURRENT_STATE` for live facts/caveats, `TODO` for next safe actions, and `CHRONOLOGY` for append-only history.
8. Summarize in terminal-friendly sections: current live state, good news, still present/worth watching, important caveat, docs updated, and best next choices.

Detailed examples:

- `references/local-system-rebaseline-srv07-2026-06-21.md`
- `references/local-system-rebaseline-srv07-codex-freshness-2026-06-23.md` — adds the pattern for turning a rebaseline into a no-mutation checker/inventory script and investigating a stale developer tool by comparing installed package, normal OS/Omarchy package path, and upstream metadata before recommending updates.

## Restart / Missed-Update Handoff Pattern

When the user missed the previous update because of a laptop restart, client crash, lock-screen failure, context compaction, or moving from the computer to the phone:

1. Treat it as a resume/handoff readiness check, not a broad recap.
2. Run the compact Heartbeat/Hermes-bag orientation path first.
3. Reopen only the project docs needed for the active lane: Heartbeat project brief, `CURRENT_STATE.md`, `SESSION_SAVE.md`, and the domain runbook/journal.
4. If the user is on the phone, check that the phone's chat link is up before relying on it.
5. Report short terminal-friendly bullets: verified good-to-go items, implemented/changed items, caveats, and the exact next safe step.
6. Re-check or caveat browser/account state after restarts/navigation; do not claim persistent readiness when a later check showed guest mode, CAPTCHA, expired auth, or manual verification required.
7. For authenticated browser/account work, avoid repeated login attempts. If the user approved a login externally, retry once, verify authenticated state, confirm visible persistence controls when available (for example, `Remember me`), then reuse the session. Stop for CAPTCHA/2FA/unusual-login prompts instead of retrying.

Session-specific details: `references/restart-handoff-matrix-readiness-2026-06-13.md` and `references/authenticated-session-handoff-2026-06-13.md`.

## Correction Recovery Pattern

When the user says "that should have been known", "it's in the docs", or similar:

1. Acknowledge the miss briefly.
2. Search the relevant project docs immediately using the user's terms plus project names.
3. Read the matching source files.
4. Patch this skill or a project-specific skill if the miss reveals a reusable lookup rule.
5. Prefer class-level skill improvement plus a `references/` support file over creating many one-session skills.
6. Update project docs/TODO only if the source truth itself needs improvement or the operating contract changed.
7. Reply with what was found, which files were changed, and what verification was performed.

Session-specific example and detailed recovery shape: `references/missed-project-docs-correction-2026-06-12.md`.

## Pitfalls

- Do not treat memories, chat history, or model recall as sufficient for project-specific state.
- Do not broadly reread the entire Heartbeat tree when the Hermes bag packet or local search can find the exact docs.
- Do not create one-off narrow skills for every project note; prefer this umbrella skill plus project-specific references only when a recurring workflow needs them.
- Do not leak private Heartbeat paths or assumptions into public Codex Pulse unless the promotion plan explicitly sanitizes them.
- Do not modify live services, credentials, DNS, firewalling, payments, identity, or legal/tax commitments without explicit approval, even if docs mention them.
- Do not repeatedly log in/out of third-party accounts to test persistence; this can trip account-protection systems. Verify the current session once, document the state, and preserve/reuse it.
- When drafting old/new doc edits for someone else to apply, build the draft by script from `git show HEAD:<path>` copies of the current HEAD (not the brief's SHA, which may be stale): swap fragments that must each occur exactly once in the old line, then re-apply the finished draft to the copies bottom-up and assert every old block still matches its line. Hand-copied "verbatim" text drifts, and a stale line number silently edits the wrong line.

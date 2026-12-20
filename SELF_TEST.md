# Self Test

Last updated: 2026-11-02

Automated structural checks for Heartbeat. Run before relying on Heartbeat,
after editing it, and as part of preflight. Behavioral checks that need a real
session are in [HEARTBEAT_EVAL_PACK.md](./HEARTBEAT_EVAL_PACK.md).

```bash
"$HEARTBEAT_HOME/scripts/self_test.sh"
```

The test is **data-driven**: it derives expectations from `PROJECTS.md`,
`projects/`, and the disk at run time, so it does not need editing when docs
move. Failures exit non-zero; warnings are printed but do not fail.

## What It Checks

| Area | Fails when |
| --- | --- |
| Canonical files | a file that external tools or the startup ladder depend on is missing |
| Size budgets | root docs exceed the budget (35), or `AGENTS.md`, `GEMINI.md`, `CLAUDE.md`, or either Heartbeat skill outgrows its byte budget |
| Runtime entry files | `AGENTS.md` doesn't route to `START_HERE.md`; `CLAUDE.md` doesn't import `AGENTS.md`; `GEMINI.md` doesn't point to it |
| Registry | a brief in `projects/` is missing from `PROJECTS.md` or `MISSION_BOARD.md`, or `PROJECTS.md` links a missing brief |
| Handoff packs | a registered project home lacks README, current state, save/resume, TODO, or chronology |
| Links | any local markdown link in root docs, briefs, templates, or integrations fails to resolve |
| Retired docs | a doc or script still names a file retired in the 2026-11-01 consolidation |
| Hard-coded counts | prose states a number of active/registered projects |
| Scripts | a shell or Python script fails to parse; the launcher fails or omits a brief |
| Runtime detection | any runtime (Claude Code, Codex, Antigravity, Gemini, Hermes, generic) is not detected via override, environment, or ancestry |
| Runtime links | the universal skill is not linked into a runtime, the legacy `heartbeat-os` skill reappears, or the Hermes skill copy drifts |
| Side effects | the test or `preflight.sh --check-only` modifies `SESSION_USAGE_STATUS.md` |

Warnings: canonical docs not updated in 120+ days, briefs without a Current
State heading.

## If It Fails

Fix the reported item first. Do not treat Heartbeat as ready while the test is
red. When renaming a canonical file, update its consumers (the skills,
cron prompts) in the same change.

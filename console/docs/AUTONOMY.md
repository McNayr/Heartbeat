# Autonomy Profile

## Scope

- Project: Heartbeat Console
- System or environment: laptop `Beacon` (SRV07), local only
- Owner: operator

## Current Certification

- Certified level: 1 (Guided Executor) — Heartbeat default for new projects
- Candidate level: 2
- Away-mode approved: bounded (operator granted broad local autonomy for the 2026-11-06 build)
- Last reviewed: 2026-11-06

## Allowed Unattended Work

- code/doc changes in this repo; tests; local servers on 127.0.0.1
- Herdr install/integrations (user-level), Hermes skill installs, new local Hermes profiles without messaging platforms
- kanban boards/cards and local worker dispatch

## Not Allowed Unattended

- LAN/Tailscale/Pangolin exposure; systemd units; pacman
- changes to the default Hermes profile's gateway/Matrix config or `.env`
- deleting files (archive instead); any remote, production, identity, or money action

## Required Preconditions

- Heartbeat preflight green; hermes-bag status not SAFE_HANDOFF

## Stop Conditions

- repeated 429/overload or compression failures; self-test regressions; any write to `~/.hermes` outside the documented plugin/profile paths

## Rollback Path

- `git revert` in this repo; `herdr integration uninstall <agent>`; restore `~/.hermes/config.yaml` from the dated backup; `hermes profile delete orchestrator` (operator-run)

## Verification Path

- `uv run pytest -q`; `npm test -- --run`; browser screenshots of each view; Heartbeat self-test

## Evidence For Current Level

- none yet (project created 2026-11-06)

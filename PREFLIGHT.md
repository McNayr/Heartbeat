# Preflight

Last updated: 2026-11-01

A short gate before project work — on any runtime. Preflight is not project
work.

## Rule

Before non-trivial project work, either run preflight or explicitly ask whether
to run it. Do not silently skip it before important work.

```bash
"$HEARTBEAT_HOME/scripts/preflight.sh"
```

`--check-only` runs the checks without touching the session usage tracker.

## What It Does

1. Runs the Heartbeat self-test ([SELF_TEST.md](./SELF_TEST.md)).
2. Prints the agent-maintenance summary (stale compatibility rows, upstream
   check reminder).
3. Starts the 5-hour usage tracker in `SESSION_USAGE_STATUS.md`.

Then the session decides:

- the budget mode (`tight`, `normal`, `investment`) —
  [USAGE_AND_LIMITS.md](./USAGE_AND_LIMITS.md)
- whether the user's request implies unattended work — if so, check
  [AUTONOMY.md](./AUTONOMY.md)

If a check fails, fix it or explicitly accept the risk before continuing.

## Usage Tracker

`SESSION_USAGE_STATUS.md` is session-specific, machine-local, and not committed
to git. Each session refreshes it through preflight rather than trusting an
older file.

## When To Skip

Only when the task is trivial and local, preflight already ran this session, or
the user explicitly chooses to continue without it.

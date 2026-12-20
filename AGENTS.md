# Heartbeat — Agent Entry Point

Setting this kit up on a new machine? Follow [SETUP.md](./SETUP.md) first.

This folder is the workflow operating system for all project work under
`~`. These instructions apply to every agent runtime (Claude Code,
Codex, Antigravity, Gemini CLI, Hermes). Runtime-specific details:
[RUNTIMES.md](./RUNTIMES.md).

## When The User Says "Open Heartbeat"

(or "Open Heartbeat", "where are we", "what's next", "resume <project>")

Run the startup in one batch, then reply (the Heartbeat skill has the reply
shape): `cd "$HEARTBEAT_HOME/hermes-bag" && python3 -m hermes_bag.cli prime`
and `"$HEARTBEAT_HOME/scripts/preflight.sh"`, whose Step 0 brings the
Heartbeat Console up at http://127.0.0.1:8787. List the projects as numbered
candidates with their next move, recommend one, and wait for the pick (unless
a project was named). Then open that project's brief in `projects/` and its own
state files. Do the orientation immediately — don't just acknowledge the
request. Full ladder: [START_HERE.md](./START_HERE.md).

## Non-Negotiables

- **Files are memory; chat is not.** Resume from project docs, never recollection.
- **Heartbeat owns process; project folders own project truth.** Link, don't copy.
- **Load little.** Read the one selected brief and project state, not the whole
  Heartbeat manual ([ACTIVE_CONTEXT_POLICY.md](./ACTIVE_CONTEXT_POLICY.md)).
- **Report only what you verified.** Unverified claims are labeled unverified.
- **Respect autonomy and risk gates** ([AUTONOMY.md](./AUTONOMY.md)); ask before
  destructive, remote, identity, or financial actions.
- **Close out every meaningful session** per
  [SESSION_SHUTDOWN.md](./SESSION_SHUTDOWN.md), including a Heartbeat git commit.

## Where Things Live

| Need | File |
| --- | --- |
| Startup ladder | [START_HERE.md](./START_HERE.md) |
| Project registry / priority | [PROJECTS.md](./PROJECTS.md), briefs in `projects/` |
| Session rules | [WORKFLOW_RULES.md](./WORKFLOW_RULES.md) |
| Agents and delegation | [AGENT_STRATEGY.md](./AGENT_STRATEGY.md) |
| Usage limits | [USAGE_AND_LIMITS.md](./USAGE_AND_LIMITS.md) |
| Tools | [README.md#tools](./README.md#tools) |
| Everything else | the map in [README.md](./README.md) |

When editing Heartbeat itself, run `scripts/self_test.sh` before finishing.

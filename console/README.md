# Heartbeat Console

A local web app for Heartbeat: a map of your projects with a context drawer, a
live panel of the agent sessions on this machine (Herdr panes, Hermes, Claude
Code, Codex, Antigravity), your Hermes kanban board, usage gauges, and a chat
with the orchestrator, a Hermes profile that plans work and hands it to worker
agents. It listens on 127.0.0.1 only and never writes to `~/.hermes`,
`~/.claude` or `~/.codex`; it only reads them. Anything that changes state
goes through the orchestrator or Herdr.

## Run It

It needs `uv` (https://docs.astral.sh/uv/, which fetches Python 3.14 by
itself) and Node.js with npm.

```bash
cd "$HEARTBEAT_HOME/console"
(cd frontend && npm ci && npm run build)   # once, and after each update
scripts/dev.sh                             # then open http://127.0.0.1:8787
```

Or let Heartbeat keep it running in the background:
`"$HEARTBEAT_HOME/scripts/console_up.sh"` (a systemd user service where there
is one; `--restart` and `--stop` manage it).

The Console reads Heartbeat from the folder above this one; set
`HEARTBEAT_WORKSPACE` to use another (every setting: docs/BACKEND.md).

## The Orchestrator

The chat panel talks to a Hermes profile named `orchestrator` through Hermes'
API server on 127.0.0.1:8643, and worker profiles take the tasks it hands
out. Without it, the chat is unavailable and the rest of the Console still
works. Setup: [docs/ORCHESTRATOR.md](docs/ORCHESTRATOR.md), with the profile
templates in [docs/reference/profiles/](docs/reference/profiles/).

## Tests

- Backend: `uv run --project backend pytest -q backend/tests`
- Frontend: `cd frontend && npx vitest --run`, `npm run typecheck`, `npm run lint`

The sample data that the fuller test suite and the fixture mode
(`npm run dev:fixtures`) used was recorded from a real portfolio, so it stays
private. The tests built on it are not in this kit, and fixture mode shows
empty views.

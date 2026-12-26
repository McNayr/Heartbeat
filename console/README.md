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

## The Office

Your agents can work as a company: named staff in an org chart, with you as
the CEO and the orchestrator as your Chief of Staff. To start one, ask the
orchestrator, or run `python3 scripts/company.py init --name "Your Company"`
here. It copies the example company (30 named staff, no projects yet) into
`company/` in your Heartbeat folder.

The Office page (key 9) shows every room and desk: who is working, who is
waiting for you, who has finished and who is stuck. Click a person to see
their job, their screen and their record, and to pause, resume or let them
go. Letting someone go never deletes anything, so you can hire them back.
Staff take jobs through `scripts/dispatch.py start claude --as <name> ...`.
Details: [docs/API_CONTRACT.md](docs/API_CONTRACT.md) (`/api/office`).

## Tests

- Backend: `uv run --project backend pytest -q backend/tests`
- Frontend: `cd frontend && npx vitest --run`, `npm run typecheck`, `npm run lint`

The sample data that the fuller test suite and the fixture mode
(`npm run dev:fixtures`) used was recorded from a real portfolio, so it stays
private. The tests built on it are not in this kit, and fixture mode shows
empty views.

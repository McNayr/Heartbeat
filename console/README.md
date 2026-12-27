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
the CEO and the orchestrator as your Chief of Staff. The first time you set
up, your agent asks what your business is called and opens your Office under
that name, with 30 named staff and no projects yet. Not ready to name it? Say
"not now": the startup stops asking, and the Office page shows a "Start my
company" box whenever you're ready. (By hand: `python3 scripts/company.py
init --name "Your Business"` here.) To change the name later, press Rename
next to it at the top of the Office page. Updates never change your company.

The Office page (key 9) shows every room and desk: who is working, who is
waiting for you, who has finished and who is stuck. Click a person to see
their job, their screen and their record, and to pause, resume or let them
go. Letting someone go never deletes anything, so you can hire them back.
Staff take jobs through `scripts/dispatch.py start claude --as <name> ...`.

It doesn't matter where you work. A Hermes you talk to in Herdr counts as
your Chief of Staff: her card lists each of those conversations, with a
"Show in Herdr" button. An agent you open yourself sits in its project's
room, marked "Started by you". Staff jobs open as tabs in their project's
Herdr space, so you can watch them work. The Console never moves you there
unless you press Show in Herdr.
Details: [docs/API_CONTRACT.md](docs/API_CONTRACT.md) (`/api/office`).

## Talk with your Chief of Staff

You can talk with your Chief of Staff instead of typing. Open Chat and click
the microphone button next to the message box. Your browser asks once whether
the Console may use your microphone; choose Allow. Then just talk. When you
pause, your words appear as your message. She answers on screen and out loud,
then listens again. To stop her talking, start talking or click anywhere on
the page. Typing works at any time and also stops her. Click the microphone
button again to end the conversation and turn the microphone off. Approvals
always stay buttons on screen: she tells you when she needs your OK, and
nothing is ever approved by voice.

Privacy: what you say stays on your computer. A free program (Whisper) turns
your speech into text right here, and the recording is never sent anywhere.
To speak her replies, the Console sends the reply text (not your voice) to
Microsoft's free online voice service, which sends back the sound.

What it needs: nothing to buy, and no account or key. Speaking needs an
internet connection. The first time you use voice, the Console downloads the
listening model once (about 145 MB). The voice parts install by themselves
the next time the Console starts. Talking works on Windows, on Linux, and on
Macs with Apple Silicon running macOS 14 or newer; on other computers you can
still type.
Details: [docs/API_CONTRACT.md](docs/API_CONTRACT.md) (`/api/voice`).

## Tests

- Backend: `uv run --project backend pytest -q backend/tests`
- Frontend: `cd frontend && npx vitest --run`, `npm run typecheck`, `npm run lint`

The sample data that the fuller test suite and the fixture mode
(`npm run dev:fixtures`) used was recorded from a real portfolio, so it stays
private. The tests built on it are not in this kit, and fixture mode shows
empty views.

# Heartbeat Console

A local web app for Heartbeat. Its home page is **Today**: what needs you,
who is working, what got done, what is next, and a box to say something. Around
it: a map of your projects, a live panel of the agent sessions on this machine
(Herdr panes, Hermes, Claude Code, Codex, Antigravity), your Hermes kanban
board, usage gauges, and a chat with Master Control, the orchestrator: a Hermes
profile that plans work and hands it to worker agents. It listens on 127.0.0.1 only and never writes to `~/.hermes`,
`~/.claude` or `~/.codex`; it only reads them. Anything that changes state
goes through the orchestrator or Herdr.

## Run It

It needs `uv` (https://docs.astral.sh/uv/, which fetches Python 3.14 by
itself) and Node.js 22.12 or newer, with npm.

Builds and starts it; then open http://127.0.0.1:8787:

```bash
"$HEARTBEAT_HOME/scripts/console_update.sh" --build
```

It takes a few minutes the first time and ends with `The Console is ready.` If
it does not, check your internet connection and run the same command again; it
names the file with the full output. Use this command rather than running
`npm` by hand: it retries when `npm` left a download out without saying so.

The Console then runs in the background (as a systemd user service where there
is one). Later, `"$HEARTBEAT_HOME/scripts/console_up.sh"` starts it;
`--restart` and `--stop` manage it. To run it in a terminal instead, stop it
with `--stop` first, then run `"$HEARTBEAT_HOME/console/scripts/dev.sh"`.

The Console reads Heartbeat from the folder above this one; set
`HEARTBEAT_WORKSPACE` to use another (every setting: docs/BACKEND.md).

After an update that changes the Console, `hb` rebuilds the pages and restarts
it before your agent opens; then reload the page in your browser. `hb update`
does the same right away.

## Pages

The Console opens on Today. If you had it bookmarked, note that the home page
has moved: the address `/` is now Today, and Map is at `/projects?pane=map`
(the old `/map` address still opens it).

The left menu lists these pages, in this order. Press a page's key when you
are not typing to jump to it.

| Page | Address | Key | What it shows |
| --- | --- | --- | --- |
| Today | `/` | 0 | the home page: what needs you, who is working, what got done, what is next |
| Projects | `/projects` | 2 | your projects, in three tabs: List; Map (`/projects?pane=map`, key 1); Lanes (`/projects?pane=lanes`, key 7) |
| Team | `/team` | 3 | who is doing what, in six tabs: Now; Office floor (`/team?pane=office`, key 9); Sessions; Tool calls; History; Alerts |
| Work | `/work` | 4 | what is being built and what got done, in four tabs: Now; Board (`/work?pane=board`); Finished today; Next up |
| Master Control | `/chat` | 5 | chat with the orchestrator, by typing or by voice |
| Usage | `/usage` | 6 | how much of your AI plan's limits you have used |
| Vault | `/vault` | v | read and search your Obsidian notes; editing is off as installed |

Not on the menu:

| Page | Address | Key | What it shows |
| --- | --- | --- | --- |
| Decided without you | `/decisions` | no key | the verdicts and decisions in your company's record that were not yours; opens from the Ctrl+K window (⌘K on a Mac) |
| Activity | `/chat/steps` | 8 | what the orchestrator does in a chat, step by step |
| Help | `/help` | no key | opens from the **Computer help** link at the bottom of Today, or from the Ctrl+K window (⌘K on a Mac) |

Old addresses still open their new pages: `/map`, `/lanes`, `/board`,
`/office`, `/agents` and `/activity`.

In the address bar these come after `/#`, for example `http://127.0.0.1:8787/#/projects`.

In the top bar, **Ask** (key `.`) opens the Ask drawer for Master Control, and
**Send feedback** opens the feedback form. Ctrl+K (⌘K on a Mac) opens a
jump-to window (not the search field in the top bar), which jumps to any
page, project, person, job, card, agent or chat.

To report a problem or suggest a change, press **Send feedback** in the top
bar. On a smaller screen it is only a speech bubble with a +. Point at it to
see its name. It is the easiest way. It opens a short form; **Open on GitHub** sends
your text to GitHub to fill in the form, and it is public once you press the
button there. Read [CONTRIBUTING.md](../CONTRIBUTING.md) first if you want to
know what is public.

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
"not now": the startup stops asking, and the Office floor (on the Team page)
shows a "Start my company" box whenever you're ready. (By hand: `python3
scripts/company.py init --name "Your Business"` here.) To change the name
later, press Rename next to it at the top of the Office floor. Updates never
change your company.

The Office floor (Team page, key 9) shows every room and desk: who is working, who is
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

You can talk with your Chief of Staff instead of typing. Open Master Control
(the chat page) and click the microphone button next to the message box. Your browser asks once whether
the Console may use your microphone; choose Allow. Then just talk. When you
pause, your words appear as your message. She answers on screen and out loud,
then listens again. To stop her talking, start talking or click anywhere on
the page. Typing works at any time and also stops her. Click the microphone
button again to end the conversation and turn the microphone off. Approvals
always stay buttons on screen: she tells you when she needs your OK, and
nothing is ever approved by voice. On a Mac, nobody has run these approval
buttons yet, and there the Console cannot yet tell an agent's click from yours.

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

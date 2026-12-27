# Heartbeat

**Your AI agents, organized.** Heartbeat gives AI agents such as Claude
Code, Codex and Hermes a memory for every project, rules for working safely,
and tools to watch and steer their work. You say what you want in plain
words; the agents build it, and tomorrow they pick up exactly where they
stopped today.

You do not need to know how to code. Most people using Heartbeat so far are
not programmers: they build websites, games, apps and tools by describing
what they want.

It runs on Windows, Mac and Linux.

- [What you can do with it](#what-you-can-do-with-it)
- [How it works](#how-it-works)
- [What's in the box](#whats-in-the-box)
- [Get started](#get-started): Windows, Mac and Linux
- [Your first day](#your-first-day)
- [Everyday commands](#everyday-commands)
- [Updates](#updates)
- [Questions](#questions)
- [Troubleshooting](#troubleshooting)
- For the technically minded: [Setup by hand](#setup-by-hand),
  [Tools](#tools), [Map](#map)

## What you can do with it

If you can describe it, an agent can start on it. Some things to ask for:

| You say | What happens |
| --- | --- |
| "Make a website for my bakery, with the menu and a contact page." | The agent plans it, builds it, shows it to you in your browser, and writes down what is done and what comes next. |
| "Make a simple game my kids can play in the browser." | It works out the rules with you, builds a first version, and improves it each time you play and comment. |
| "I have three projects. Keep them all moving and tell me what's next on each." | Heartbeat keeps a list of your projects with the next step for each, and every session starts from it. |
| "Have one helper build this while another checks it." | The orchestrator splits the job into cards and hands them to worker agents; you watch them in the Console. |
| "Write down what we learned about solar panels in my notes." | With the vault brain, agents save what they find in your Obsidian notes and look it up again later. |
| "Help me find out whether my business idea could work." | Business skills go through the idea, the market and the paperwork, one step at a time. |
| "Check this folder for passwords before I share it." | The opsec skill scans it for secrets and personal details before anything goes public. |
| "Let me talk with my Chief of Staff out loud." | The Console's Chat page has a microphone button: talk, pause, and she answers on screen and out loud. It's free: your voice becomes text on your own computer, and her replies use Microsoft's free online voice. |
| "Run my agents like a company and show me who is doing what." | Your agents become named staff in an org chart, with you as the CEO. The Console's Office page shows who is working, who needs you and who is done, and you can pause anyone or let them go. |

All of it carries over from day to day: close the window tonight, type `hb`
tomorrow, and the agent knows where you left off.

## How it works

```mermaid
flowchart LR
    you(["You"]) -- "say what you want" --> agent["Your AI agent<br/>Claude Code, Codex or Hermes"]
    agent -- "reads and updates" --> files[("Heartbeat files<br/>a notebook for each project")]
    files -- "the next session starts here" --> agent
    you -- "hb console" --> console["Heartbeat Console<br/>in your browser"]
    console -- "chat" --> orch["Orchestrator<br/>a manager agent"]
    orch -- "hands out cards" --> workers["Worker agents"]
    workers -- "report back" --> files
```

1. **A notebook for every project.** Each project keeps its state in plain
   text files: what it is, where it stands, what is next, and a diary of
   what happened. Agents read them when they start and update them when they
   finish. Files are memory; chat is not.
2. **The same start every time.** `hb` (or telling your agent "Open
   Heartbeat") checks for updates, lists your projects with their next step,
   starts the Console, and asks which project to continue.
3. **A clean finish.** Say "close out" and the agent writes down what it did
   and where to pick up, then saves its files.
4. **Safety rules.** Agents ask before anything risky: deleting things,
   installing software, admin rights, spending money, accounts and
   passwords, or putting anything online ([AUTONOMY.md](./AUTONOMY.md)).
5. **Any agent.** Claude Code, Codex, Hermes, Antigravity and Gemini CLI all
   read the same files, so you can switch tools and keep your place.

## What's in the box

The core is always installed. Everything after it is optional: the setup
asks which parts you want.

### The Heartbeat core

The rules agents follow, the start and close-out routines, templates for
every project file, and scripts that check it all. Your projects are listed
in [PROJECTS.md](./PROJECTS.md), and each one gets a short brief in
`projects/`.

### `hb`, the one command

`hb` opens your agent already working in Heartbeat. `hb resume <project>`
goes straight to one project, `hb console` opens the Console, `hb doctor`
checks your setup, and `hb update` gets the latest Heartbeat.

### The Heartbeat Console

A web app that runs on your own computer, at http://127.0.0.1:8787:

- **Map**: your projects; click one to see where it stands.
- **Agents**: every agent session running on your computer, live. For
  agents running in Herdr you can answer their permission questions from
  here.
- **Board**: your kanban board, the cards agents are working on.
- **Usage**: how much of your AI plan's limits you have used.
- **Chat**: talk to the orchestrator.

It answers only on your own computer and only reads your agents' files;
anything that changes something goes through the orchestrator or Herdr
([console/README.md](./console/README.md)).

### The orchestrator: a manager for your agents

The orchestrator is an agent whose job is to manage, not to do the work
itself. Tell it in the Console's chat what you want. It plans the work, puts
it on the board as cards, and hands each card to a worker agent, or to
Claude Code or Codex. It can also list, read, message, start and stop your
agent sessions, and tell you where every project stands.

```mermaid
sequenceDiagram
    participant You
    participant O as Orchestrator
    participant B as Board
    participant W as Worker agents
    You->>O: "Add a booking page to the bakery site, and test it"
    O->>B: Splits it into cards: build, test, review
    B->>W: Each card goes to a worker
    W-->>You: Asks before anything risky
    W->>B: Finishes the card, with notes
    O-->>You: "Done. Here is what changed and what is next."
```

When an agent wants to do something risky, it asks first. You can answer in
its own window, or in the Console: in the chat for the orchestrator's own
steps, and in the Agents view for agents running in Herdr. The first answer
counts. The orchestrator needs Hermes and the Console: [SETUP.md](./SETUP.md)
step 7, and [console/docs/ORCHESTRATOR.md](./console/docs/ORCHESTRATOR.md)
for worker agents.

### Hermes

An open-source AI agent from Nous Research that works with many AI
providers (https://hermes-agent.nousresearch.com). With Heartbeat it gets the
Heartbeat skill, 37 more skills, profiles (the orchestrator is one), and a
kanban board. Optional, but the orchestrator needs it.

### Herdr

A workspace app for agents (https://herdr.dev): one space per project,
several agents side by side, each showing whether it is working or waiting
for you. Heartbeat adds ready-made roles
([HERMES_IN_HERDR.md](./integrations/herdr/HERMES_IN_HERDR.md)).

### Vault brain (Obsidian)

If you keep notes in Obsidian, agents can search them, save what they learn
there, leave you questions and tasks on a Home page, and log their day in
your daily note. An optional sync keeps each project's files in your vault
too ([BRAIN.md](./integrations/obsidian/BRAIN.md)).

### Skills and specialist agents

- 37 Hermes skills, step-by-step know-how for planning, code reviews,
  debugging, games, Android apps, home servers, Obsidian, business ideas and
  more ([skills/](./skills/README.md)).
- 172 Claude Code and 175 Codex specialist agents, such as a code reviewer,
  a debugger, a security auditor, a UI designer and a game developer, from
  VoltAgent's MIT-licensed catalogs ([agents/](./agents/README.md)).

### Smaller tools

- **hermes-bag** ([hermes-bag/](./hermes-bag/README.md)): command-line
  helpers. One compact startup read for every project, restart points that
  survive a crash, and usage checks that slow agents down before a limit.
- **Opsec skill**: scans a folder for passwords, keys, personal details and
  machine paths before you publish it
  ([SKILL.md](./integrations/hermes/skills/opsec/SKILL.md)).
- **Automatic updates**: Heartbeat keeps itself current
  ([Updates](#updates)).

## Get started

### What you need

- A computer with Windows 10 (version 2004 or newer) or Windows 11, macOS 13
  or newer, or Linux (for example Ubuntu 24.04 or newer).
- An account with one AI service:
  - **Claude Code** needs a paid Claude plan (Pro or higher); the free plan
    does not include it.
  - **Codex** works with a ChatGPT plan (Plus or higher).
  - **Hermes** works with the AI provider you choose.
- About half an hour. Heartbeat itself is free (MIT license).

### Step 1: Open a terminal

A terminal is a window where you type commands. On this page, each command
sits in a gray box: copy it (GitHub shows a copy button at the box's right
edge), paste it into the terminal, and press Enter. To paste: right-click
in the Ubuntu window on Windows, `Cmd + V` on a Mac, `Ctrl + Shift + V` on
Linux.

**Windows.** Heartbeat runs inside Ubuntu, a Linux that Windows can install
for you (WSL, the Windows Subsystem for Linux):

1. Right-click the Start button and choose **Terminal (Admin)** (on Windows
   10: **Windows PowerShell (Admin)**).
2. Type this and press Enter, then restart the computer when it asks:

   ```text
   wsl --install
   ```

3. After the restart an **Ubuntu** window opens (if it does not, find
   **Ubuntu** in the Start menu). Choose a username and a password. The
   password stays invisible while you type it: that is normal.
4. Use the Ubuntu window for every step below. Later, open it again from
   the Start menu.

**Mac.** Press `Cmd + Space`, type **Terminal**, and press Enter.

**Linux.** Press `Ctrl + Alt + T`, or open **Terminal** from your apps.

### Step 2: Install an AI agent and sign in

Pick one; you can add others later. Paste its install line, wait until it
finishes, then close the terminal and open a new one, so the new command is
found.

**Claude Code** (https://code.claude.com/docs):

```bash
curl -fsSL https://claude.ai/install.sh | bash
```

Then type `claude` and follow the sign-in steps. (On a Mac with Homebrew,
`brew install --cask claude-code` works too.)

**Codex** (https://github.com/openai/codex):

```bash
curl -fsSL https://chatgpt.com/codex/install.sh | sh
```

Then type `codex` and choose **Sign in with ChatGPT**.

**Hermes** (https://hermes-agent.nousresearch.com):

```bash
curl -fsSL https://hermes-agent.nousresearch.com/install.sh | bash
```

Then type `hermes setup`, pick a model and sign in.

### Step 3: Ask your agent to set up Heartbeat

Start your agent (type `claude`, `codex` or `hermes`) and paste this
sentence into it:

```text
Set up Heartbeat from https://github.com/McNayr/Heartbeat by following its SETUP.md.
```

It explains each step, asks which extras you want, asks before it installs
anything, and leaves passwords and sign-ins to you. Say yes to the steps you
agree with. At the end it tells you what is ready and what is left for you.

### Step 4: Every day after that

Open a terminal and type:

```bash
hb
```

Your agent opens, lists your projects with what is next on each, and asks
which one to continue.

## Your first day

An example of what it looks like:

```text
you:    hb
agent:  Heartbeat is open; preflight passed; Console up at http://127.0.0.1:8787.
        No projects yet. Shall we register your first one?
you:    Yes: a website for my bakery, Sweet Crumb. Menu, opening hours, contact form.
agent:  Registered sweet-crumb. Plan: 1) a page with the menu, 2) opening hours
        and a map, 3) a contact form. Start with 1?
you:    Go ahead.
        (the agent builds the page and opens it in your browser)
you:    Close out.
agent:  Saved. Done: the menu page. Next: opening hours and a map.
```

The next morning:

```text
you:    hb
agent:  Heartbeat is open; preflight passed; Console up at http://127.0.0.1:8787.
        1. sweet-crumb: menu page done; next: opening hours and a map.
        I recommend sweet-crumb.
you:    1
```

## Everyday commands

| Type this | What it does |
| --- | --- |
| `hb` | opens your agent in Heartbeat |
| `hb resume <project>` | goes straight to one project |
| `hb claude`, `hb codex`, `hb hermes` | picks which agent opens |
| `hb console` | opens the Console in your browser |
| `hb doctor` | checks every part of your setup and says what to fix |
| `hb update` | gets the latest Heartbeat now |

Inside the agent, plain words work: "Open Heartbeat", "where are we?",
"what's next?", "close out" (or "save").

## Updates

Heartbeat checks GitHub for a newer version when it starts, at most every
12 hours, and installs it by itself when that is safe:

- Your own work is never overwritten. If an update changes the same lines
  as one of your own changes, nothing is changed and Heartbeat says so. Then
  ask your agent: "merge the Heartbeat update, keeping my project files."
- Unsaved edits that are in an update's way hold it back until your agent
  saves them (close out).
- `hb update` checks right away.
- To only be told about updates, add `export HEARTBEAT_AUTO_UPDATE=check`
  to your shell startup file (`~/.bashrc`, or `~/.zshrc` on a Mac); `off`
  turns the check off. Your agent can do that for you.
- A copy downloaded as a ZIP cannot update itself; a clone can
  ([Setup by hand](#setup-by-hand), step 1).

## Questions

**Do I need to know how to code?** No. You describe what you want, the agent
writes the code and explains what it did, and you decide what happens next.

**What does it cost?** Heartbeat is free. Your AI agent needs its own plan
([What you need](#what-you-need)).

**Is my work private?** Your projects stay on your computer as plain files.
The Console answers only on your own computer (127.0.0.1). What you type to
an agent goes to that agent's AI provider, as in any AI chat.

**Can an agent break something?** It asks before anything risky
([How it works](#how-it-works), point 4). Heartbeat's files are kept in git,
which records every saved change, so a saved change can be undone: ask your
agent.

**Which agent should I choose?** Any of them. If you already pay for Claude,
use Claude Code; if you pay for ChatGPT, use Codex. Hermes works with many
providers, and the orchestrator needs it. You can install more than one;
`hb claude`, `hb codex` or `hb hermes` picks which one opens.

**Does it work on Windows?** Yes, inside WSL ([Step 1](#step-1-open-a-terminal)).
The Console opens in your normal Windows browser. Herdr and the vault brain
are not tested on Windows yet.

**Where are my files?** Heartbeat lives in `~/Projects/Heartbeat`, and your
projects usually sit next to it in `~/Projects` (`~` is your home folder).
On Windows, File Explorer shows them at
`\\wsl.localhost\Ubuntu\home\<your Ubuntu username>\Projects`.

## Troubleshooting

- **`hb: command not found`**: open a new terminal. Still missing? Run
  `~/Projects/Heartbeat/scripts/doctor.sh`, the same check as `hb doctor`,
  and follow its `todo` lines, or ask your agent: "the hb command is
  missing".
- **Something else looks wrong**: `hb doctor` lists every part of the setup
  with what to do next.
- **The Console does not open**: run `hb console`. On Windows, open
  http://127.0.0.1:8787 in Edge or Chrome.
- **Windows: `bad interpreter` or `$'\r': command not found`**: the files
  got Windows line endings, usually because Heartbeat was downloaded on the
  Windows side. Set it up inside the Ubuntu window instead
  ([Step 1](#step-1-open-a-terminal)).
- **An update clashes with your changes**: ask your agent: "merge the
  Heartbeat update, keeping my project files."
- **Python is too old**: `hb doctor` says what to do (Mac: Homebrew's
  Python; Ubuntu: 24.04 or newer).

## Setup by hand

You need macOS, Linux, or Windows with WSL 2 ([Step 1](#step-1-open-a-terminal)),
with `bash`, `git`, `python3` 3.11 or newer, `rg` (ripgrep) and `curl`; on a
Mac, Homebrew's Python. [SETUP.md](./SETUP.md) has each step with its check,
and the install commands for each system.

1. Clone it where you keep projects, and tell your shell where it is
   (`~/.bashrc` on Linux and WSL, `~/.zshrc` on a Mac). Keep it a clone: that
   is how it updates itself.

   ```bash
   git clone https://github.com/McNayr/Heartbeat.git ~/Projects/Heartbeat
   echo 'export HEARTBEAT_HOME="$HOME/Projects/Heartbeat"' >> ~/.bashrc
   ```

   Open a new terminal afterwards so the variable is set.
2. Link the Heartbeat skill into Claude Code, Codex and Antigravity/Gemini
   with `scripts/install_runtime_links.sh` (add `--check` to only report),
   then check with `scripts/self_test.sh`, and link `bin/hb` into
   `~/.local/bin` (`hb` opens Heartbeat). `agents/install_agents.sh` adds the
   specialist agents for Claude Code and Codex. hermes-bag needs no install:
   try `python3 -m hermes_bag.cli prime` from `hermes-bag/`.
3. Hermes (optional): install it with
   `curl -fsSL https://hermes-agent.nousresearch.com/install.sh | bash`,
   pick a model and log in with `hermes setup`, then run
   `integrations/hermes/install_heartbeat_skill.sh`,
   `install_opsec_skill.sh`, `install_program_status_plugin.sh` and
   `skills/install_skills.sh`, and link
   `integrations/hermes/bin/hermes-hb` into `~/.local/bin`: it starts Hermes
   with the Heartbeat skill loaded.
4. Herdr (optional, macOS and Linux): install the app from https://herdr.dev
   (`curl -fsSL https://releases.herdr.dev/app/install.sh | sh`), add the
   Heartbeat roles with `integrations/herdr/install_herdr_templates.sh`, and
   give each project its own Herdr space with Hermes in a pane
   ([HERMES_IN_HERDR.md](./integrations/herdr/HERMES_IN_HERDR.md)).
5. Console (optional, needs `uv` and Node.js 22+): build it once with
   `cd console/frontend && npm ci && npm run build`, then start it with
   `scripts/console_up.sh` and open http://127.0.0.1:8787.
6. Orchestrator (optional): a Hermes profile that plans work and hands it to
   other agents, with its chat in the Console: [SETUP.md](./SETUP.md) step 7.
7. Vault brain (optional): `python3 integrations/obsidian/check_obsidian.py`
   looks for Obsidian, a vault and the plugins, and says what to do next
   ([BRAIN.md](./integrations/obsidian/BRAIN.md)).
8. Register your first project: [PROJECTS.md](./PROJECTS.md) explains how.

Then start your agent and say **"Open Heartbeat"**.

## Tools

| Need | Command | Read |
| --- | --- | --- |
| Open Heartbeat in your agent | `hb` (`hb resume <project>`) | [SETUP.md](./SETUP.md) |
| Check the whole setup | `hb doctor` (`scripts/doctor.sh`) | [SETUP.md](./SETUP.md) |
| Get updates now | `hb update` (`scripts/update_check.sh`; `--check` only reports) | [Updates](#updates) |
| Open the Console | `hb console` | [console/README.md](./console/README.md) |
| Orient | `bin/heartbeat.sh` | [START_HERE.md](./START_HERE.md) |
| Check before project work | `scripts/preflight.sh` | [PREFLIGHT.md](./PREFLIGHT.md) |
| Is Heartbeat itself healthy | `scripts/self_test.sh` | [SELF_TEST.md](./SELF_TEST.md) |
| Drifting in a long session | `scripts/mid_session_check.sh` | [MID_SESSION_CHECK.md](./MID_SESSION_CHECK.md) |
| Usage left this session | `scripts/session_usage_check.sh` | [USAGE_AND_LIMITS.md](./USAGE_AND_LIMITS.md) |
| Codex agent catalog health | `scripts/agent_maintenance_check.sh` | [AGENT_MAINTENANCE.md](./AGENT_MAINTENANCE.md) |
| Monthly review of the system | `scripts/monthly_os_review.sh` | [MONTHLY_OS_REVIEW.md](./MONTHLY_OS_REVIEW.md) |
| Startup read for every project | `python3 -m hermes_bag.cli prime` in `hermes-bag/` | [hermes-bag/README.md](./hermes-bag/README.md) |
| Save a lane's restart point | `python3 -m hermes_bag.cli checkpoint --json <payload> --target . --lane <slug>` | [hermes-bag/README.md](./hermes-bag/README.md) |
| Web console: projects, agents, board, chat | `scripts/console_up.sh` | [console/README.md](./console/README.md) |
| Is Obsidian ready for the vault brain | `python3 integrations/obsidian/check_obsidian.py` | [BRAIN.md](./integrations/obsidian/BRAIN.md) |
| Recall from your Obsidian vault | `python3 scripts/vault_brain.py search '<words>'` | [BRAIN.md](./integrations/obsidian/BRAIN.md) |
| Install the skills or the agents | `skills/install_skills.sh`, `agents/install_agents.sh` | [skills/README.md](./skills/README.md), [agents/README.md](./agents/README.md) |
| Publish without leaking | the opsec skill | [opsec SKILL.md](./integrations/hermes/skills/opsec/SKILL.md) |

## Map

| File | Holds |
| --- | --- |
| [SETUP.md](./SETUP.md) | setup, step by step, written for an agent |
| [AGENTS.md](./AGENTS.md) | the rules every agent loads |
| [skills/](./skills/README.md), [agents/](./agents/README.md) | Hermes skills, and the Claude Code and Codex agent catalogs |
| [START_HERE.md](./START_HERE.md) | the startup ladder |
| [PROJECTS.md](./PROJECTS.md), [MISSION_BOARD.md](./MISSION_BOARD.md) | your projects: priority, state, next move |
| [CURRENT_STATE.md](./CURRENT_STATE.md), [IMPROVEMENTS.md](./IMPROVEMENTS.md), [CHRONOLOGY.md](./CHRONOLOGY.md) | Heartbeat's own state, backlog and history |
| [RUNTIMES.md](./RUNTIMES.md) | how each tool loads Heartbeat |
| [SESSION_STARTUP.md](./SESSION_STARTUP.md), [SESSION_SHUTDOWN.md](./SESSION_SHUTDOWN.md) | how sessions start and end |
| [KNOWLEDGE_SYSTEM.md](./KNOWLEDGE_SYSTEM.md), [SESSION_LEARNINGS.md](./SESSION_LEARNINGS.md), [PATTERN_LIBRARY.md](./PATTERN_LIBRARY.md), [RECURRING_PROBLEMS.md](./RECURRING_PROBLEMS.md) | what is worth keeping, and where |
| [PROJECT_LIFECYCLE.md](./PROJECT_LIFECYCLE.md) | starting, pausing and retiring projects |

The registry, board and logs start blank: fill them with your own projects,
and adjust the rules to fit how you work.

## License

MIT: see [LICENSE](./LICENSE).

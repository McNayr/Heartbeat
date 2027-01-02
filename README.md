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

## Quick start

You need a ChatGPT plan or a paid Claude plan, and about half an hour. In
steps 1 and 2, each gray box is one command: copy it, paste it into the
terminal, and press Enter. To paste: right-click in the Ubuntu window on
Windows, `Cmd + V` on a Mac, `Ctrl + Shift + V` on Linux. The same keys paste
into the agent in step 3.

**1. Open a terminal.**

- **Mac:** press `Cmd + Space`, type **Terminal**, press Enter.
- **Linux:** open **Terminal** from your apps. On Ubuntu or Debian, run this
  once (it asks for your password, and nothing shows as you type it):

  ```bash
  sudo apt update && sudo apt install -y git curl
  ```

- **Windows:** Heartbeat runs inside Ubuntu, a Linux that Windows installs for
  you. If you do not have Ubuntu yet, follow
  [Windows, step by step](#windows-step-by-step) up to the end of step W3, then
  come back here. Open **Ubuntu** from Start, use that window for everything
  below, and run this once (it asks for your Ubuntu password, and nothing shows
  as you type it):

  ```bash
  sudo apt update && sudo apt install -y git curl
  ```

**2. Get an AI agent.** One is enough, and having both is fine.

- **Already have Codex, Claude Code or both in your terminal?** Install nothing.
  Open the one you want to use now by typing `codex` or `claude`, and go to
  step 3. You set Heartbeat up once, and both can use it. If you see
  `command not found`, use the matching install line below, even if you already
  have the app. On Windows, do the same inside Ubuntu if your agent is only on
  the Windows side.
- **Have neither?** Install the one that matches your plan.

With a ChatGPT plan, install Codex:

```bash
curl -fsSL https://chatgpt.com/codex/install.sh | sh
```

With a Claude plan, install Claude Code:

```bash
curl -fsSL https://claude.ai/install.sh | bash
```

Close the terminal and open a new one. Type `codex` or `claude`, press Enter,
and sign in.

**3. Paste this into the agent:**

```text
Set up Heartbeat from https://github.com/McNayr/Heartbeat by following its SETUP.md. Only the Console; skip the other extras for now. Keep any Hermes, Herdr or Obsidian I already have.
```

It explains each step and asks before it installs anything. Say no to anything
it did not explain.

**4. Start.** Open a new terminal and type `hb`. Tell the agent what you want to
make. Say "close out" when you are done, and it remembers where you stopped.
`hb console` opens the Console in your browser.

With both agents installed, `hb` opens Codex. Type `hb claude` for Claude Code,
or [make it your default](#both-agents).

Stuck? The same steps with more help are in [Get started](#get-started), and
fixes are in [Troubleshooting](#troubleshooting). Already have Heartbeat? Type
`hb update`.

## Contents

- [What you can do with it](#what-you-can-do-with-it)
- [How it works](#how-it-works)
- [What's in the box](#whats-in-the-box)
- [Get started](#get-started): Windows, Mac and Linux
- [Windows, step by step](#windows-step-by-step): for a first terminal
- [Your first day](#your-first-day), and the [first hour guide](docs/FIRST_HOUR.md)
- [Everyday commands](#everyday-commands)
- [Updates](#updates)
- [Questions](#questions)
- [Troubleshooting](#troubleshooting)
- [Report a problem or suggest a change](#report-a-problem-or-suggest-a-change)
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
| "Let me talk with my Chief of Staff out loud." | The Console's Master Control page (its chat) has a microphone button: talk, pause, and she answers on screen and out loud. It's free: your voice becomes text on your own computer, and her replies use Microsoft's free online voice. It needs Hermes and the orchestrator (SETUP.md step 7). On a Mac, voice needs Apple Silicon and macOS 14 or newer. |
| "Run my agents like a company and show me who is doing what." | Your agents become named staff in an org chart, with you as the CEO. The Console's Team page, on its Office floor tab, shows who is working, who needs you and who is done. You can pause anyone or let them go. |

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

For your first time, choose only the Console. Tell your agent: "Only the
Console. Skip the rest for now." You can add more later.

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

A web app that runs on your own computer, at http://127.0.0.1:8787 (on
Windows, open that address in Edge or Chrome). It opens on **Today**, the
home page: what needs you, who is working, what got done, and what is next.
**Start a project** on that page helps you describe a new project in plain
words; sending it needs the orchestrator (below).

The menu on the left lists these pages, in this order. Press a page's key
when you are not typing to jump to it:

- **Today** (`/`, key 0): the home page. With an Obsidian vault set up, you can
  read your agents' open questions here and answer them in Obsidian. It also
  lists work that was sent back and then made it.
- **Projects** (`/projects`, key 2): your projects, in three tabs. **List**
  is your project list. **Map** (key 1) shows your projects; click one to see
  where it stands. **Lanes** (key 7) shows your work lanes by project
  priority, with the ones that need you listed first.
- **Team** (`/team`, key 3): who is doing what, in six tabs. It opens on
  **Now**: who needs your OK, who is running, and who has finished. **Office
  floor** (key 9) shows your agents as a company, once you name your company. **Sessions**
  shows every agent session running on your computer, live. For agents
  running in Herdr you can answer their permission questions there. **Tool
  calls** shows each step they take. **History** lets you look back at any
  moment of a day and see who handed work to whom. **Alerts** is a trial: it
  counts what would have been worth an alert, and changes nothing.
- **Work** (`/work`, key 4): what is being built and what got done, in four
  tabs. It opens on **Now**: what is blocked, being built, or waiting to be
  checked. **Board** is your kanban board, the cards agents are working on.
  **Finished today** and **Next up** are the other two tabs.
- **Master Control** (`/chat`, key 5): talk to the orchestrator, by typing or
  by voice.
- **Usage** (`/usage`, key 6): how much of your AI plan's limits you have used.
- **Vault** (`/vault`, key v): read and search your Obsidian notes. As installed
  it changes nothing in them: the page says that editing and new notes are off.

If a page cannot get new data, it says so and keeps showing what it last read;
many pages also give the time of that reading or offer **Try again**. Right
after an update the Console restarts, so a page may say for a moment that the
Console did not answer. Most pages then try again by themselves; if one does
not, press **Try again** or reload the page.

Four more places are not on the menu. **Decided without you** (`/decisions`)
lists what your agents' managers decided on their own; press `Ctrl + K`
(`Cmd + K` on a Mac) and type its name. **Activity** (key 8) shows what the
orchestrator does in a chat, step by step. **Help** (`/help`) opens from the
**Computer help** link at the bottom of Today. The **Ask** button in the top
bar (a speech bubble marked `.`; on a smaller screen the word is hidden), or
the `.` key, opens a drawer where you can ask Master Control about the
page you are on.

Old addresses still open their new pages: `/map`, `/lanes`, `/board`,
`/office`, `/agents` and `/activity`.

In the address bar these come after `/#`, for example `http://127.0.0.1:8787/#/projects`.

All the addresses are in [console/README.md](./console/README.md#pages).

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
steps, and on the Team page's Sessions tab for agents running in Herdr. The first answer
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
  - **Codex** works with a ChatGPT plan.
  - **Hermes** is optional. Skip it for your first time. If a setup question
    asks for a card, a key or a payment, stop and ask the person who gave you
    this.
- About half an hour. Heartbeat itself is free (MIT license).

### Step 1: Open a terminal

A terminal is a window where you type commands. On this page, each command
sits in a gray box: copy it (GitHub shows a copy button at the box's right
edge), paste it into the terminal, and press Enter. To paste: right-click
in the Ubuntu window on Windows, `Cmd + V` on a Mac, `Ctrl + Shift + V` on
Linux.

**Windows.** Heartbeat runs inside Ubuntu, a Linux that Windows installs for
you (WSL, the Windows Subsystem for Linux). The full walk-through, with what
each screen looks like, is in [Windows, step by step](#windows-step-by-step).
Use the Ubuntu window for every step after that.

If Hermes, Herdr or Obsidian is already installed on Windows, keep it. Nothing
needs a second install inside Ubuntu: Heartbeat cannot use those copies yet,
and [SETUP.md](./SETUP.md) step 1, "Programs already on Windows", says what works
today and what waits.

In these instructions, `~` means your Ubuntu home folder, the one you land in
when Ubuntu opens. If `hb` is not found, ask the person who gave you this.

**Mac.** Press `Cmd + Space`, type **Terminal**, and press Enter.

**Linux.** Press `Ctrl + Alt + T`, or open **Terminal** from your apps. On
Ubuntu or Debian, run this once (it asks for your password, and nothing shows
as you type it):

```bash
sudo apt update && sudo apt install -y git curl
```

### Windows, step by step

This is for a first terminal. Do the steps in order, and do not skip the
restart. Windows 10 (version 2004 or newer) or Windows 11 is needed.

**How long:** about 20 to 40 minutes, plus one restart. The Ubuntu download is
the longest part. These are estimates; nobody has timed these steps on
Windows yet.

**What you need:** an administrator account on the computer, and a few minutes
where the computer can stay on.

**Step W1. Open PowerShell as administrator.**

1. Click **Start** (the Windows logo, bottom left) and type `powershell`.
2. Right-click **Windows PowerShell** and choose **Run as administrator**. On
   Windows 11 it may say **Terminal (Admin)** instead.
3. Windows asks "Do you want to allow this app to make changes to your
   device?" Click **Yes**.

You should see a window with a dark or blue background and a line ending in
`>`, such as `PS C:\Users\...>`. That is the PowerShell prompt. Type nothing
else yet.

**Step W2. Install Ubuntu.**

1. Type `wsl --install` and press Enter.
2. You will see text and a percentage as Ubuntu downloads. A pause at one
   percentage for a few minutes is normal. Do not close the window.
3. When it finishes it asks you to restart. Save your open work and restart
   the computer.

**Step W3. Finish Ubuntu.**

1. After the restart, an **Ubuntu** window usually opens by itself and says
   "Installing, this may take a few minutes". If none opens, click Start, type
   `Ubuntu`, and open it.
2. It asks for a **username**. Type a short name in lowercase letters with no
   spaces, and press Enter.
3. It asks for a **password** and then to type it again. Nothing appears while
   you type: no dots, no stars. That is normal. Type it, press Enter, type it
   again, press Enter.
4. Keep this password. Ubuntu asks for it when an install needs
   administrator rights, so write it down somewhere safe.
5. When you see a line ending in `$`, Ubuntu is ready.

**Step W4. Check Ubuntu.** Type this, press Enter:

```text
uname -r
```

You should see a line that includes the word `microsoft`. Now go back to
[Step 2](#step-2-install-an-ai-agent-and-sign-in) and continue in this
window.

**Normal, but it looks wrong:**

| What you see | What it means |
| --- | --- |
| The password does not show while you type | Normal, on purpose. Type it and press Enter. |
| A long pause at one percentage, or a blinking cursor with no text | The download or install is still working. Wait a few minutes. |
| Many lines in yellow or grey that say `warn` or `deprecated` | Warnings, not failures. Keep going. |
| A box asking you to allow a change | Read the box. Click **Yes** only if it appears right after a step this guide told you to run. If it appears at any other time, click **No** and ask your agent. |
| Your browser opens during a sign-in | Sign in there, then go back to the Ubuntu window. |
| The text stops at a question, often ending in `?` or `[Y/n]` | Read the question first. If it is about the install this guide asked for, type `y` and press Enter. If it is about anything else, or you do not understand it, press `n` and Enter, or press `Ctrl + C` to stop, then ask your agent what it means. |
| The Ubuntu window closed in the middle of a step | Open Ubuntu again. For `wsl --install`, you may type it again in the administrator PowerShell window. For any other step, do not run its command again until you have asked your agent what state things are in or, once Heartbeat is set up, typed `hb doctor`. |

**If a step fails:**

1. Do not type random commands to fix it. Stop and read the last few lines.
2. If the message says **virtualization** (for example, error `0x80370102`),
   virtualization is switched off in the computer's settings. Ask whoever set
   up the computer to turn it on. Do not change those settings yourself.
3. For anything else, copy the text: select it with the mouse, then press
   `Ctrl + C` in PowerShell, or `Ctrl + Shift + C` in the Ubuntu window. If the
   keys do not copy, select the text with the mouse and right-click it. In
   Ubuntu, plain `Ctrl + C` stops whatever is running.
   Before you paste it anywhere, first delete your name, your computer's
   name, and any sign-in link or code. Then ask the person who gave you this,
   and paste it there.
   Or report it: see
   [Report a problem or suggest a change](#report-a-problem-or-suggest-a-change).

### Step 2: Install an AI agent and sign in

**Windows only:** first, in the Ubuntu window, type this and press Enter:

```bash
sudo apt update && sudo apt install -y git curl
```

It asks for the password you made in step W3. Type it (nothing shows), press
Enter, and wait for the `$` line to come back.

If Codex or Claude Code already runs in this terminal (on Windows, inside
Ubuntu), install nothing and go to step 3.

Pick one; you can add others later. If you pay for ChatGPT and not Claude, pick Codex and skip the Claude Code block. Paste its install line, wait until it
finishes, then close the terminal and open a new one, so the new command is
found. On Windows, to open Ubuntu again: close the black window with the X,
click Start, type `Ubuntu`, and press Enter. If anything on this screen is
unclear, stop and ask the person who gave you this. Stopping here is fine;
nothing is broken.

**Claude Code** (https://code.claude.com/docs):

```bash
curl -fsSL https://claude.ai/install.sh | bash
```

Then type `claude` and press Enter. You should see a welcome message and a
question about signing in. Answer only the sign-in questions; if you are
unsure what one means, stop and ask the person who gave you this first. (On a
Mac with Homebrew, `brew install --cask claude-code` works too.)

If a link or code appears instead of a browser, select the link, press
`Ctrl + Shift + C` in the Ubuntu window, then paste it into Edge with `Ctrl + V`
and sign in there. If the keys do not copy, select the link and right-click it.
Your web password goes into that page, never into the Ubuntu window. Then
return to Ubuntu.

**Codex** (https://github.com/openai/codex):

```bash
curl -fsSL https://chatgpt.com/codex/install.sh | sh
```

Then type `codex` and choose **Sign in with ChatGPT**. If a link or code
appears instead of a browser, follow the same steps as for Claude Code above.

**Only ChatGPT, no Claude?** Hermes can chat through ChatGPT: in
`hermes setup` or `hermes model`, choose **OpenAI Codex** and sign in with
ChatGPT (its own sign-in). If it offers to import the Codex CLI login, answer
No and sign in separately. Then tell Master Control once: "I have no Claude.
Use Codex for every job, and never switch a card to an Anthropic model." That
has not been tested yet. Without Claude Code installed, Codex jobs run at
most 2 at once (`codex_only_cap` in `console/config/runtimes.json` can lower it). Staff jobs also need Herdr. On Usage, "Anthropic: n/a"
is expected, and staff cards may still show Claude model names. For now, finished work is not
passed to a reviewer automatically without Claude. The same notes are in
[SETUP.md](./SETUP.md), step 7.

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
anything, and leaves passwords and sign-ins to you. Say yes only to steps you
understand. If you do not understand one, ask what it does first. At the end
it tells you what is ready and what is left for you.

Your agent may stop and ask a question with numbered choices. Codex may show
its own Yes or No box, and may offer "don't ask again". During setup, never
pick "don't ask again" or "always allow". This is your agent asking, not
Windows. Choose Yes for a setup step it has just explained.
Choose No when it did not explain the step, or when it is about deleting files,
spending money, passwords, accounts, or putting things online, and ask what it
means. Unsure? Choose No, then ask your agent what it means. It can ask again.
A box from Windows itself follows the table above, not this rule.

### Step 4: Every day after that

Open a terminal (on Windows, the Ubuntu window: click Start, type Ubuntu, and open it) and type:

```bash
hb
```

Your agent opens, lists your projects with what is next on each, and asks
which one to continue.

## Your first day

The [first hour guide](docs/FIRST_HOUR.md) walks through one small project,
from `hb` to Today to closing out, with a checklist. An example of what it
looks like:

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
- If an update changed the Console, `hb` rebuilds and restarts it for you
  before your agent opens. It can take a few minutes; then reload the page in
  your browser. If it fails, the old pages stay and `hb` tries again next time.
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
an agent goes to that agent's AI provider, as in any AI chat. If you use the
Console's voice, the reply text (not your voice) goes to Microsoft's free
online voice service, which needs the internet.

**Can an agent break something?** It asks before anything risky
([How it works](#how-it-works), point 4). Heartbeat's files are kept in git,
which records every saved change, so a saved change can be undone: ask your
agent.

**Which agent should I choose?** Any of them. If you already pay for Claude,
use Claude Code; if you pay for ChatGPT, use Codex. Hermes works with many
providers, and the orchestrator needs it. You can install more than one;
`hb claude`, `hb codex` or `hb hermes` picks which one opens.

<a id="both-agents"></a>
**I have both Codex and Claude Code. What happens?** They share the same
Heartbeat files, so you can stop in one and go on in the other: say "close out"
first, then open the other. Use one at a time on the same project.

- **You:** `hb` opens Codex when both are installed. To make it Claude Code, run
  this once, then open a new terminal:

  ```bash
  echo 'export HEARTBEAT_AGENT=claude' >> ~/.bashrc
  ```

  On a Mac, write `~/.zshrc` instead of `~/.bashrc`.
- **Staff jobs in the Console** are the other way round: they use Claude Code
  when both are installed. To make them use Codex, tell your agent: "Set
  staff_runtime to codex in console/config/runtimes.json."

**Does it work on Windows?** It is designed to, inside WSL (Ubuntu), with the
steps in [Windows, step by step](#windows-step-by-step). The Console opens in
your normal Windows browser. Be aware that Windows has not been tested end to
end yet: if a step fails for you, that is exactly the report we want
([Report a problem](#report-a-problem-or-suggest-a-change)). Herdr and the
vault brain are not tested on Windows yet. Hermes, Herdr and Obsidian already
on Windows are kept, not installed again; `hb doctor` names each one it finds.

**Where are my files?** Heartbeat lives in `~/Projects/Heartbeat`, and your
projects usually sit next to it in `~/Projects` (`~` is your home folder).
On Windows, File Explorer shows them at
`\\wsl.localhost\Ubuntu\home\<your Ubuntu username>\Projects`.

## Troubleshooting

- **`hb: command not found`**: open a new terminal. Still missing? Run
  `~/Projects/Heartbeat/scripts/doctor.sh`, the same check as `hb doctor`,
  and follow the steps it lists, or ask your agent: "the hb command is
  missing".
- **Something else looks wrong**: `hb doctor` lists every part of the setup
  with what to do next.
- **The Console does not open**: run `hb console`. On Windows, open
  http://127.0.0.1:8787 in Edge or Chrome.
- **Windows: the Ubuntu window will not open after the restart**: click Start,
  type `Ubuntu`, and open it. If it is not in the list, run `wsl --install`
  again from an administrator PowerShell window.
- **Windows: `wsl --install` mentions virtualization**: it is switched off in
  the computer's settings. Ask whoever set up the computer; do not change it
  yourself.
- **Any step failed and the message makes no sense**: copy the last lines.
  Before you paste them anywhere, delete your name, your computer's name, and
  any sign-in link or code. Then [report it](#report-a-problem-or-suggest-a-change).
  Do not run the install lines again to see what happens: ask your agent what
  state things are in or, once Heartbeat is set up, type `hb doctor`.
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
   `install_opsec_skill.sh`, `install_thinking_skills.sh` (run it with `bash`), `install_program_status_plugin.sh` and
   `skills/install_skills.sh`, and link
   `integrations/hermes/bin/hermes-hb` into `~/.local/bin`: it starts Hermes
   with the Heartbeat skill loaded.
4. Herdr (optional, macOS and Linux): install the app from https://herdr.dev
   (`curl -fsSL https://releases.herdr.dev/app/install.sh | sh`), add the
   Heartbeat roles with `integrations/herdr/install_herdr_templates.sh`, and
   give each project its own Herdr space with Hermes in a pane
   ([HERMES_IN_HERDR.md](./integrations/herdr/HERMES_IN_HERDR.md)).
5. Console (optional, needs `uv` and Node.js 22.12 or newer): build and start it with
   `scripts/console_update.sh --build` (a few minutes the first time), then
   open http://127.0.0.1:8787. Later, `scripts/console_up.sh` starts it.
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

## Report a problem or suggest a change

Heartbeat is public on GitHub, and so are the reports. Anyone can read what
you post, including your GitHub username. Never paste a password, a key, a
sign-in code or a private file. Before you paste any error text, delete your
name, your computer's name, and any sign-in link or code. Describe it instead.

- **The easiest way, from the Console:** press **Send feedback** in its top
  bar. On a smaller screen it is only a speech bubble with a +. Point at it to
  see its name. It opens a short form. **Open on GitHub** sends your text to GitHub to
  fill in the form, and it is public once you press the button there.
- **Something did not work:** [report a problem](https://github.com/McNayr/Heartbeat/issues/new?template=problem.yml).
- **Something you wish it did:** [suggest an idea](https://github.com/McNayr/Heartbeat/issues/new?template=idea.yml).
- **You changed something yourself:** open a pull request. Read
  [CONTRIBUTING.md](./CONTRIBUTING.md) first.
- **No GitHub account:** it is free to make one at https://github.com/signup.
  Or tell the person who showed you Heartbeat, and they can post it for you.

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

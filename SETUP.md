# Setup, step by step

Written for an AI agent that sets Heartbeat up for someone; a person can
follow it too. Tell your agent (Claude Code, Codex, Hermes or any agent with
a terminal): "Set up Heartbeat from https://github.com/McNayr/Heartbeat by
following its SETUP.md."

It works on macOS, Linux and Windows. On Windows it runs inside WSL
(Windows Subsystem for Linux), the Linux that comes with Windows: step 1 sets
that up first.

## Rules while you set up

- Ask the user before you install software, run anything with `sudo`, add a
  service that starts at login, or edit their shell startup file. Show the
  exact command and wait for a yes; no answer means no. If an install needs
  the administrator password, stop and show the user the exact line to paste
  into the Ubuntu window. They type the password there, never into the chat.
- Logins are theirs. Start the login command and let them finish it. Never
  type a password, API key or one-time code for them, and never print a key.
- Each step starts with a check. When the check passes, move on.
- If a step fails twice, stop and tell the user, with the command and its
  output.
- Commands run from the kit folder, `$HEARTBEAT_HOME`, unless a step says
  otherwise.
- Explain each step in plain words before you run it: many people who use
  Heartbeat have never used a terminal.
- Windows: everything below runs inside WSL's Ubuntu, never in PowerShell or
  CMD (step 1).
- Codex: your sandbox keeps you off the network and inside the folder you
  started in. Cloning, downloads, installs, and writes to `~/.codex`,
  `~/.hermes`, `~/.local/bin` or `~/.zshrc` need the user's approval each
  time. Ask for it; never work around it.

## 0. Ask what they want

Heartbeat itself is always set up. Ask once which of the rest they want, and
skip the others.

| Part | What it gives them | Needs |
| --- | --- | --- |
| Hermes | one agent for every project, with skills, profiles and a kanban board | the Hermes install and a model login |
| Skills | 37 Hermes skills: planning, reviews, debugging, Obsidian, Herdr, Android, Godot, self-hosted services | Hermes |
| Agent catalogs | 172 Claude Code and 175 Codex specialist agents (reviewer, debugger, security auditor and more) | Claude Code or Codex |
| Herdr | a workspace per project, agents side by side with their live status | the Herdr install |
| Console | a local web app: project map, live agents, kanban board, usage, orchestrator chat | `uv`, Node.js 22.12 or newer |
| Orchestrator | a Hermes profile that plans work and hands it to other agents; chat with it in the Console | Hermes and the Console |
| Vault brain | agents search their Obsidian vault, file tasks and questions there, and log their day | Obsidian |

On Windows, Herdr and the vault brain are untested: offer them as
experiments, or skip them.

For a first time, choose only the Console. If the user is new to this, say:
"Only the Console. Skip the rest for now." They can add the others later.

Ask one more thing, once, in this first conversation:
"What's your business called? It goes on your Office." The Office shows their
agents as a company, on the Office floor tab of the Console's Team page. Step 6
sets it up under that name. Keep the answer. If they would rather not say yet, that is fine:
Heartbeat asks again later, and they can rename it any time.

## 1. Your system and its tools

Find the system first: `uname -s` prints `Darwin` on a Mac and `Linux` on
Linux and in WSL. Inside WSL, `uname -r` contains `microsoft`. On native
Windows `uname` is missing (PowerShell, CMD) or prints `MINGW`, `MSYS` or
`CYGWIN` (Git Bash).

### Windows: WSL first

When you run natively on Windows, the setup continues inside WSL, with an
agent installed there:

1. Check, in PowerShell: `wsl --list --verbose`. An Ubuntu with `VERSION 2`
   means WSL is ready: go to 4.
2. Ask, then have the user open an administrator terminal (right-click
   Start, then "Terminal (Admin)" or "Windows PowerShell (Admin)") and run
   `wsl --install`. It needs Windows 10 version 2004 (build 19041) or newer,
   or Windows 11, and a restart.
3. After the restart Ubuntu opens and asks for a new Linux username and
   password. Both are theirs; the password stays invisible while they type.
4. In Ubuntu they install an agent (README, "Get started", step 2), log in,
   and paste the setup prompt again there.

You cannot carry the setup across that restart: give the user these steps in
plain words, then stop.

Before they start, tell them what to expect. Many Windows users have never
used a terminal, and they close a window that looks wrong:

- About 20 to 40 minutes plus one restart. The Ubuntu download is the longest
  part. (An estimate: Windows has not been timed yet.)
- The Ubuntu password does not show while they type. That is normal.
- A pause at one percentage, or a blinking cursor with no text, is the
  download still working. Yellow or grey lines with `warn` or `deprecated`
  are warnings, not failures.
- After the restart the Ubuntu window may not open by itself: Start menu, then
  "Ubuntu".
- Right-click pastes into the Ubuntu window when nothing is selected. Copy an
  error by selecting it with the mouse and pressing `Ctrl + C` in PowerShell,
  or `Ctrl + Shift + C` in Ubuntu. If the keys do not copy, select the text and
  right-click it.
- If a step fails, they should not guess at fixes. Ask them for the last few
  lines of output. A `wsl --install` error that mentions virtualization means
  the setting is off in the computer's firmware: the person who set up the
  computer has to turn it on.

A person who cannot get past a step should report it: the problem form is at
https://github.com/McNayr/Heartbeat/issues/new?template=problem.yml.

Inside WSL, check before you go on:

- `uname -r` contains `microsoft-standard` (WSL 2). WSL 1 is too limited: in
  PowerShell, `wsl --set-version Ubuntu 2`.
- Keep Heartbeat and projects in the Linux home (`~/Projects/...`), not on
  the Windows drive under `/mnt/c`: that is much slower, and file permissions
  break there.
- Optional, for background services: `ps -p 1 -o comm=` prints `systemd` on
  current Ubuntu. If it does not and they want it, ask, then add
  `[boot]` and `systemd=true` on two lines to `/etc/wsl.conf` (with `sudo`),
  run `wsl --shutdown` in PowerShell and reopen Ubuntu. Heartbeat works
  without it.

### Programs already on Windows

Hermes, Herdr or Obsidian may already be installed on the Windows side. Heartbeat
runs inside WSL, so it cannot use those copies yet, but nothing needs a second
install: keep what the user has, and do not install Hermes, Herdr or Obsidian
inside Ubuntu today. The doctor (step 10) names each Windows copy it finds.

To look, only check whether a file exists under `/mnt/c`, which is WSL's view of
the Windows C: drive. Never run a Windows program to find out, and never read
inside the user's Windows folders. (Once step 8 points the vault brain at a
Windows vault, the vault brain itself would read that vault's notes.)

What works today, and what waits:

- **Hermes on Windows:** it works there on its own. The Heartbeat parts of
  Hermes (its skills, the orchestrator, `hermes-hb`) need the Ubuntu copy, so
  step 4 waits, and the Console's chat stays off.
- **Herdr on Windows:** keep it. The Heartbeat roles for Herdr (step 5) wait
  until they are tested on Windows.
- **Obsidian on Windows:** it works there on its own. The vault brain (step 8)
  can be pointed at a vault under `/mnt/c/Users/<name>/...`; then the vault
  brain itself would read that vault's notes. This setup cannot see that
  vault's plugins, so those are checked in Obsidian on Windows.
- **Codex:** always install it inside Ubuntu. `command -v codex` must print a
  path that does not start with `/mnt/` (`/usr/local/bin` is fine too). A
  Windows copy, or its sign-in, does not carry over.

### Tools

Check: `bash --version`, `git --version`, `python3 --version` (3.11 or
newer), `rg --version`, `curl --version`. For the Console also
`uv --version` and `node --version` (22.12 or newer).

Missing ones, by system (ask first):

- macOS: Homebrew from https://brew.sh, then
  `brew install git python ripgrep uv node`. Open a new terminal afterwards:
  `python3 --version` must show Homebrew's Python, not the 3.9 that comes
  with macOS.
- Arch: `sudo pacman -S --needed git python ripgrep curl uv nodejs npm`
- Debian, Ubuntu, and Ubuntu in WSL:
  `sudo apt update && sudo apt install -y git python3 ripgrep curl`.
  Ubuntu 22.04 has Python 3.10, too old: use 24.04 or newer.
- Fedora: `sudo dnf install -y git python3 ripgrep curl`
- uv, on Debian, Ubuntu, WSL and Fedora:
  `curl -LsSf https://astral.sh/uv/install.sh | sh` (https://docs.astral.sh/uv/)
- Node.js 22.12 or newer, on the same systems (their own Node.js is often
  older): nvm from https://github.com/nvm-sh/nvm, then in a new terminal
  `nvm install 22 && nvm alias default 22`

## 2. The kit

Check: `test -f "$HEARTBEAT_HOME/AGENTS.md" && echo ok`

```bash
git clone https://github.com/McNayr/Heartbeat.git ~/Projects/Heartbeat
export HEARTBEAT_HOME="$HOME/Projects/Heartbeat"
cd "$HEARTBEAT_HOME"
```

Ask, then add that `export` line to their shell startup file so new
terminals have it: `~/.zshrc` on a Mac, `~/.bashrc` on Linux and in WSL.

Keep it a git clone: that is how Heartbeat updates itself (step 10).

## 3. Heartbeat for every agent

Run these two commands, in this order:

- `scripts/install_runtime_links.sh` adds the Heartbeat skill for each agent you have.
- `scripts/self_test.sh` checks it. It ends with "PASSED".

```bash
scripts/install_runtime_links.sh
scripts/self_test.sh
```

The first command links the skill for Claude Code, Codex and Antigravity/Gemini,
and makes an agent's skills folder if that agent is installed and has none.
`SKIP` means it found neither the folder nor the agent's command: ignore it for
an agent they do not use. For one they do use, create the folder the `SKIP` line
names, for example `mkdir -p ~/.claude/skills`, and run the command again. The
two Hermes `SKIP` lines are normal here: step 4 adds Hermes.

Then the `hb` command, so Heartbeat opens from any terminal:

Run these two commands, in this order:

- `mkdir -p ~/.local/bin && ln -sf "$HEARTBEAT_HOME/bin/hb" ~/.local/bin/hb` links the `hb` command into `~/.local/bin`.
- `command -v hb` checks it. It prints nothing while `~/.local/bin` is not on PATH.

```bash
mkdir -p ~/.local/bin && ln -sf "$HEARTBEAT_HOME/bin/hb" ~/.local/bin/hb
command -v hb
```

If `command -v hb` prints nothing, ask, then add
`export PATH="$HOME/.local/bin:$PATH"` to `~/.zshrc` (macOS) or `~/.bashrc`.

If they want the agent catalogs: `agents/install_agents.sh` (check:
`agents/install_agents.sh --check`). It never overwrites an agent file they
changed unless they agree to `--force`, which backs theirs up first.

## 4. Hermes

Check: `command -v hermes hermes.exe hermes.cmd`. The last two are the Windows
names, which WSL finds only under those names. If any path it prints does not
start with `/mnt/` (for example, it is in your own home folder), Hermes is
already here: run `hermes --version`, keep it, skip step 1, and do not install
it again. If every path starts with `/mnt/`, that is Hermes on Windows: do not run
it from Ubuntu, skip this step today, and do not install a second one (see
"Programs already on Windows" in step 1). If nothing prints, install it in step 1.
Keep the user's existing setup and profiles as they are (see step 7 for the
orchestrator profile).

1. Install (ask first):
   `curl -fsSL https://hermes-agent.nousresearch.com/install.sh | bash`
   (macOS, Linux and WSL). Docs: https://hermes-agent.nousresearch.com/docs
2. The user picks a model and logs in with `hermes setup` (`hermes model`
   changes it later). That step is theirs.
3. Add Heartbeat to Hermes. Run these commands, in this order:

   - `integrations/hermes/install_heartbeat_skill.sh` adds the Heartbeat skill.
   - `integrations/hermes/install_opsec_skill.sh` adds the scan to run before publishing anything.
   - `bash integrations/hermes/install_thinking_skills.sh` adds the eight thinking skills, adapted from LifeOS (MIT).
   - `integrations/hermes/install_program_status_plugin.sh` tells Herdr and the Console when Hermes works or waits.
   - `skills/install_skills.sh` adds the kit's other skills, if they want them (`--check` reports).
   - The last command links the `hermes-hb` command.

   ```bash
   integrations/hermes/install_heartbeat_skill.sh
   integrations/hermes/install_opsec_skill.sh
   bash integrations/hermes/install_thinking_skills.sh
   integrations/hermes/install_program_status_plugin.sh
   skills/install_skills.sh
   mkdir -p ~/.local/bin && ln -sf "$HEARTBEAT_HOME/integrations/hermes/bin/hermes-hb" ~/.local/bin/hermes-hb
   ```

   `hermes-hb` starts Hermes with the Heartbeat skill loaded. Check:
   `hermes-hb -z 'Reply with exactly OK'` answers `OK`.

## 5. Herdr

Check: `command -v hc herdr-app hc.exe`. `hc.exe` is Herdr's Windows command,
which WSL finds only under that name. If `hc` and `herdr-app` both print a path
that does not start with `/mnt/`, Herdr is already installed: keep it, skip
step 1, and do not install it again. Otherwise, a path that starts with `/mnt/`
is Herdr on Windows: do not run it from Ubuntu, skip this step today, and do not
install a second one (see "Programs already on Windows" in step 1).

1. Install (ask first), on macOS and Linux:
   `curl -fsSL https://releases.herdr.dev/app/install.sh | sh`
   (https://herdr.dev). It installs the Herdr app and `hc`, its command
   line. Herdr has a Windows app too, but Heartbeat with Herdr on Windows is
   untested.
2. `integrations/herdr/install_herdr_templates.sh` adds the Heartbeat roles;
   check with `hc templates`.
3. How to work in it: one Herdr space per project, with `hermes-hb` in a
   pane. Details, and how an orchestrator runs other agents as Herdr
   terminals: [integrations/herdr/HERMES_IN_HERDR.md](./integrations/herdr/HERMES_IN_HERDR.md)
   and [console/docs/HERDR.md](./console/docs/HERDR.md).

## 6. Console

Check: `curl -fsS http://127.0.0.1:8787/api/health`.

Build and start it, then open http://127.0.0.1:8787:

```bash
scripts/console_update.sh --build
```

It takes a few minutes the first time and ends with `The Console is ready.`
If it does not, check the internet connection and run the same command again;
it names the file with the full output. Use this command rather than running
`npm` by hand: it retries when `npm` left a download out without saying so.
Later, `scripts/console_up.sh` starts the Console.

`console_up.sh` keeps it running in the background on every system: as a
systemd user service on Linux, as a detached process where there is no
systemd, and with a pid file on macOS. `console/scripts/dev.sh` runs it in
the foreground instead ([console/README.md](./console/README.md)). On
Windows, open the address in the Windows browser: WSL passes `127.0.0.1`
through. Some live-agent details come from Linux's `/proc` and stay empty on
a Mac.

The Console opens on **Today**, the home page. Map is now a tab of Projects
(`/projects?pane=map`); the old `/map` address still opens it. Tell the user
both, and that an old bookmark to the home page now lands on Today. The page
list is in [console/README.md](./console/README.md#pages).
In the address bar these come after `/#`, for example `http://127.0.0.1:8787/#/projects`.

Then set up their Office with the business name from step 0. The Office
shows on the Team page, on its Office floor tab.

```bash
python3 console/scripts/company.py init --name "<name>"
```

Check: `test -f company/org.json && echo ok`.

It starts their company from the example: 30 named staff in eight rooms,
working under that name. The Office floor has a Rename button for later. If
they skipped the question, run `python3 console/scripts/company.py later`
instead: the startup stops asking, and the Office floor keeps offering a
"Start my company" button. Their company is theirs: updates never change it.

## 7. Orchestrator

Needs steps 4 and 6. Check: `console/scripts/orchestrator-gateway.sh status`.

**Only ChatGPT, no Claude?** Hermes can chat through ChatGPT: in
`hermes setup` or `hermes model`, choose **OpenAI Codex** and sign in with
ChatGPT (its own sign-in). If it offers to import the Codex CLI login, answer
No and sign in separately. Then tell Master Control once: "I have no Claude.
Use Codex for every job, and never switch a card to an Anthropic model." That
has not been tested yet. Without Claude Code installed, Codex jobs run at
most 2 at once (`codex_only_cap` in `console/config/runtimes.json` can lower it). Staff jobs also need Herdr (step 5). On Usage,
"Anthropic: n/a" is expected, and staff cards may still show Claude model
names; Codex jobs use your Codex default model. For now, finished work is not
passed to a reviewer automatically without Claude.

1. Create the profile: `hermes profile create orchestrator --clone` (a copy
   of their Hermes settings and skills, without messaging channels). If their
   default Hermes gateway is running (`hermes gateway status`), use
   `console/scripts/hermes_create_profile.py` instead; its header says why
   and how. If an `orchestrator` profile already exists (check:
   `ls ~/.hermes/profiles/orchestrator`), keep it: do not create it again, and
   do not overwrite its files without asking the user.
2. Its instructions. If `SOUL.md` is already there, ask before replacing it:
   `cp console/docs/reference/profiles/orchestrator.SOUL.md ~/.hermes/profiles/orchestrator/SOUL.md`
3. Merge this into `~/.hermes/profiles/orchestrator/config.yaml`, keeping
   what is there; `cwd` is the kit's full path (`echo "$HEARTBEAT_HOME"`):

   ```yaml
   gateway:
     standalone: true
   kanban:
     dispatch_in_gateway: false
   terminal:
     cwd: <the kit's full path>
   platform_toolsets:
     api_server: [browser, code_execution, delegation, file, kanban, memory, session_search, skills, terminal, todo, vision, web]
   ```

4. Its local API, which the Console's chat uses. If the orchestrator profile
   existed before this setup and its `.env`
   (`~/.hermes/profiles/orchestrator/.env`) already has `API_SERVER_KEY`, skip
   this item. Otherwise the key is generated straight into the file and never
   printed:

   ```bash
   E=~/.hermes/profiles/orchestrator/.env
   printf '\nAPI_SERVER_ENABLED=true\nAPI_SERVER_HOST=127.0.0.1\nAPI_SERVER_PORT=8643\n' >> "$E"
   python3 -c 'import secrets; print("API_SERVER_KEY=" + secrets.token_urlsafe(32))' >> "$E"
   ```

5. Restart the Console with `scripts/console_up.sh --restart`: it starts the
   orchestrator's gateway too, and the Console finds it on 127.0.0.1:8643
   and opens its chat. (By hand: `console/scripts/orchestrator-gateway.sh run`
   in a terminal of its own.)

Worker profiles for kanban cards, models and approvals:
[console/docs/ORCHESTRATOR.md](./console/docs/ORCHESTRATOR.md).

## 8. Vault brain

Run `python3 integrations/obsidian/check_obsidian.py` and work through its
`todo` lines until it says `ready`. A check line marked `windows` means the
vault is on the Windows side and `ready` cannot come: follow the Windows note
below instead. If Obsidian is already installed, keep it
and do not install it again; keep the user's existing vaults and plugins too.

- No Obsidian: it lists the install commands for this system (ask first)
  and the download page.
- No vault: the user creates one in Obsidian, or opens a folder of notes as
  one; `--set-vault <folder>` saves it. The check lists the vaults Obsidian
  already knows.
- Plugins: only the user can turn on community plugins (Settings, Community
  plugins, Turn on, then Browse, Install, Enable). Walk them through the list
  the check prints.
- `--init` adds the starter notes: a Home page with the questions and tasks
  agents leave for them, and a daily-note template. It never overwrites a
  note.

Then `python3 scripts/vault_brain.py status`. The optional two-way sync of
project docs into the vault runs as a user service on Linux (ask first); on
macOS run `python3 scripts/vault_sync.py --watch 20` in a terminal of its own
instead: [integrations/obsidian/README.md](./integrations/obsidian/README.md).

Windows: Obsidian on Windows is found by its file under `/mnt/c` and works on
its own; nothing needs a second install. A vault on Windows can be saved with
`--set-vault /mnt/c/Users/<name>/<folder>`, but this check reads nothing inside a
Windows folder: it cannot see that vault's plugins, and `--init` refuses to
write there. Turn on the plugins and add the starter notes in Obsidian on
Windows. The plugin's address is not reachable from WSL by default, and the
vault brain is untested on Windows: skip the vault brain today unless the user
wants to experiment.

## 9. First project

[PROJECTS.md](./PROJECTS.md) shows how to register one. Then the user starts
their agent in the kit folder and says "Open Heartbeat" (Codex:
`cd ~/Projects/Heartbeat && codex`).

## 10. Check and report

Run `scripts/doctor.sh` (or `hb doctor`). Every part they chose should read
`ok`; fix the `todo` lines you can, and leave `skip` for parts they declined.
On Windows, a `skip` line is expected for Hermes and Herdr (it says Windows has
the program) and for `vault-brain` (it says Obsidian is on Windows): nothing
needs a second install there today.
Then tell the user in plain words what is set up and checked, what was
skipped, and what is left for them (logins, Obsidian plugin clicks).

Also tell them how updates work: `hb` and the startup check GitHub for a
newer Heartbeat at most every 12 hours and take it when that is safe, which
means it never overwrites their own changes. `hb update` checks right away.
`export HEARTBEAT_AUTO_UPDATE=check` in their shell startup file makes the
startup only report updates; `off` turns the check off.

After an update that changes the Console, `hb` rebuilds and restarts it before
the agent opens. If the user started you without `hb`, or that step failed, ask
them to type `hb update` again. If it still fails, ask them to run `hb doctor`,
which checks the setup. For a failed build, the full output is in
`~/.local/state/heartbeat-kit/console-update.log`; the message on screen does
not always give the reason.

Then check `curl -fsS http://127.0.0.1:8787/api/health` and tell the user the
Console was updated.

Until the business has a name, the startup prints one line that begins
`Office: no company yet`. Ask the user once what their business is called and
run the `company.py init --name "<name>"` command the line names. If they say
not now, run its `company.py later` command, and the startup stops asking.

## Every day

Tell the user: on Windows, click Start, type Ubuntu, and press Enter; in that
black window, type `hb` and press Enter. If they see "'hb' is not recognized",
they are in PowerShell: close it and use Ubuntu. On a Mac or Linux, type `hb`
in a terminal. Their agent opens in the Heartbeat folder and runs the startup
(updates, their projects, the checks, and the Console at
http://127.0.0.1:8787). `hb resume <project>` goes straight to one
project, `hb console` opens the Console, `hb doctor` checks the setup, and
`hb update` gets the latest Heartbeat.

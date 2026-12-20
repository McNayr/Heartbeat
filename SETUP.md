# Setup, step by step

Written for an AI agent that sets Heartbeat up for someone; a person can
follow it too. Tell your agent (Claude Code, Codex, Hermes or any agent with
a terminal): "Set up Heartbeat from https://github.com/McNayr/Heartbeat by
following its SETUP.md."

## Rules while you set up

- Ask the user before you install software, run anything with `sudo`, add a
  service that starts at login, or edit their shell startup file. Show the
  exact command and wait for a yes; no answer means no.
- Logins are theirs. Start the login command and let them finish it. Never
  type a password, API key or one-time code for them, and never print a key.
- Each step starts with a check. When the check passes, move on.
- If a step fails twice, stop and tell the user, with the command and its
  output.
- Commands run from the kit folder, `$HEARTBEAT_HOME`, unless a step says
  otherwise.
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
| Console | a local web app: project map, live agents, kanban board, usage, orchestrator chat | `uv`, Node.js 22 or newer |
| Orchestrator | a Hermes profile that plans work and hands it to other agents; chat with it in the Console | Hermes and the Console |
| Vault brain | agents search their Obsidian vault, file tasks and questions there, and log their day | Obsidian |

## 1. Tools

Check: `bash --version`, `git --version`, `python3 --version` (3.11 or
newer), `rg --version`. For the Console also `uv --version` and
`node --version`.

Missing ones, by system (ask first):

- Arch: `sudo pacman -S --needed git python ripgrep uv nodejs npm`
- Debian or Ubuntu: `sudo apt install git python3 ripgrep`, then uv from
  https://docs.astral.sh/uv/ and Node.js 22+ from https://nodejs.org (the
  distro's Node.js is often older)
- macOS: Homebrew from https://brew.sh, then
  `brew install git python ripgrep uv node`. Open a new terminal afterwards:
  `python3 --version` must show Homebrew's Python, not the 3.9 that comes
  with macOS.

## 2. The kit

Check: `test -f "$HEARTBEAT_HOME/AGENTS.md" && echo ok`

```bash
git clone https://github.com/McNayr/Heartbeat.git ~/Projects/Heartbeat
export HEARTBEAT_HOME="$HOME/Projects/Heartbeat"
cd "$HEARTBEAT_HOME"
```

Ask, then add that `export` line to `~/.bashrc` (or `~/.zshrc`) so new
terminals have it.

## 3. Heartbeat for every agent

```bash
scripts/install_runtime_links.sh    # the Heartbeat skill for Claude Code, Codex, Antigravity/Gemini
scripts/self_test.sh                # check: ends with "PASSED"
```

Then the `hb` command, so Heartbeat opens from any terminal:

```bash
mkdir -p ~/.local/bin && ln -sf "$HEARTBEAT_HOME/bin/hb" ~/.local/bin/hb
command -v hb    # prints nothing while ~/.local/bin is not on PATH
```

If `command -v hb` prints nothing, ask, then add
`export PATH="$HOME/.local/bin:$PATH"` to `~/.zshrc` (macOS) or `~/.bashrc`.

If they want the agent catalogs: `agents/install_agents.sh` (check:
`agents/install_agents.sh --check`). It never overwrites an agent file they
changed unless they agree to `--force`, which backs theirs up first.

## 4. Hermes

Check: `hermes --version`.

1. Install (ask first):
   `curl -fsSL https://hermes-agent.nousresearch.com/install.sh | bash`.
   Docs: https://hermes-agent.nousresearch.com/docs
2. The user picks a model and logs in with `hermes setup` (`hermes model`
   changes it later). That step is theirs.
3. Add Heartbeat to Hermes:

   ```bash
   integrations/hermes/install_heartbeat_skill.sh         # the Heartbeat skill
   integrations/hermes/install_opsec_skill.sh             # scan before publishing anything
   integrations/hermes/install_program_status_plugin.sh   # tells Herdr and the Console when Hermes works or waits
   skills/install_skills.sh                               # the kit's other skills, if they want them (--check reports)
   mkdir -p ~/.local/bin && ln -sf "$HEARTBEAT_HOME/integrations/hermes/bin/hermes-hb" ~/.local/bin/hermes-hb
   ```

   `hermes-hb` starts Hermes with the Heartbeat skill loaded. Check:
   `hermes-hb -z 'Reply with exactly OK'` answers `OK`.

## 5. Herdr

Check: `command -v hc herdr-app`.

1. Install (ask first): `curl -fsSL https://herdr.dev/install.sh | sh`
   (https://herdr.dev).
2. `integrations/herdr/install_herdr_templates.sh` adds the Heartbeat roles;
   check with `hc templates`.
3. How to work in it: one Herdr space per project, with `hermes-hb` in a
   pane. Details, and how an orchestrator runs other agents as Herdr
   terminals: [integrations/herdr/HERMES_IN_HERDR.md](./integrations/herdr/HERMES_IN_HERDR.md)
   and [console/docs/HERDR.md](./console/docs/HERDR.md).

## 6. Console

Check: `curl -fsS http://127.0.0.1:8787/api/health`.

```bash
(cd console/frontend && npm ci && npm run build)
scripts/console_up.sh     # then open http://127.0.0.1:8787
```

`console/scripts/dev.sh` runs it in the foreground instead
([console/README.md](./console/README.md)). On macOS use `dev.sh`, in a
terminal of its own: `console_up.sh` needs Linux's systemd. Some live-agent
details come from Linux's `/proc` and stay empty on a Mac.

## 7. Orchestrator

Needs steps 4 and 6. Check: `console/scripts/orchestrator-gateway.sh status`.

1. Create the profile: `hermes profile create orchestrator --clone` (a copy
   of their Hermes settings and skills, without messaging channels). If their
   default Hermes gateway is running (`hermes gateway status`), use
   `console/scripts/hermes_create_profile.py` instead; its header says why
   and how.
2. Its instructions:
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

4. Its local API, which the Console's chat uses. The key is generated
   straight into the file and never printed:

   ```bash
   E=~/.hermes/profiles/orchestrator/.env
   printf '\nAPI_SERVER_ENABLED=true\nAPI_SERVER_HOST=127.0.0.1\nAPI_SERVER_PORT=8643\n' >> "$E"
   python3 -c 'import secrets; print("API_SERVER_KEY=" + secrets.token_urlsafe(32))' >> "$E"
   ```

5. Start it with `console/scripts/orchestrator-gateway.sh run` in a terminal
   of its own (a Herdr pane works), then restart the Console:
   `scripts/console_up.sh --restart`, or on macOS stop `dev.sh` (Ctrl+C) and
   start it again.
   The Console finds it on 127.0.0.1:8643 and opens its chat.

Worker profiles for kanban cards, models and approvals:
[console/docs/ORCHESTRATOR.md](./console/docs/ORCHESTRATOR.md).

## 8. Vault brain

Run `python3 integrations/obsidian/check_obsidian.py` and work through its
`todo` lines until it says `ready`:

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

## 9. First project

[PROJECTS.md](./PROJECTS.md) shows how to register one. Then the user starts
their agent in the kit folder and says "Open Heartbeat" (Codex:
`cd ~/Projects/Heartbeat && codex`).

## 10. Check and report

Run `scripts/doctor.sh` (or `hb doctor`). Every part they chose should read
`ok`; fix the `todo` lines you can, and leave `skip` for parts they declined.
Then tell the user in plain words what is set up and checked, what was
skipped, and what is left for them (logins, Obsidian plugin clicks).

## Every day

Tell the user: type `hb` in a terminal and their agent opens in the Heartbeat
folder and runs the startup (their projects, the checks, and the Console at
http://127.0.0.1:8787). `hb resume <project>` goes straight to one project,
`hb console` opens the Console, and `hb doctor` checks the setup.

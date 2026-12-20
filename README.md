# Heartbeat

Heartbeat is a file-based workflow OS for working with AI agents (Claude Code,
Codex, Antigravity/Gemini CLI and Hermes) across many projects. Agents keep
every project's state in plain Markdown files, so any session in any of these
tools can pick up exactly where the last one stopped. Files are memory; chat
is not.

## Quick Start

Open Codex, Claude Code, Hermes or any agent with a terminal, and paste:

```text
Set up Heartbeat from https://github.com/McNayr/Heartbeat by following its SETUP.md.
```

It asks which parts you want, asks before installing anything, and leaves
logins to you. When it is done, type `hb` in a terminal: your agent opens
Heartbeat, lists your projects and starts the web Console at
http://127.0.0.1:8787. `hb doctor` checks every part of the setup.
[SETUP.md](./SETUP.md) is also the full guide if you would rather do it by
hand.

## What's Inside

- **Startup**: an agent opens Heartbeat, reads the project registry and the
  mission board, offers a preflight check, and resumes the project you pick
  from its save files ([START_HERE.md](./START_HERE.md)).
- **Closeout**: before a session ends, the agent updates the project's current
  state, restart point, to-do list and chronology, then commits its own files
  ([SESSION_SHUTDOWN.md](./SESSION_SHUTDOWN.md)).
- **Rules for agents**: what to load, when to delegate, when to stop and ask,
  and what to do near a usage limit ([WORKFLOW_RULES.md](./WORKFLOW_RULES.md),
  [AGENT_STRATEGY.md](./AGENT_STRATEGY.md), [AUTONOMY.md](./AUTONOMY.md),
  [USAGE_AND_LIMITS.md](./USAGE_AND_LIMITS.md)).
- **Templates** for every project file ([templates/](./templates/)).
- **Scripts**: launcher, preflight, self-test, usage tracker, mid-session
  check and agent-catalog checks ([scripts/](./scripts/)).
- **Entry files** each tool loads on its own: `AGENTS.md` (Codex and
  Antigravity), `CLAUDE.md` (Claude Code) and `GEMINI.md` (Gemini CLI), plus
  one Heartbeat skill shared by all of them
  ([integrations/skills/heartbeat/SKILL.md](./integrations/skills/heartbeat/SKILL.md)).
- **hermes-bag** ([hermes-bag/](./hermes-bag/README.md)): command-line
  helpers for Hermes or any agent with a terminal: one compact startup read
  for every project (`prime`), lane checkpoints that survive a crash or a new
  session, and usage and log checks that set the operating mode.
- **Heartbeat Console** ([console/](./console/README.md)): a local web app
  with a map of your projects, a live panel of every agent session on the
  machine, your Hermes kanban board, usage gauges, and a chat with the
  orchestrator, a Hermes profile that plans work and hands it to worker
  agents.
- **Vault brain** ([integrations/obsidian/](./integrations/obsidian/BRAIN.md)):
  agents search and recall from your Obsidian vault, file tasks and questions
  for you there, and log their day in your daily note; an optional two-way
  sync keeps each project's Markdown in the vault too.
- **Herdr integration** ([integrations/herdr/](./integrations/herdr/HERMES_IN_HERDR.md)):
  templates that start Heartbeat agents as Herdr terminals, and the steps an
  orchestrator follows to run, steer and collect them.
- **Hermes skills** ([skills/](./skills/README.md)): 37 skills written while
  running this setup, from plans, reviews and debugging to Obsidian, Herdr,
  Android, Godot and self-hosted services.
- **Agent catalogs** ([agents/](./agents/README.md)): the 172 Claude Code and
  175 Codex specialist agents this setup uses, from VoltAgent's MIT-licensed
  catalogs.
- **Opsec skill**: scans a repository for secrets, personal details and
  machine paths before you publish it
  ([integrations/hermes/skills/opsec/SKILL.md](./integrations/hermes/skills/opsec/SKILL.md)).

## Setup by hand

You need Linux or macOS with `bash`, `git`, `python3` 3.11 or newer and `rg`
(ripgrep); on a Mac, Homebrew's Python. [SETUP.md](./SETUP.md) has each step
with its check.

1. Clone it where you keep projects, and tell your shell where it is:

   ```bash
   git clone https://github.com/McNayr/Heartbeat.git ~/Projects/Heartbeat
   echo 'export HEARTBEAT_HOME="$HOME/Projects/Heartbeat"' >> ~/.bashrc   # or ~/.zshrc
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
4. Herdr (optional): install it from https://herdr.dev
   (`curl -fsSL https://herdr.dev/install.sh | sh`), add the Heartbeat roles
   with `integrations/herdr/install_herdr_templates.sh`, and give each project
   its own Herdr space with Hermes in a pane
   ([HERMES_IN_HERDR.md](./integrations/herdr/HERMES_IN_HERDR.md)).
5. Console (optional, needs `uv` and Node.js 22+): build it once with
   `cd console/frontend && npm ci && npm run build`, then start it with
   `scripts/console_up.sh` (on macOS: `console/scripts/dev.sh`) and open
   http://127.0.0.1:8787.
6. Orchestrator (optional): a Hermes profile that plans work and hands it to
   other agents, with its chat in the Console: [SETUP.md](./SETUP.md) step 7.
7. Vault brain (optional): `python3 integrations/obsidian/check_obsidian.py`
   looks for Obsidian, a vault and the plugins, and says what to do next
   ([BRAIN.md](./integrations/obsidian/BRAIN.md)).
8. Register your first project: [PROJECTS.md](./PROJECTS.md) explains how.

Then start your agent and say **"Open Heartbeat"**.

## Daily Loop

1. **`hb`** (or tell your agent "Open Heartbeat"): the agent lists your
   projects in priority order, starts the Console, and asks which one to
   resume.
2. **Work**: the agent keeps that project's state in the project's own files
   and asks before anything risky ([AUTONOMY.md](./AUTONOMY.md)).
3. **"Close out"** (or "save"): the agent records the restart point, updates
   the to-do list and chronology, and commits its own files.

## Tools

| Need | Command | Read |
| --- | --- | --- |
| Open Heartbeat in your agent | `hb` (`hb resume <project>`) | [SETUP.md](./SETUP.md) |
| Check the whole setup | `hb doctor` (`scripts/doctor.sh`) | [SETUP.md](./SETUP.md) |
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

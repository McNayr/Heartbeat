# Runtimes

Last updated: 2026-11-06

Heartbeat is runtime-neutral: every agent tool reads the same files, follows the
same [START_HERE.md](./START_HERE.md) ladder, and writes the same project state.
This page is the only place runtime-specific mechanics live.

## Design

- **Hub**: Heartbeat files + project files. No runtime's private memory is a
  source of truth.
- **Orchestrator**: whichever interactive runtime the operator is using right
  now. There is no permanently "primary" tool.
- **Workers**: Hermes cron/VPS jobs, subagents, kanban workers, and Herdr
  panes — bounded by [AUTONOMY.md](./AUTONOMY.md) and the usage mode.
- **Switching tools is just a resume.** When one runtime hits its quota, save
  state per [SESSION_SHUTDOWN.md](./SESSION_SHUTDOWN.md), open another runtime,
  say `Open Heartbeat`, and continue from files.

## How Each Runtime Finds Heartbeat

All Heartbeat skills below point at one source of truth:
[`integrations/skills/heartbeat/SKILL.md`](./integrations/skills/heartbeat/SKILL.md)
(symlinked), except Hermes, which installs a copy
(`integrations/hermes/install_heartbeat_skill.sh`).

| Runtime | Auto-loaded in this folder | Global skill (works from any directory) | Usage signal |
| --- | --- | --- | --- |
| Claude Code (`claude`) | `CLAUDE.md` → imports `AGENTS.md` | `~/.claude/skills/heartbeat` → symlink | platform limit warnings, `/status` |
| Codex CLI (`codex`) | `AGENTS.md` | `~/.codex/skills/heartbeat` → symlink | `/status`, platform warnings |
| Antigravity (`agy`) | `AGENTS.md` + `GEMINI.md` (walks up to repo root) | `~/.agents/skills/heartbeat` → symlink | platform quota warnings |
| Gemini CLI (`gemini`) | `GEMINI.md` → points to `AGENTS.md` | `~/.agents/skills/heartbeat` → symlink | platform quota warnings |
| Hermes (`hermes`) | — | `~/.hermes/skills/workflow/heartbeat` (installed by `integrations/hermes/install_heartbeat_skill.sh`) | `hermes usage` |
| Shell / manual | — | `bin/heartbeat.sh` | `scripts/session_usage_check.sh` |

Re-link or verify all of these with:

```bash
"$HEARTBEAT_HOME/scripts/install_runtime_links.sh"          # create/repair
"$HEARTBEAT_HOME/scripts/install_runtime_links.sh" --check  # verify only
```

`scripts/heartbeat_runtime.sh` detects the current runtime for launcher output
(advisory only, no side effects). Override for tests with
`HEARTBEAT_RUNTIME=claude|codex|antigravity|gemini|hermes|generic`.

## Role Mapping

Abstract roles come from [AGENT_STRATEGY.md](./AGENT_STRATEGY.md).

| Role | Claude Code | Codex CLI | Antigravity | Hermes |
| --- | --- | --- | --- | --- |
| Mapper | `Explore` subagent | `code-mapper`, `research-analyst` TOMLs | subagent with mapper TOML instructions, `EnableWriteTools: false` | `delegate_task` read-only |
| Strategy | `Plan` subagent | `architect-reviewer` | architect TOML subagent | main thread |
| Builder | `general-purpose` subagent (or main thread) | builder TOMLs (`workspace-write`) | builder TOML subagent, `Workspace: "branch"` | `delegate_task` with owned files |
| Reviewer | `/code-review`, `/security-review` skills or a review subagent | `reviewer`, `security-auditor` | reviewer TOML subagent | `delegate_task` read-only |
| Docs | main thread | `documentation-engineer` | docs TOML subagent | main thread |

## Runtime Notes

### Claude Code

- `CLAUDE.md` in this folder imports `AGENTS.md`, so the startup ladder loads
  automatically when a session starts here. From any other directory, the
  `heartbeat` skill triggers on "Open Heartbeat" / "resume <project>".
- Subagents do not read Codex TOMLs. Pass the relevant TOML's
  `developer_instructions` into the subagent prompt when a specialist persona
  genuinely helps.

### Codex CLI

- Reads `AGENTS.md` and the 175 TOMLs natively. TOML `model` pins are honored,
  so pin compatibility matters — see the ledger in
  [AGENT_MAINTENANCE.md](./AGENT_MAINTENANCE.md) before relying on a role.

### Antigravity (`agy`)

- Loads `AGENTS.md` and `GEMINI.md` from the working directory up to the repo
  root (24 KB per file, 20k-token shared rules budget), so both entry files are
  kept tiny.
- `~/.agents/skills/corp-sdlc-orchestrator` can turn TOML personas into native
  subagents (ignoring `model` pins; `read-only` → `EnableWriteTools: false`,
  `workspace-write` → `true`). **Opt-in only**: use it when the operator asks for
  a full team / SDLC run. Ordinary work follows the team ceilings in
  [AGENT_STRATEGY.md](./AGENT_STRATEGY.md); a six-stage, many-agent run for a
  task a pair could finish is an anti-pattern.
- Curated playbook skills (`writing-plans`, `systematic-debugging`,
  `test-driven-development`, `differential-review`, `webapp-testing`,
  `frontend-design`, `modern-python`, `mcp-builder`, `prd-development`) are
  available from `~/.agents/skills/` to Antigravity and Gemini CLI.
- Runtime behavior of the orchestrator is **unverified** — see the ledger.

### Gemini CLI

- Reads `GEMINI.md` (a pointer to `AGENTS.md`) and skills from
  `~/.agents/skills/`.

### Hermes

- Startup: the Heartbeat skill (installed by
  `integrations/hermes/install_heartbeat_skill.sh`) runs the launcher and reads
  `PROJECTS.md` and `MISSION_BOARD.md`.

#### Hermes 0.23 surfaces — which one to use

Verified 2026-11-06 on this machine (`hermes --version` = v0.23.0). Local docs:
`~/.hermes/hermes-agent/website/docs/user-guide/features/<file>` and
`~/.hermes/hermes-agent/website/docs/reference/cli-commands.md`.

| Surface | What it is | Use it when |
| --- | --- | --- |
| `delegate_task` (`delegation.md`) | parent-bounded subagents, up to 10 in parallel; children cannot delegate, clarify, use memory, or cron | minutes-long bounded subtasks the main thread briefs and verifies in the same session — the default for the team shapes in [AGENT_STRATEGY.md](./AGENT_STRATEGY.md) |
| `hermes kanban` + `kanban_*` tools (`kanban.md`, `kanban-tutorial.md`) | durable SQLite board (`~/.hermes/kanban.db`, shared across profiles): cards claimed atomically, dependencies via parents, statuses triage → todo → scheduled → ready → running → blocked → review → done → archived; the dispatcher runs inside the gateway (`hermes kanban daemon` is deprecated); cards can run in goal mode; agents use `kanban_show/list/create/complete/request_review/request_changes/block/heartbeat/comment/link/attach` | multi-task pipelines that outlive one session, review and handoff steps, work split across profiles |
| `/goal` (`goals.md`) | one persistent goal in one session — a Ralph loop with a judge model and a 20-turn default budget | keep iterating a single task in a single session until its stated condition holds |
| Herdr terminals (**herdr-core** `hc` 0.1.18 + the **herdr-app** window; legacy `herdr` 0.9.5 TUI is a fallback only) | persistent terminals for any CLI agent (Hermes profiles via `hermes-hb`, Claude Code, Codex, Antigravity `agy`) with OSC 7501 status idle / working / blocked / done / error, templates (`hc templates`: `heartbeat-orchestrator`, `-worker-a`, `-worker-b`, `-claude-code`, `-codex`, `-antigravity`), `hc run/send/wait/read`, child reports as `<hc from=…>`; Hermes reports status through the `program-status` plugin (worker-a verified) | long-running, steerable or cross-runtime work the operator may watch or take over, a second model family, work that must outlive the orchestrator's turn; the Console's Herdr tab reads hc first — procedure in [integrations/herdr/HERMES_IN_HERDR.md](./integrations/herdr/HERMES_IN_HERDR.md) |
| `hermes -z` / tmux | a plain extra Hermes process | only when none of the above fits (ad hoc, throwaway) |

Decision rule (same in [AGENT_STRATEGY.md](./AGENT_STRATEGY.md)): result needed
now and the parent verifies it → `delegate_task`; a card trail, dependencies, or
another profile later → kanban; a human may take over, the worker is not Hermes,
or the work outlives the turn → hc terminal from a template.

Other 0.23 surfaces:

- `hermes project` — named multi-folder workspaces; `bind-board` gives kanban
  tasks a deterministic worktree/branch (`cli-commands.md`, `git-worktrees.md`).
- `hermes dashboard` — web UI at `127.0.0.1:9119`: config, sessions, kanban,
  cron, chat, skills, plugin tabs (`web-dashboard.md`,
  `extending-the-dashboard.md`); `hermes desktop` / `hermes webapp` is the
  desktop app with its own plugin SDK.
- `hermes curator` — background skill maintenance (stale/archive, pin/lock;
  `curator.md`); `hermes skills` installs from skills.sh, ClawHub, and GitHub
  taps, `hermes skills check|update` keeps them current.
- `hermes peer` — bot-to-bot DMs across machines.
- `hermes pause` / `hermes resume` — emergency stop and restart of cron, kanban,
  and gateway turns.
- `/heartbeat every <interval> <prompt>` — a per-session recurring prompt
  (`heartbeat.md`). **Unrelated to Heartbeat.**

Whatever surface runs the work, the result still
lands in project files per [SESSION_SHUTDOWN.md](./SESSION_SHUTDOWN.md).

## Adding A New Runtime

1. Confirm which instruction file it auto-loads and where it reads skills.
2. Point both at existing files (pointer file + skill symlink); never fork the
   startup procedure into runtime-specific prose.
3. Add a row to the tables above, a case to `scripts/heartbeat_runtime.sh` and
   `scripts/install_runtime_links.sh`, and run `scripts/self_test.sh`.

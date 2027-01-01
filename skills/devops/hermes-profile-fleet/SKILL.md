---
name: hermes-profile-fleet
description: Use when adding Hermes profiles beside a live gateway.
version: 1.1.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [hermes, profiles, gateway, multiplex, kanban, api-server]
    related_skills: [hermes-agent, kanban-orchestrator, local-agent-stores]
---

# Hermes profile fleet beside a live default gateway (Hermes 0.23)

## When to Use

- Creating `orchestrator`/worker/bot profiles while a default gateway (Matrix, Telegram, ...) is running and must not change.
- Giving a named profile its own gateway or API server (`API_SERVER_*`) next to the default one.
- Wiring a kanban fleet (boards, projects, assignees) from a script or a delegated subagent.

Full record of a verified build (Heartbeat Console orchestrator):
`$HEARTBEAT_HOME/console/docs/ORCHESTRATOR.md`; reusable
helpers: `scripts/hermes_create_profile.py`, `scripts/orchestrator-gateway.sh` in that repo.

## Rules

- A running single-profile default gateway starts **multiplexing in place** — and writes
  `gateway.multiplex_profiles: true` into `~/.hermes/config.yaml` — the moment a second
  non-standalone profile is published (`gateway/run_profile_reconcile.py::_multiplex_for_added_profile`;
  `hermes profile create` pokes it over the control socket, a watcher rescans every 30 s). If the
  default gateway/config must stay untouched, every new profile needs `gateway.standalone: true`
  **before** it is published: run Hermes' own `create_profile()` with a `finish_profile_layout`
  hook that writes the flag into the staging dir (see `hermes_create_profile.py`), never the bare CLI.
- A named profile's `gateway run/start` refuses (exit 78) unless its config has
  `gateway.standalone: true` (temporary shim) or `--force`. Pair it with
  `kanban.dispatch_in_gateway: false` so only the default gateway dispatches cards; the cron ticker
  lists every profile but `_cron_profile_gate` stands down for homes whose own gateway is live.
- `hermes -p <p> -z "..."` (oneshot) auto-starts an `--idle-exit` gateway for that profile that
  **inherits the caller's environment** (incl. `HERMES_DELEGATED_CHILD_CONTEXT` → fenced tools).
  Start real gateways with every `HERMES_*`/`AI_AGENT`/`HC_*`/`HERDR_*` var stripped (`env -i` with a
  filtered list): `HC_TERMINAL_ID`/`HC_SCOPE` are a Herdr pane's identity, and `hc run` from a gateway
  that kept them parents its jobs to that pane. `hermes -p <p> gateway stop` any auto-started one first
  ("A gateway already owns this host").
- `--clone` strips messaging channels (MATRIX_*/platform sections) by itself, but copies
  `SUDO_PASSWORD`, `HASS_URL`, `HERMES_EPHEMERAL_SYSTEM_PROMPT`, plugins — prune by hand; the
  Anthropic login stays in the root `~/.hermes/auth.json` and is shared (verify with `-z`).
  It also copies `config.yaml`'s `command_allowlist`. That list holds every "always" the
  operator ever saved (recursive delete, service restarts, ...), so the new agent runs those
  commands without asking. Trim the list for a profile that runs unattended or acts for the
  operator, and set its `approvals.timeout` to how fast he can answer from that profile's
  surface. Edit a profile config with `patch` and diff it against a backup.
- API server bridge: `API_SERVER_ENABLED/HOST/PORT/KEY` in the profile `.env` (own port!);
  `POST /v1/chat/completions` + `X-Hermes-Session-Id` keeps history server-side (session shows as
  `source=api_server` in the profile's `state.db`). The `hermes-api-server` toolset bundle
  **excludes kanban** — `hermes -p <p> tools enable kanban --platform api_server`.
  A flagged command in an API turn waits on an `approval.request` stream frame. A client that
  never answers it (`POST /v1/runs/{id}/approval`; detail in
  `skill_view(name='hermes-agent', file_path='references/approvals.md')`)
  gets every such command denied at `approvals.timeout`.
- Keep a standalone profile gateway running outside any session as a transient user unit:
  `systemd-run --user --quiet --collect --unit=<name> -p WorkingDirectory=<repo> -p TimeoutStopSec=90 <repo>/scripts/orchestrator-gateway.sh run`
  (start-if-down recipe: `local-system-resources` `references/background-services.md`). Keep
  `TimeoutStopSec=90`: the gateway drains turns for up to 60 s (cron 30 s) on SIGTERM and warns
  "Stale systemd unit detected" below 90 s, and Omarchy gives user units 2 s
  (`/etc/systemd/user.conf.d/10-faster-shutdown.conf`), so a stop or restart would cut a turn mid-drain.
  A transient unit's properties are fixed at creation: stop the unit and start it again to apply a change. It outlives the
  pane and session, starts from the user manager's environment (no `HERMES_*` markers), and ends at logout
  or reboot. Liveness: its API `/health`, the unit, or `gateway.lock` pid + start time (`local-agent-stores`),
  never `pgrep` on `-p <p> gateway run`. A client that checks the API once at its own startup (a chat bridge
  enabled only if `/health` answers) keeps that answer: start it after `/health` answers, or configure the
  bridge explicitly when the client re-checks per request.
- `hermes update` pauses every bare profile gateway, a transient unit's included, and replays it from
  the updater's own process (`hermes_cli/update_cmd_posix_pause.py` `_relaunch_bare`, env built from the
  updater's). The replay has left the unit: run from a Herdr pane, it sits in that pane's cgroup and
  carries `HC_TERMINAL_ID`/`HC_SCOPE`, `HERMES_KANBAN_BOARD` and `HERMES_INTERACTIVE`. Detect it from the
  `gateway.lock` pid: `/proc/<pid>/cgroup` does not end in `/<unit>.service`, and those keys are in
  `/proc/<pid>/environ`. Heal only when `gateway_state.json` shows `active_agents` 0 (else you cut a
  turn): `hermes -p <p> gateway stop`, wait for the pid to exit, start the unit again. Heartbeat
  `scripts/console_up.sh` (`orch_heal`) does this on every Heartbeat launch; `--status` only reports it.
- `hermes kanban ...` / `hermes project ...` mutations are refused inside a `delegate_task` child;
  when the mutation *is* the delegated task run them with `env -u HERMES_DELEGATED_CHILD_CONTEXT`.
  `hermes project bind-board` writes `projects.board_slug` + the board's `default_workdir`; the
  board-side `project_id` only via `hermes_cli.kanban_db_boards.write_board_metadata(slug, project_id=...)`.
- Hermes' Python for scripts that import `hermes_cli`: paths from `hermes --run-module site`
  (`PYTHONPATH=~/.hermes/hermes-agent:<venv site-packages>` with the tools python3); the venv has
  no PyYAML (ruamel only). Directory names with long digit runs are masked (`****`) in tool output —
  resolve them with shell globs.
- Skills are per profile (`~/.hermes/profiles/<p>/skills/<category>/<skill>/`), and
  `hermes skills install` targets only the invoking profile: give a new profile its skills with
  `hermes --profile <p> skills install <id>` or `cp -r` from the default tree (heartbeat, herdr,
  antigravity-cli, kanban-* for orchestrator/worker roles), then confirm with
  `hermes --profile <p> skills list`. Same for `SOUL.md`: write the role prompt into the profile dir.
- Verify after each step: sha256 of `~/.hermes/config.yaml`/.env, `gateway_state.json`
  (`served_profiles`, `multiplex_standalone_reason`), `hermes gateway status` ("standalone by config: …"),
  `hermes kanban assignees` (ON DISK yes).

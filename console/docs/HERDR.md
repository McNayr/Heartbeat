# Herdr on this laptop — herdr-core (`hc`) first

Herdr (<https://herdr.dev>) is the runtime the Heartbeat Console and the
orchestrator use to run and observe coding agents in persistent terminals. Two
generations are installed; **the Console, the templates and every procedure
target the current one**:

| | Current: herdr-app + herdr-core | Legacy: `herdr` TUI (appendix) |
| --- | --- | --- |
| Binaries | `~/.local/bin/herdr-app` (window), `~/.local/bin/herdr-core` + `hc` **0.1.18** (CLI) | `~/.local/bin/herdr` 0.9.5 (`/usr/bin/herdr` 0.9.1 pacman copy, shadowed) |
| Socket | `$XDG_RUNTIME_DIR/herdr-core/default.sock` (`/run/user/1000/herdr-core/`), JSON-RPC 2.0, one line per message; `HC_SOCKET_PATH` / `HC_SESSION` override | `~/.config/herdr/herdr.sock`, protocol 22, `{"id","method","params"}` lines |
| Config | `~/.config/herdr-core/config.toml` (optional), templates in `~/.config/herdr-core/templates/*.md`; `~/.config/herdr-app/` (layouts, mods, `AGENTS.md`) | `~/.config/herdr/config.toml`, `session.json`, logs |
| Status model | the program's own OSC 7501 reports: `idle working done blocked error` (+ `kind`, `msg`); `status: null` = never reported | detection-based `agent_status` idle/working/blocked/done/unknown |
| Env inside a terminal | `HC_TERMINAL_ID`, `HC_TERMINAL_SOCKET`, `HC_SESSION`, `TERM_PROGRAM=ghostty` identity | `HERDR_ENV=1`, `HERDR_PANE_ID`, `HERDR_SOCKET_PATH`, `HERDR_BIN_PATH` |
| Console source | `backend/heartbeat_console/sources/herdr.py` — hc rows first (`backend: "hc"`, every terminal incl. finished) | same file, fallback rows (`backend: "legacy"`) when the hc socket does not answer |

Operator rules that never change: never `hc server stop`/`restart` (every
terminal dies or is parked), never bare `herdr-app` from an agent (it raises the
window), only kill/rm terminals you started, `hc ls` lists the operator's work
too. The Hermes-side procedure (status plugin, wrapper, templates, delegation
rule) is
`$HEARTBEAT_HOME/integrations/herdr/HERMES_IN_HERDR.md`.

## Inspect (read-only)

```bash
hc server status                 # core identity, version, pid, holders, live/finished counts
hc ls [--all] [--label k=v]      # live terminals: address, name, agent, cwd, status, where
hc get t3                        # one terminal's facts (argv, foreground, labels, status, first_message)
hc read t3 --lines 0             # the screen only (no scroll input into a full-screen app)
hc events --json [--label k=v]   # fact changes as they happen (status, turn, finished, …)
hc templates                     # roles you can start by name
herdr-app ls                     # spaces > tabs > terminals (pane ids), no window needed
herdr-app status                 # layout, focus, errors
```

Observed facts (2026-11-06): `hc get` returns `cwd` (launch folder),
`foreground {argv,cwd,name,pid}`, `labels` (herdr-app sets `herdr.space`,
`herdr.tab`, `where: "<space> / <tab>"`), `status` (one 7501 record or null),
`status_ms`, `reported`, `turn` (counts status leaving `working`), `state`
live|finished, `exit_code`, `first_message {sent, started, turn|reason}` for
template launches, `parent`, `notify`, `template`, `identity: "ghostty"`.

## Status: who reports what

| Program | OSC 7501 | How |
| --- | --- | --- |
| Claude Code (`claude`) | yes | native |
| Codex (`codex --no-daemon`) | yes | native; `--no-daemon` is required under hc |
| Antigravity CLI (`agy`) | yes | native (`app: antigravity`; a new folder starts `blocked kind=permission "Trust this folder?"` → `hc keys <t> enter`) |
| Hermes (`hermes`, `hermes-hb`) | **only with the `program-status` plugin** | the plugin writes the report to the session's pty from the profile gateway; verified in profile `worker-a`: `hc get` → `{"app":"hermes","state":"working"|"done"|"blocked","kind":"question","msg":…}`; the default profile still shows `status: null` → Console `unknown` until the operator enables it (HERMES_IN_HERDR.md §7) |
| plain shells, builds | none | `hc wait` waits for exit; `--output X` matches printed text |

## Layout conventions (herdr-app)

- One **space per Heartbeat project** — name = project slug, folder = project
  home: `herdr-app do space.new --name heartbeat-console --folder $HEARTBEAT_HOME/console`.
- One **tab per lane** — name = lane (`orchestrator`, `worker-a`, `review`,
  `claude`): `herdr-app do tab.new --space <id> --name worker-a --folder <repo> --argv hermes-hb --argv --profile --argv worker-a`.
  hc then labels the terminal `where: "<slug> / <lane>"`; the Console's Herdr
  tab shows that label, so `<slug>/<lane>` is the name you look for.
- Agents nobody needs to see: `hc run --bg --name <slug>-<lane> --cwd <repo> --label project=<slug> --label lane=<lane> <template> "<task>"`
  (hc names: `[a-z0-9_-]{1,32}`, no `/`).

## Run agents: templates

Installed by `$HEARTBEAT_HOME/integrations/herdr/install_herdr_templates.sh`
(`--check` for drift) into `~/.config/herdr-core/templates/`: `heartbeat-orchestrator`,
`heartbeat-worker-a`, `heartbeat-worker-b` (Hermes profiles via `hermes-hb`,
`stop: ctrl+c`), `heartbeat-claude-code` (`claude`), `heartbeat-codex`
(`codex --no-daemon`), `heartbeat-antigravity` (`agy`). A template launch sends
the body plus the task as the first message once the agent reports a status
(up to 60 s); check `first_message.sent` in `hc get`.

```bash
hc run --bg --name hbc-worker-a --cwd $HEARTBEAT_HOME/console heartbeat-worker-a "Implement X; report with hc send when done or stuck."
hc send --wait hbc-worker-a "Also cover the empty case"
hc wait --children all          # from the orchestrator's terminal; reports arrive as <hc from="t16 hbc-worker-a">…</hc>
hc kill hbc-worker-a; hc rm hbc-worker-a
```

## Socket API facts for the Console backend (`sources/herdr.py`)

Schema: `hc schema` (OpenRPC, 32 methods; also `rpc.discover`). Used by the
Console: `server.status`, `terminal.list {all}`, `terminal.get {terminal}`,
`terminal.read {terminal, lines: 0}`, `events.subscribe` (snapshot
`{channel, seq, terminals}`, then `{"method":"event","params":{type, terminal,
seq, data}}` notifications: `created, lost, restarted, keep, finished, removed,
status, turn, title, labels, size, doc`, `heartbeat` every 15 s, `missed` +
fresh snapshot after falling behind). Errors: `{"error":{"code":-32000,
"message","data":{"kind","hint"}}}`; CLI exit codes 3 not_found, 7
needs_target, 9 blocked, 10 status_mismatch, 11 finished. There is **no**
method to set a terminal's status — only the program's OSC 7501 counts.

Degrade gracefully: hc socket missing/refused → try the legacy socket → else
"herdr offline"; `available` is true when either backend answers.

## Rollback (current generation, Heartbeat additions only)

```bash
rm ~/.config/herdr-core/templates/heartbeat-*.md     # the six Heartbeat templates
rm ~/.local/bin/hermes-hb                            # symlink to the Heartbeat repo wrapper
# Hermes status plugin (worker-a only): see HERMES_IN_HERDR.md §8
```

---

## Appendix — legacy `herdr` 0.9.5 (fallback only; C0.5 setup record)

Set up 2026-11-06 by the `herdr-setup` subagent (no sudo/pacman/systemd; Hermes
gateway untouched). Kept because the Console still falls back to it and the
integrations it installed are still on disk.

| Item | Value |
| --- | --- |
| Version / install | 0.9.5 (protocol 22) via `curl -fsSL https://herdr.dev/install.sh \| sh` into `~/.local/bin/herdr` (sha256 `14d9e8bc…9929d`); pacman `herdr 0.9.1-2` at `/usr/bin/herdr` is shadowed by PATH order |
| Config dir | `~/.config/herdr/` (`config.toml`, `session.json`, `herdr-server.log`, `herdr-client.log`) |
| Server | `herdr server` (headless, foreground); `herdr status server`; `herdr session list`; `herdr server stop` kills every pane. Started detached from the Hermes gateway with `HERMES_*`/`AI_AGENT` stripped (pid 120444 at the time; not a systemd unit, does not survive a reboot) |
| API socket | `~/.config/herdr/herdr.sock` (0600); named sessions `~/.config/herdr/sessions/<name>/herdr.sock`; resolution `--session` → `HERDR_SOCKET_PATH` → `HERDR_SESSION` → default; newline-delimited JSON `{"id","method","params"}` → `{"id","result"|"error"}`; panes get `HERDR_ENV=1`, `HERDR_SOCKET_PATH`, `HERDR_WORKSPACE_ID`, `HERDR_TAB_ID`, `HERDR_PANE_ID` |
| Schema dump | `docs/reference/herdr-api.schema.json` (protocol 22; regenerate with `herdr api schema --output …`) |
| Hermes skill | `~/.hermes/skills/devops/herdr/SKILL.md` (byte-identical to `herdr --skill`; installed with `--force` past a benign skills-guard flag on line 202); refuses to act unless `HERDR_ENV=1` |
| Integrations (`herdr integration status`) | claude v11 (`~/.claude/hooks/herdr-agent-state.sh` + `SessionStart` hook in `settings.json`), codex v10 (`~/.codex/herdr-agent-state.sh`, `hooks.json`, `[features] hooks = true`), hermes v5 (`~/.hermes/plugins/herdr-agent-state/` — reports the resumable session id via `pane.report_agent_session`, no status; inert in hc), antigravity-cli v4 (`~/.gemini/config/hooks/herdr-agent-state.sh`, `hooks.json`). All hook scripts exit 0 unless `HERDR_ENV=1` + `HERDR_SOCKET_PATH` + `HERDR_PANE_ID` are set. Backups `*.bak-20261106T225138Z-herdr` beside each file; `~/.hermes/config.yaml` unchanged (sha256 `7e5d12f8…195e`) |
| Smoke workspace | `w3` label `console` (pane `w3:p1`, this repo) left open; `scripts/herdr_socket_smoke.py` = raw socket round-trip (`ping → version=0.9.5 protocol=22`, `events.subscribe → subscription_started`, `pane.output_matched`) |

Legacy socket methods the Console fallback uses: `ping`, `session.snapshot`,
`workspace.list`, `tab.list`, `pane.list`, `agent.list` (AgentInfo: pane_id,
workspace_id, tab_id, agent, display_agent, name, agent_status
idle|working|blocked|done|unknown, cwd, revision, state_change_seq — no
timestamps), `pane.read {pane_id, source: visible|recent|recent_unwrapped|
detection, lines, strip_ansi}` (**`source` required**; text under
`result.read.text`), `pane.send_input`, `pane.send_keys`, `agent.prompt`
(`agent_blocked` error at an approval dialog), `pane.wait_for_output`,
`events.subscribe {subscriptions:[{type:"pane.agent_detected"},
{type:"pane.agent_status_changed", pane_id}]}` → ack `subscription_started`,
then `{"event","data"}` lines; `events_lost` error = resubscribe, then
`session.snapshot` and reconcile via authoritative reads. Lifecycle events
arrive snake_case (`pane_updated`), filtered subscription events dotted
(`pane.output_matched`); normalise with `event.replace(".", "_")`. If any
referenced pane does not exist the whole subscribe request is rejected.

CLI equivalents (JSON on stdout; server errors JSON on stderr, exit 1; syntax
errors exit 2): `herdr api snapshot`, `herdr workspace list`, `herdr tab list
--workspace w3`, `herdr pane list --workspace w3`, `herdr agent list`, `herdr
pane read <pane> --source recent-unwrapped --lines N`, `herdr pane run <pane>
"<cmd>"`, `herdr agent start <name> --kind <codex|claude|hermes|…> --pane
<pane>`, `herdr agent prompt <name> "…" --wait --timeout 120000`, `herdr agent
wait <name> --until blocked`. Ids (`w3`, `w3:t1`, `w3:p1`) are opaque and not
reused after close.

Legacy rollback:

```bash
herdr integration uninstall hermes claude codex antigravity-cli   # one per call; or restore the *.bak-20261106T225138Z-herdr files
rm -rf ~/.hermes/skills/devops/herdr          # or: hermes skills uninstall herdr
herdr server stop                              # kills every legacy pane process
rm ~/.local/bin/herdr                          # /usr/bin/herdr 0.9.1 (pacman) becomes active again
# optional: herdr workspace close w3           # the smoke-test workspace only
```

Nothing under `~/.config/herdr/` was created by that setup except the server's
runtime files (`herdr.sock`, logs); the config.toml predates it (2026-10-29).

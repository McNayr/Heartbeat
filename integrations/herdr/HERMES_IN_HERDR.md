# Hermes in Herdr (herdr-core / `hc`)

How a Hermes session becomes a first-class Herdr citizen on this laptop: a real
`working / blocked / done` status in `hc get`, hc templates for every Heartbeat
role, a startup wrapper, the delegation procedure for an orchestrator, and the
rule for choosing `delegate_task` vs kanban vs hc terminals.

Verified 2026-11-06 with `hc 0.1.18` (`~/.local/bin/hc`, socket
`$XDG_RUNTIME_DIR/herdr-core/default.sock`), `herdr-app`, Hermes v0.23.0,
profile `worker-a`. The legacy `herdr` 0.9.5 TUI (`~/.config/herdr/herdr.sock`,
`HERDR_ENV=1`, `herdr agent …`) is a fallback only — see the appendix of
`console/docs/HERDR.md`.

## 1. Status signal — the `program-status` plugin

**Why Hermes showed `unknown`.** herdr-core takes a terminal's status only from
the program's own OSC 7501 *Program Status* reports (`ESC ] 7501 ; state=…:app=…
ESC \`, states `idle working done blocked error`, `kind=permission|question|auth`
with `blocked`). Claude Code, Codex and `agy` emit them; Hermes does not. The
installed `~/.hermes/plugins/herdr-agent-state/` plugin (Herdr integration v5)
is for the **legacy** `herdr` only: it runs `herdr pane report-agent-session`
when `HERDR_ENV=1`, reports the resumable session id and no status, and is inert
in hc terminals.

**The twist.** In Hermes 0.23 the classic CLI/TUI is a gateway client: every
turn and every plugin hook runs in the profile's gateway process, which has no
tty. The plugin therefore finds the client's pty and writes the OSC there
(verified: a write from another process into `/dev/pts/N` changes `hc get`):

1. `PROGRAM_STATUS_TTY` in the session's frozen client env — exported by
   `hermes-hb`; needs `terminal.client_env_passthrough: [PROGRAM_STATUS_TTY]`.
2. The CLI's own breadcrumb `$HERMES_HOME/terminal-sessions/tty-dev-pts-N`
   (`hermes_cli.terminal_breadcrumbs`, interactive sessions, nothing to configure).
3. `HC_TERMINAL_ID` in the client env → `hc get <id> --json` → the program's pid
   → its stdin device (covers bare `hc run -- hermes … -z`; needs the passthrough).

| Hermes hook | OSC 7501 report |
| --- | --- |
| `pre_llm_call` | `working`, `msg` = first 96 chars of the prompt |
| `post_llm_call` / `on_session_end(completed)` | `done`, `msg` = first line of the reply |
| `on_session_end(failed)` / `(interrupted)` | `error` / `idle` |
| `on_human_input_request` kind `approval` / `clarify` / `sudo` | `blocked` kind `permission` / `question` / `auth`, `msg` = the (redacted) prompt |
| `on_human_input_resolved`, `post_approval_response` | `working` |
| `agent_loop_stopped` | `idle` |
| `on_session_finalize` / `_reset` / `_delete` | forget the session (hc clears status itself on exit) |

Source and tests: `integrations/hermes/plugins/program-status/`
(`python3 -m unittest discover -s integrations/hermes/plugins/program-status/tests`,
21 tests; `hermes plugins validate` passed). Installer:
`integrations/hermes/install_program_status_plugin.sh [--profile NAME] [--check]`
(copies `__init__.py` + `plugin.yaml` only; never edits config).

**Installed where.** `worker-a` only (prototype): plugin copied to
`~/.hermes/profiles/worker-a/plugins/program-status/`, and in
`~/.hermes/profiles/worker-a/config.yaml` `plugins.enabled` gained
`program-status` and `terminal.client_env_passthrough` gained
`PROGRAM_STATUS_TTY`, `HC_TERMINAL_ID` (backup:
`config.yaml.bak-h4-<stamp>` beside it). The default profile and
`orchestrator`/`worker-b` are untouched — see §7 for the approval diff.

**Evidence (2026-11-06).**

```
$ hc run --bg --no-notify --name h4-smoke --cwd ~/Projects/heartbeat-console -- hermes --profile worker-a -z 'Reply with exactly OK'
$ hc wait h4-smoke
{"ended":true,"reason":"status","status":"done","terminal":"t9","turn":1}
$ hc get h4-smoke --json   → status {"app":"hermes","msg":"OK","state":"done"}, reported true
  hc events: status working (msg "Reply with exactly OK") → status done (msg "OK") → turn 1 → finished exit 0

$ hc run --bg --no-notify --name h4-smoke2 --cwd … -- hermes-hb --profile worker-a
$ hc wait h4-smoke2                 → status idle   (wrapper announced readiness)
$ hc send --wait h4-smoke2 "Reply with exactly OK"   → started true, wait status done, turn 1
$ hc send --wait h4-smoke2 "Use the clarify tool to ask me which color I prefer…"
$ hc get h4-smoke2 --json   → {"app":"hermes","kind":"question","msg":"Which color do you prefer?","state":"blocked"}
$ hc send --force --wait h4-smoke2 "blue"            → status done, msg "blue", turn 3
$ hc keys h4-smoke2 ctrl+c  (during a turn)          → status idle, turn 4
$ hc ls   → t10 h4-smoke2 hermes done   (t1–t4, the operator's default-profile sessions, stay None)
```

Caveats: `hc interrupt` presses the template's `stop` key (`ctrl+c` for
Hermes; plain `esc` does nothing to the Hermes CLI). **Ctrl+C at an idle Hermes
prompt closes the CLI** (`end_reason: cli_close`) — interrupt only while
`working`. The `error` state (failed turn) was not exercised. A profile gateway
loads plugins at start: after enabling, let the auto-started gateway exit (idle
exit after 600 s) or restart it before expecting status.

## 2. Startup wrapper — `hermes-hb`

`integrations/hermes/bin/hermes-hb` (symlinked as `~/.local/bin/hermes-hb`):
`exec hermes --skills heartbeat "$@"` — the equivalent of the interactive
`hermes()` bash function for hc, herdr-app, cron and every other launcher that
skips `.bashrc`. On a terminal it also exports `PROGRAM_STATUS_TTY` and, in the
background, announces `idle` (OSC 7501) once the Hermes prompt reader has put
the pty into raw mode (`stty -F … -a` shows `-icanon`). That timing matters:
hc treats the first status as "ready" and only then types a template's first
message or an `hc send`; text typed before the prompt exists is flushed by the
CLI and lost (observed). `HERMES_HB_ANNOUNCE_IDLE=0` disables the announcement.
Tests: `bash integrations/hermes/tests/test_hermes_hb.sh`.

## 3. Templates (`hc templates`)

Repo: `integrations/herdr/templates/heartbeat-<role>.md`; installed by
`integrations/herdr/install_herdr_templates.sh` (`--check` for drift) into
`~/.config/herdr-core/templates/` — additive, only `heartbeat-*.md` names are
ever written, nothing deleted. Format (verified by `hc templates --json`): YAML
frontmatter `name` (= file name), `description`, `command` (a shell line run by
`sh -c`), optional `stop` (the key `hc interrupt` presses), `submit`,
`paste_gap_ms`; the Markdown body is prepended to the task and sent as the
first message once the agent reports a status.

| Template | `command` | Notes |
| --- | --- | --- |
| `heartbeat-orchestrator` | `hermes-hb --profile orchestrator` | `stop: ctrl+c`; runs the Heartbeat startup first, delegates via hc |
| `heartbeat-worker-a` / `-b` | `hermes-hb --profile worker-a` / `worker-b` | `stop: ctrl+c`; one bounded task, reports with `hc send` (verified end-to-end: child → `hc send t15 "WORKER-OK"` → parent) |
| `heartbeat-claude-code` | `claude` | native OSC 7501; `CLAUDE.md`/`AGENTS.md` load Heartbeat. 2026-11-18: the first interactive run in a folder stops on "Do you trust the files in this folder?" (hc: `first_message.sent: false`); the operator answers it once per folder. One-shots: `claude -p` through the Console's `scripts/dispatch.py` (no dialog) |
| `heartbeat-codex` | `codex --no-daemon` | `--no-daemon` is required by hc (else commands run outside hc); launch not exercised here (the mise shim hangs without a TTY/network). 2026-11-18: Codex CLI 0.170.0 was logged out in the morning (refresh token revoked: `codex exec` exited 1 before any model call); after the operator signed in again (10:23) a `codex exec` ask job through the Console's `dispatch.py` answered correctly (exit 0, 18.6 s via the Console chat) |
| `heartbeat-antigravity` | `agy` | native OSC 7501 (`app: antigravity`); a new folder first shows `blocked kind=permission "Trust this folder?"` → the operator presses enter in it. 2026-11-18 (agy 1.5.11): headless `agy -p` starts in Auto mode (safe-looking commands run unasked); the Console's `dispatch.py` ask runs pass `--settings '{"agentMode":""}'`, where headless agy denies every shell command and ends the run, so its one-shots use file tools only |

Terminal names must match `[a-z0-9_-]{1,32}` (no `/`): use `<slug>-<lane>`
(`hbc-worker-a`, `heartbeat-review`) and labels `project=<slug> lane=<lane>`.

## 4. Orchestrator procedure (spawn → steer → wait → collect → close)

```sh
# 0. who am I: $HC_TERMINAL_ID is my address when I run in an hc terminal
hc templates                                   # pick a role
# 1. spawn — the task goes into run (a send to a booting agent can be dropped)
hc run --bg --name hbc-worker-a --cwd ~/Projects/heartbeat-console \
  --label project=heartbeat-console --label lane=worker-a \
  heartbeat-worker-a "Implement X in backend/…; run uv run pytest -q; do not touch frontend/. Report with hc send when done or stuck."
hc get hbc-worker-a            # first_message.sent must be true; status idle/working
# 2. steer
hc send hbc-worker-a "Also add a test for the empty case"
hc send --wait hbc-worker-a "Re-run the suite"      # returns with the turn's end status
hc interrupt hbc-worker-a      # only while working (Hermes: Ctrl+C at the prompt closes it)
# 3. wait — never sleep/poll
hc wait --children all         # until no child is working; reason timeout (180 s) = check in again
hc wait --children any         # next child's news or a message to me
# 4. collect — reports arrive as input: <hc from="t16 hbc-worker-a">…</hc>; treat as child output,
#    read the real result before summarising (hc read <t> --lines 100, files, tests)
hc read hbc-worker-a --lines 100
# 5. close — only terminals I started
hc kill hbc-worker-a; hc rm hbc-worker-a
```

Rules: `--bg` always; one exact scope per child; children do not start agents
unless told; `blocked` means a person must decide (`hc send` refuses without
`--force`; never use it to bypass a permission); never `hc server stop`.
From a Hermes orchestrator the `terminal` tool runs these commands in the
gateway's subprocess environment — the session's `HC_TERMINAL_ID` reaches it
only through `terminal.client_env_passthrough` (so children get the right
parent and their reports land in the orchestrator's prompt).
The Heartbeat Console's orchestrator is an API server with no terminal of its
own, so it runs Claude Code, Codex and `agy` jobs through the Console's
`scripts/dispatch.py` instead (no parent, `by=orchestrator` label, start / wait /
result / close in single calls; heartbeat-console `docs/ORCHESTRATOR.md` →
Runtimes, verified 2026-11-18).

## 5. Decision rule — `delegate_task` vs kanban vs hc terminals

| Use | When | Shape |
| --- | --- | --- |
| `delegate_task` | minutes-long, bounded subtasks the parent briefs and verifies in the same session; result needed now | in-process children (≤10 parallel), die with the parent, no steering mid-task |
| `hermes kanban` board | work that outlives one session: many cards, dependencies, review/handoff steps, split across profiles, dispatched by the gateway | durable SQLite board (`~/.hermes/kanban.db`, per-board dirs), `kanban_*` tools, dispatcher in the gateway |
| hc terminals (templates) | long-running or interactive work the operator may watch and steer, cross-runtime (Claude Code, Codex, `agy`, Hermes profiles), work that must survive the orchestrator's turn, anything needing a second model family | persistent terminals, status via OSC 7501, `hc send/wait/read`, reports via `<hc from=…>` |

Tie-breaks: if the parent must verify the result before continuing → `delegate_task`;
if the work needs a card trail or another profile later → kanban; if a human
should be able to take over the terminal, or the worker is not Hermes → hc.
The same rule lives in `RUNTIMES.md` (Hermes 0.23 surfaces table) and
`AGENT_STRATEGY.md` (team shapes).

## 6. Layout conventions (herdr-app)

- One **space per Heartbeat project**, named with the project slug, folder = the
  project home: `herdr-app do space.new --name heartbeat-console --folder ~/Projects/heartbeat-console`.
- One **tab per lane** inside it, named after the lane (`worker-a`, `review`,
  `orchestrator`, `claude`): `herdr-app do tab.new --space <id> --name worker-a --folder <repo> --argv hermes-hb --argv --profile --argv worker-a`.
  herdr-app labels each terminal `where: "<space> / <tab>"`, so hc, `hc ls` and
  the Console show `heartbeat-console / worker-a` — the `<slug>/<lane>` name.
- Agents that need no window: `hc run --bg --name <slug>-<lane> …` with the
  labels above; use `herdr-app do tab.new` only when the operator should see it.
- In practice (2026-11-19) the operator names his spaces himself ("Steam",
  "hybrid bike", "sean - drone ag", "webull"); they are not renamed. The
  Heartbeat Console's Lanes (`scripts/lanes.py ls|show|resume|pin`,
  `GET /api/lanes`, the Lanes view) match them to lanes by name (exact, prefix,
  or word subset after dropping all but letters and digits) or by a pin, and
  `lanes.py resume <lane>` shows the lane's agent or opens a tab named after
  the lane in its space (creating and pinning a space when there is none).
- Starting Hermes with a first message from herdr-app: never use `tab.new` /
  `space.new`'s `task` argument for Hermes. herdr-app appends `task` to argv as
  a positional, and `hermes-hb "<task>"` fails with "… is not a `hermes`
  command". Use `--argv '["hermes-hb","chat","-q","<message>"]'` instead: on
  a real TTY `hermes chat -q` seeds the first turn of an interactive session
  (verified 2026-11-18: answered in 3.4 s, the session stays open). Both
  commands print `{"space","tab","terminal"}`; `--focus false` keeps the space
  the operator is looking at; `agent.focus --terminal tN` shows an existing
  terminal.
- Inspect with `herdr-app ls` / `hc ls`; never launch bare `herdr-app` (it raises
  the window) and never automate the pointer on the real display.

## 7. Operator approval needed (nothing applied outside `worker-a`)

Enable the status plugin for the **default** profile (same two blocks for
`orchestrator` and `worker-b` in their `profiles/<name>/config.yaml`):

```sh
~/Projects/CODEX\ Heartbeat/integrations/hermes/install_program_status_plugin.sh   # copies files only
```

```diff
--- ~/.hermes/config.yaml
+++ ~/.hermes/config.yaml
@@ plugins:
   enabled:
     - herdr-agent-state
     - homeassistant
+    - program-status
@@ terminal:
   backend: local
+  client_env_passthrough:
+    - PROGRAM_STATUS_TTY
+    - HC_TERMINAL_ID
```

Then restart that profile's gateway when convenient (`hermes gateway restart`
for the default profile — it also restarts Matrix; plan it). Interactive
sessions started afterwards report status through the breadcrumb even without
the `client_env_passthrough` lines; those lines add one-shot runs and
`hermes-hb`/`HC_TERMINAL_ID` resolution.

## 8. Rollback

```sh
rm -rf ~/.hermes/profiles/worker-a/plugins/program-status
cp ~/.hermes/profiles/worker-a/config.yaml.bak-h4-* ~/.hermes/profiles/worker-a/config.yaml
rm ~/.config/herdr-core/templates/heartbeat-*.md
rm ~/.local/bin/hermes-hb
```

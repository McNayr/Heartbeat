---
name: local-agent-stores
description: Use when reading Hermes/Claude/Codex/Herdr stores read-only.
version: 1.4.0
metadata:
  hermes:
    tags: [hermes, claude-code, codex, herdr, sqlite, jsonl, read-only]
---

# Local agent stores (read-only)

Verified on this laptop 2026-11-06 while building the Heartbeat Console backend
(`$HEARTBEAT_HOME/console/backend/heartbeat_console/sources/`).
Reference implementation + fixtures live there; reuse them instead of re-deriving.

## Rules
- Open SQLite read-only with `sqlite3.connect(Path(path).expanduser().resolve().as_uri() + "?mode=ro", uri=True)`:
  `as_uri()` percent-encodes spaces, `?`, `#` and `%`, which a hand-built `f"file:{path}"` URI mangles. Catch
  `sqlite3.Error` (missing file, table or column) and report it in one line. Never write under
  `~/.hermes`, `~/.claude`, `~/.codex`.
- Plain `?mode=ro` still writes a WAL database's `-shm` (readers take read marks there and rebuild a stale
  index), and can create `-wal`/`-shm` when none exist. For a store you must leave byte-identical (another
  app's live DB), open `?mode=ro&immutable=1` when no `-wal` file exists and `?mode=ro&readonly_shm=1` when
  one does (unix VFS URI flag); prove it by comparing size, mtime_ns and sha256 of the db, `-wal` and `-shm`
  before and after (Console `sources/antigravity.py` and its tests, 2026-11-18).
- Never `SELECT *` from `state_meta` (multi-MB JSON blobs) — select named columns.
- Treat every JSONL line as untrusted: `json.loads` per line, skip failures.
- `/proc` is enough to find `claude`/`codex` processes (comm, argv[1] basename, `cwd` link).

## Hermes (`~/.hermes`)
- `state.db` `sessions`: `id, source(cli|local|matrix|cron|acp|oneshot|subagent), model,
  profile_name, started_at REAL, ended_at, end_reason(agent_close|session_reset|...),
  parent_session_id (subagent → spawning lane), message_count, cwd, git_repo_root (match a lane to its repo by either), title, last_activity_at
  (NULL for most rows), hidden, archived`. Activity fallback: `MAX(messages.timestamp)`.
  `messages`: `session_id, role(user|assistant|tool|session_meta), content, tool_calls, tool_name, timestamp`.
- Live lanes from a shell, read-only: `sqlite3 -readonly ~/.hermes/state.db "select substr(id,1,24) id, title, source, datetime(started_at,'unixepoch','localtime') started from sessions where ended_at is null order by started_at desc limit 12"`.
  `title` like `Open heartbeat #N` is a Herdr lane; open `subagent` rows show what that lane is doing now.
- Logs: `~/.hermes/logs/agent.log` rotates by **size** (~5 MB → `agent.log.1..N`), not by day, so the live
  file may hold minutes and today's sessions sit in `.1`; read every file and order the lines by their
  timestamp (file and argument order are not time order). Line shapes (ids look like `local-<hex>` or
  `YYYYMMDD_HHMMSS_<hex>`): `YYYY-MM-DD HH:MM:SS,mmm INFO [<session-id>] agent.conversation_loop: API call
  #N: model=… provider=… in=… out=… total=… latency=…s [cache=a/b (p%) write=w id=…]`; each user turn
  opens with `agent.turn_context: conversation turn: session=… history=N msg='…'` (`history=0` = the
  session's first turn; `msg` = the start of that turn's user message) and closes with `Turn ended: …
  api_calls=N/<max>`, the turn's own call count.
- Take turn boundaries from those markers, never from `API call #N`: the counter lives on the agent
  object, so an interactive pane keeps counting across its user turns and restarts at `#1` only when a new
  agent is built (a background review fork, a resumed session, a session idle for days). Taking each `#1`
  as a new turn runs a pane's turn 1 on through its later turns and inflates the startup tens of times
  while the numbers still look plausible. Calls after a `Turn ended:` line and before the next marker are
  background work (review forks, see Turn latency below): keep them out of the turn. Decide completeness
  per session, never per line: turn 1 is in view exactly when its `history=0` marker is inside the window.
  Logs older than the markers fall back to: first visible call is `#1`, no line before the window, and
  `sessions.started_at` not before the oldest log line (window and rotation cuts otherwise pass a later
  turn off as the startup). Exclude partial sessions from first-turn stats.
- Startup cost: turn 1's first call runs before any tool call, so its `in=` is pure floor (system prompt
  + first message: roughly 17-20K for single-turn subagent/cron prompts, 38-40K for an interactive pane)
  and holds none of the startup reads. Measure a startup's reads as turn-1 growth per session (`in=` at
  the last call of turn 1 minus `in=` at its first) and report the floor apart. Never subtract a floor
  taken from other sessions: subagent/cron prompts are leaner than a pane's own, so the difference is
  prompt, not reads. Ready-made: `python -m hermes_bag.cli metrics --startup --since-hours 24 --format
  markdown` (M1 = that growth, floor beside it); trust its pane rows only when
  `hermes_bag/context_metrics.py` defines `TURN_RE` (marker-bounded turns). `--title-like` finds only
  fixed titles (`Open heartbeat #N`); select sessions with generated titles (a `resume <project>` start)
  by the `history=0` marker's `msg` or their first `user` row in `messages`.
- Current session: `$HERMES_SESSION_ID` in the terminal env is its full id (= `sessions.id` = the agent.log
  `[...]` tag).
- Facts lost to context compaction: before writing them into docs, re-read their tool output read-only with
  `select content from messages where session_id=? and role='tool' and content like '%<anchor>%'`
  (session id from `$HERMES_SESSION_ID`). Print about 150 characters around each hit, never whole rows,
  because tool output can hold personal data. The full output of a finished `terminal(background=true)`
  command is still available from `process_manage` action `log`.
- A past `delegate_task` call's full text, to reuse its goal and context as the next dispatch's template or to
  check what a child was told: the live log `~/.hermes/cache/delegation/live/<id>/task-0.log` cuts the
  context short (`…(+N chars)`), and neither that folder's `manifest.json` nor `state.db`'s
  `async_delegations.task_json` holds the context (goal only). Read the dispatching assistant row's
  `tool_calls` instead: `select id, tool_calls from messages where tool_calls like '%delegate_task%' and
  tool_calls like '%<a phrase from its goal or a path it named>%' order by id limit 1`, `json.loads` it, and
  parse each call's `function.arguments`, itself a JSON string, whose `tasks[i]` holds `goal` and `context`.
  Print only those fields.
- Turn latency: within a turn (one `user` row to the next) a gap ending in an `assistant` row is model time
  and one ending in a `tool` row is tool time; join agent.log calls by time window for tokens, latency and
  cache %. Calls under the session id outside every turn window are background work such as review forks
  (memory/skill nudges, numbered from `#1` again, `in=` near the full history); reviews can write skills
  and memories without leaving `skill_manage` calls in the parent session's `messages` rows, so a
  `tool_calls like '%skill_manage%'` search misses them: match an unexpected skill-file mtime against the
  fork's agent.log call times instead. Script:
  `python3 ~/.hermes/skills/software-development/local-agent-stores/scripts/turn_stats.py`
  (no args = current session; `--session <id-prefix>`; `--title-like 'Open heartbeat%' --days N` = turn-1
  table across sessions). Opening turns are usually almost all model time, not tool time.
- A/B a prompt or skill change with a one-shot run:
  `s=$EPOCHREALTIME; command hermes --skills <skill> chat -Q -q '<prompt>' > out.txt; e=$EPOCHREALTIME`.
  The output ends with `session_id: <id>`; `grep -F "[<id>]" ~/.hermes/logs/agent.log | grep -E 'API call #|tool [a-z_]+ completed'`
  then lists each call's tokens, latency and cache % and each tool's duration. `command` skips shell-function
  wrappers that add flags. Leave `--source` unset (`--source smoke` failed agent init with `invalid_params`
  before any model call). Report call and batch counts as well as seconds: at high reasoning effort the final
  reply call alone can take over a minute.
- Date a config change from the `~/.hermes/config.yaml.bak-*` snapshots (grep the key in each).
- Kanban: `default` board = `~/.hermes/kanban.db`; others `~/.hermes/kanban/boards/<slug>/kanban.db`
  + `board.json` (`name`, `archived`). Tables `tasks` (status, assignee, priority, created/started/
  completed_at INTEGER, last_heartbeat_at, result, body, workspace_path, project_id) and
  `task_links(parent_id, child_id)`. No `boards` table.
- Runtime: `gateway_state.json`, `gateway.pid`, `gateway.lock`, `cron/jobs.json`, `processes.json`, `spawn-ledger.json`
  (per home: `~/.hermes` or `profiles/<p>`). `gateway.lock` is JSON `{pid, kind: "hermes-gateway", argv,
  start_time, hermes_home}` and, like the last pid and platform states in `gateway_state.json`, survives a
  clean stop: a gateway is live only when `/proc/<pid>/stat` exists and its starttime equals `start_time`
  (`sed -E 's/^.*\) //' /proc/<pid>/stat | awk '{print $20}'`). The process is a python `-I -c` bootstrap and
  the recorded argv omits `-p <profile>`, so `pgrep -f` cannot tell profiles' gateways apart; a profile's API
  server answers `http://127.0.0.1:<API_SERVER_PORT>/health` (port from the profile `.env`).

## Claude Code (`~/.claude`)
- `projects/<encoded-cwd>/<session>.jsonl` (encoded: `/home/x` → `-home-x`). Only `type: user|assistant`
  lines matter (`timestamp` ISO Z, `cwd`, `sessionId`, `isMeta`, `message.content` = string or blocks
  `text|tool_use|tool_result|thinking`). Noise types: mode, attachment, api-request*, file-history-*.
  Sibling dirs `<session>/tool-results/` are not sessions.
- `history.jsonl`: `{display, timestamp(ms), project, sessionId}` — best first-prompt fallback.

## Sign-in state (presence and status only)
- Claude Code: `claude auth status` prints JSON (`loggedIn`, `authMethod`, `configDirectory`,
  `loginExpiresAt`). A present `~/.claude/.credentials.json` does not mean signed in. The TUI starts
  signed out without stopping and shows only `Not logged in · run /login` at its top right, so the user
  can believe he is signed in: read his pane (`hc read --lines 0 <t>`, `herdr-app` skill) and quote that
  line. At `/login` he picks his Claude subscription; "API usage billing" charges per token.
- Hermes keeps its own Anthropic sign-in, so Hermes works while Claude Code is signed out.
  `agent/anthropic_credentials.py` resolves `ANTHROPIC_TOKEN`/`CLAUDE_CODE_OAUTH_TOKEN`, then
  `ANTHROPIC_API_KEY`, then Hermes OAuth grants in `auth.json` `credential_pool.anthropic`
  (`source: manual:hermes_pkce`), then Claude Code's credentials file as a borrowed fallback. Print pool
  entries' `source`, `last_status` and `expires_at_ms`, with token values reduced to their length.
- The config dir can be an Omarchy agent account's home instead of `~/.claude`: `claude auth status`
  names it (`configDirectory`), and `omarchy-agent-account-home claude` prints the active account's home
  (empty: the default dir). Dispatcher details: `local-system-resources`, "Find what actually runs".

## Codex (`~/.codex`)
- `sessions/YYYY/MM/DD/rollout-<ts>-<id>.jsonl`: line 0 `session_meta` (payload id, cwd, model_provider);
  `turn_context.payload.model` holds the model; `response_item` payload types `message`
  (role user|assistant|developer, content blocks `input_text|output_text`), `function_call`,
  `custom_tool_call`, `*_output`, `reasoning`; `event_msg` types `user_message`, `agent_message`,
  `task_started/complete`. Skip user texts starting with `<environment_context>`.
- `session_index.jsonl`: `{id, thread_name, updated_at}`.

## Antigravity CLI and Gemini CLI (`~/.gemini`)
- `antigravity-cli/conversation_summaries.db` (SQLite in WAL mode, written by a running `agy`; open it
  `?mode=ro&immutable=1` or `?mode=ro&readonly_shm=1` per the Rules: plain `?mode=ro` rewrote its `-shm`): table `conversation_summaries(conversation_id PK, title, preview, step_count,
  last_modified_time, workspace_uris, status, source, project_id, agent_name, parent_conversation_id,
  nesting_depth, killed, last_user_input_time, app_data_dir, raw_summary BLOB, group_id, ...)`, enough for a
  sessions list. Its `conversations_fts*` tables (FTS5) hold the full `user_body`/`agent_body` text: never
  select those columns into output.
- `antigravity-cli/conversations/<uuid>.db`: `steps(idx, step_type, status, metadata, step_payload, ...)`,
  `gen_metadata(idx, data, size)`, `trajectory_meta`: protobuf blobs with no plain token counts, so count
  sessions and steps instead of decoding them.
- `antigravity-cli/history.jsonl`: `{display, timestamp, workspace}`; `display` is the prompt text.
- Gemini CLI: `tmp/<project>/chats/`, `tmp/<project>/logs.json`, `history/<project>/.project_root`.

## Herdr socket API (0.9.5, protocol 22)
- Socket: `HERDR_SOCKET_PATH` → `HERDR_SESSION` (`~/.config/herdr/sessions/<name>/herdr.sock`) →
  `~/.config/herdr/herdr.sock`. Newline-delimited JSON: `{"id","method","params"}` →
  `{"id","result":{"type":...}}` or `{"id","error":{"code","message"}}`.
- Useful methods: `ping`, `session.snapshot`, `workspace.list`, `tab.list`, `pane.list`, `agent.list`
  (AgentInfo: pane_id, workspace_id, tab_id, agent, display_agent, name, agent_status
  idle|working|blocked|done|unknown, cwd, revision, state_change_seq — no timestamps),
  `pane.read {pane_id, source: visible|recent|recent_unwrapped|detection, lines, strip_ansi}`,
  `events.subscribe {subscriptions:[{type:"pane.agent_detected"}, {type:"pane.agent_status_changed", pane_id}]}`
  → ack `subscription_started`, then pushed `{"event","data"}` lines; `events_lost` error = resubscribe.
- `herdr api schema --json` dumps the full JSON schema; CLI `herdr agent list` has no `--json` flag.
- AF_UNIX paths max ~107 bytes: in tests bind/connect relative to a short cwd (`monkeypatch.chdir`).

## Token usage / cost (verified 2026-11-06, Console `sources/usage.py`)
- Hermes `state.db` `session_model_usage` (PK session_id, model, billing_provider, billing_base_url,
  billing_mode, task): cumulative counters per session×model×task — `api_call_count, input/output/
  cache_read/cache_write/reasoning_tokens, estimated_cost_usd, actual_cost_usd, cost_status
  (estimated|included|unknown|NULL), cost_source, first_seen, last_seen` (epoch floats, no per-call
  timestamps). `hermes insights` sums stored `estimated_cost_usd`; treat `cost_status='unknown'` as no cost
  (one custom-provider row carries a bogus $91k). `tokens_total` = in+out+cache_read+cache_write (reasoning
  excluded), same as insights; `reasoning_tokens` stays 0 for Anthropic rows (thinking is counted in
  `output_tokens`). Insights windows are rolling `sessions.started_at >= now-N·86400`.
- Claude Code `assistant` lines carry `message.model` + `message.usage {input_tokens,
  cache_creation_input_tokens, cache_read_input_tokens, output_tokens, output_tokens_details.thinking_tokens}`;
  streamed messages repeat the **same `message.id` with identical usage** on several lines → count once per
  id. `<synthetic>` zero-usage lines exist. Subagent transcripts live at `<session>/subagents/agent-*.jsonl`
  (same `sessionId`). No pricing in the store.
- Codex `event_msg` `token_count` → `info.total_token_usage {input_tokens, cached_input_tokens,
  cache_write_input_tokens, output_tokens, reasoning_output_tokens, total_tokens}` is **cumulative per
  session** (take the last, never sum); `input_tokens` includes the cached tokens (`total = input + output`);
  `info` can be null; the same event carries `rate_limits {primary: 5h, secondary: weekly, used_percent,
  resets_at epoch, plan_type}`. Pre-filter lines on `"token_count"`/`"turn_context"`/`"session_meta"`
  before `json.loads` — the store is ~700 MB of tool output.
- Rate limits: `cd $HEARTBEAT_HOME/hermes-bag && python -m hermes_bag.cli usage --format json`
  (Anthropic via `hermes usage`, ~1.6 s, `windows[{name: weekly, used_percent, resets_at ISO}]`,
  `decision.band`) and `--runtime codex` (from the newest local rollout, often `stale: true`, `resets_at`
  epoch ints). Shell out with a timeout and tolerate failure.

## hermes-bag packet and checkpoints
`cd $HEARTBEAT_HOME/hermes-bag && python -m hermes_bag.cli packet --workspace <ws> --format json`
(stdlib only). Projects carry `name` (slug), `title`, `display_name`, `source_file`, `mission`,
`current_summary`, `current_state`, `resume_from`, `next_moves`; `mode` only if `--mode` given.
Its registry regex cannot rank brief filenames containing spaces.
- Checkpoints: `$HEARTBEAT_HOME/hermes-bag/SESSION_CONTEXT_CHECKPOINT.md` is a lane index
  (`## Lanes (newest first)`, one bullet per lane with created/active task/next step/file); full
  handoffs are `checkpoints/<lane>.md` with header lines `Created: \`<ISO Z>\``, `Lane: \`<slug>\``
  then `## Active Task`, `## Completed`, `## Modified Files`, `## Verification`, `## Blockers`,
  `## Next Files To Open`, `## Next Step`, then `## Recite` (task / next / open-TODO echo). Parse with
  `hermes_bag.checkpoint.list_lanes(target)` / `read_lane_entry(path)` / `read_recite(path)`; both files are
  git-ignored runtime state.
- Generated from those lane files (stdlib, read-only): `handoff --target <repo> --lane <lane> --for
  new|subagent|codex` (≤10 KB brief; `--for new` adds the newest `local` session id for the repo from
  `state.db` plus `session_search` anchors), `compact-block --target <repo> --lane <lane> [--format focus]`
  (compaction contract), `checkpoint --failed MSG` (prepends to the `--target` repo's `docs/FAILURES.md`; point `--target` at a
  slice worktree to land the entry with that slice; format
  `- \`<when>\` [<lane>] <message> (xN, first \`<first>\`)`, cap 50), `index --workspace <ws> --manifest`
  (one line per doc with a when-to-open hint), `packet --project <p> --budget` (est. tokens = ceil(bytes/4)
  against the mode limit).
- Codex-era commands moved under `python -m hermes_bag.cli legacy {rate-events,cron-diagnostics,usage-gate}`.

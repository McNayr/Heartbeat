# Backend (`backend/`, package `heartbeat_console`)

Python 3.14 FastAPI service that implements `docs/API_CONTRACT.md`. It is strictly read-only
over every store it touches: SQLite is opened with `file:…?mode=ro` URIs, JSON/JSONL/Markdown
files are only read, `git` and `hermes_bag` are run as read-only subprocesses, and Herdr is
queried over its local socket with list/read methods only. It binds `127.0.0.1` only.

## Layout

```
backend/
  pyproject.toml              uv project; deps fastapi, uvicorn[standard], pydantic, sse-starlette
  heartbeat_console/
    app.py                    create_app() + module-level `app`; all routes; static mount last
    config.py                 Settings (env-driven paths/knobs), Settings.from_env()
    cache.py                  TTLCache (5 s default) in front of portfolio/agents/board/health
    filecache.py              FileParseCache: per-file (mtime, size) memo for big JSONL transcripts
    events.py                 EventHub (SSE fan-out + poll ticker) and HerdrListener thread
    orchestrator.py           OrchestratorBridge protocol, NullBridge, load_bridge()
    procs.py                  process lister from /proc, else ps + lsof (claude / codex "running" heuristic)
    mac_caller.py             who is calling, from lsof + ps where there is no /proc (not run on a Mac)
    unixtools.py              finds and runs ps and lsof
    util.py                   time/iso helpers, tolerant readers (iter_jsonl), bounded `run`
    sources/
      registry.py             Sources dataclass + build_sources(settings)
      heartbeat.py            portfolio: hermes-bag packet + PROJECTS/AUTONOMY/briefs/handoff/git
      herdr.py                HerdrClient (socket) + HerdrSource (agents, pane output, events)
      hermes.py               state.db sessions, kanban boards, gateway/cron/processes/ledger
      claude_code.py          ~/.claude/projects/**.jsonl + history.jsonl
      codex.py                ~/.codex/sessions/**/rollout-*.jsonl
      usage.py                GET /api/usage: tokens/cost per model·day·source·profile + hermes-bag rate limits
  tests/                      pytest; fixtures under tests/fixtures (see below)
```

## Run

```bash
scripts/dev.sh                                  # from the repo root → http://127.0.0.1:8787
cd backend && uv run pytest -q                  # tests (135 as of 2026-11-06 night)
uv run --project backend pytest -q backend/tests   # same, from the repo root (verification ladder)
cd backend && uv run uvicorn heartbeat_console.app:app --host 127.0.0.1 --port 8787
curl -s http://127.0.0.1:8787/api/health
curl -s -N 'http://127.0.0.1:8787/api/events?max_events=2'   # SSE sample (max_events is a debug aid)
```

`scripts/dev.sh` serves `frontend/dist` at `/` (SPA fallback, `/assets` static) when
`frontend/dist/index.html` exists; otherwise `/` returns a small JSON pointer to `/api/health`.
API routes always win over static files. OpenAPI schema: `/api/openapi.json` (the `/api/docs` and `/redoc` pages are off).

### Tests in parallel (`scripts/parallel_tests.py`)

```bash
uv run --project backend python scripts/parallel_tests.py        # from the repo root
```

Options: `-j N` (processes at once), `--memory-gb G` (what the default `-j` must fit, 6), `--timeout S` (per file,
600), `--serial FILE` (also run this file alone; relative to `backend/`). Stdlib only, no pytest plugin to install.

One process first collects the whole suite, as a serial run does. Then each test file runs in a pytest process of its
own, with its own `TMPDIR` and `tmp_path`. The default `-j` is half of the threads, at most what fits the memory cap
at an estimated 640 MiB per process and 1 GiB spare: 8 on a 16-thread laptop. The cap sizes `-j`; it is not enforced.

**A pass** means every file reported exactly the tests the serial collection found in it, and none failed. A process
that dies, times out, collects nothing or exits non-zero fails the run and is listed as `NOT REPORTED`. The last line
has the shape of pytest's own and counts as pytest does, so its passed, failed and skipped are a serial run's; its
`errors` adds the files that did not report to pytest's errors. Warnings and deselected tests are not counted. The
`TOTAL:` line above it gives each test one outcome: an error in a fixture is failed there, xfail skipped. Exit codes: 0
passed, 1 not passed, 2 usage, 130 interrupted. `-o NAME=VALUE` passes a pytest ini option to every process.

**Files that run alone**, after the others (`SERIAL` in the script):

| File | Why |
|---|---|
| `tests/test_sandbox_checks_script.py` | Starts real sandboxes, each allowed half of the machine's memory, and checks how fast runaway ones are stopped |
| `tests/test_voice_roundtrip.py` | The speech model uses every core and much memory, and the first run downloads it into a shared cache |

This list comes from reading the tests. Some others assert time limits (`test_chat_approval.py` allows 1.2 s,
`test_chat_stream.py` 2 s, `test_api.py` and `test_chat_runs_api.py` 4 s, `test_vault.py` 5 s). If one fails only
under load, add it to `SERIAL`.

**Stopping.** Ctrl-C, SIGTERM and SIGHUP (unless ignored, as under `nohup`) stop every test process group before the
runner exits. SIGKILL cannot be handled: each pytest process is then ended by `SIGALRM`, `--timeout` plus 30 s after
it started. Not covered: processes a test started in a session of their own, and after a SIGKILL any process a test
started. In the sandbox, bwrap's process namespace and `--die-with-parent` end those too.

**Failing files.** The last 40 lines of each one's log are printed when it finishes, and again before the totals.
`sandbox_checks.py` keeps only the last 40 lines of all output, so there the last of these tails is cut short and
earlier ones may be lost.

**Temporary folders** are under `$TMPDIR/pt-<uid>/`. The newest 5 run folders (`run-*/`, the logs) are kept; the
start of a run removes older ones that are over an hour old. pytest keeps the last three of its folders for each
file. What a test writes straight into `TMPDIR` stays in that file's folder, which the next run uses again and two
runs at once share.

**In `sandbox_checks.py`** the backend check runs this way, and so does `merge_gate.py`'s, which takes its command from
the same functions. How to run the serial one and compare: `docs/SANDBOX_CHECKS.md`, "Parallel and serial backend
tests".

- The runner that judges a branch is the main checkout's copy, never the branch's own: a branch could edit its copy to
  print a pass. It is bound read-only into the sandbox and run with `-I`, which keeps a branch's `backend/json.py` out of
  the judging process. The pytest processes still get `PYTHONPATH`.
- `--memory-gb 3` sizes `-j` to pytest's 3 GiB limit: at most 3 processes. The limit itself is the sandbox's scope.
- Main's copy is the working file. `script.main_copy` is true only when it is as committed.
- `SERIAL` is main's list: a branch's addition to it counts only once merged.

### Restarting the Console

**Agents restart the service only this way**, never with `systemctl --user restart heartbeat-console`:

```bash
python3 scripts/console_restart.py --when-idle --detach
```

It waits (default 900 s, `--timeout`) until no chat turn is running, then restarts. `--detach` runs the wait in its
own transient systemd unit and returns at once. An agent answering in a Console chat is itself an active turn, so
without `--detach` it would wait for itself until the timeout. On a timeout nothing is restarted; `journalctl --user`
has the message.

A restart that happens anyway loses no turn: runs and their events are saved (one JSONL file per run in
`HEARTBEAT_CONSOLE_CHAT_RUNS_DIR`, with the hub's 2 h / newest 100 retention). At startup the Console reloads them and
follows the active ones again on the gateway; one that finished meanwhile gets its reply, and one the gateway no
longer knows ends `lost`. Only one Console uses that directory (a second one keeps its runs in memory). The files hold
the whole chat message; at startup, unreadable run files and leftover `.tmp` files older than 2 h are deleted.

### Environment knobs (all optional)

| Variable | Default | Purpose |
| --- | --- | --- |
| `HEARTBEAT_WORKSPACE` | `$HEARTBEAT_HOME` | Heartbeat workspace root |
| `HERMES_BAG_DIR` | `$HEARTBEAT_HOME/hermes-bag` | checkout used for `python -m hermes_bag.cli packet` |
| `HERMES_HOME` / `CLAUDE_HOME` / `CODEX_HOME` | `~/.hermes` / `~/.claude` / `~/.codex` | store roots |
| `HERDR_SOCKET_PATH`, `HERDR_SESSION` | Herdr's own resolution (`~/.config/herdr/herdr.sock`) | legacy `herdr` server socket override |
| `HC_SOCKET_PATH`, `HC_SESSION` | `$XDG_RUNTIME_DIR/herdr-core/default.sock` | herdr-core (`hc`) socket override — the primary Herdr backend |
| `HEARTBEAT_CONSOLE_FRONTEND_DIST` | `<repo>/frontend/dist` | static files |
| `HEARTBEAT_CONSOLE_MODE` | `NORMAL` | `mode` reported in `/api/portfolio` when the packet carries none |
| `HEARTBEAT_CONSOLE_CACHE_TTL` / `_POLL_INTERVAL` | `5` / `5` seconds | response cache TTL / SSE tick |
| `HEARTBEAT_CONSOLE_HERDR_EVENTS` | `1` | set `0` to disable the Herdr subscription thread |
| `HEARTBEAT_CONSOLE_BRIDGE` | unset → `NullBridge` | `module.path:Class` implementing `OrchestratorBridge`; `heartbeat_console.orchestrator:HermesApiBridge` for the live orchestrator |
| `ORCHESTRATOR_API_URL` / `ORCHESTRATOR_API_KEY_FILE` / `ORCHESTRATOR_PROFILE` / `ORCHESTRATOR_TIMEOUT` / `ORCHESTRATOR_HERMES_CMD` | `http://127.0.0.1:8643` / `~/.hermes/profiles/orchestrator/.env` / `orchestrator` / `600` / `hermes` | bridge settings (`docs/ORCHESTRATOR.md`) |
| `HEARTBEAT_CONSOLE_HOST` / `_PORT` | `127.0.0.1` / `8787` | keep the host local |
| `HEARTBEAT_CONSOLE_ALLOWED_HOSTS` | `127.0.0.1`, `localhost`, `[::1]` on `_PORT` and each `_DEV_PORTS` | Host values the Console answers (comma list, replaces the default; `guard.py`). The vault's live blocks need `localhost`, `127.0.0.1`, `[::1]` or HTTPS: on plain HTTP under another name the browser cannot hash a block, and it shows an error |
| `HEARTBEAT_CONSOLE_ALLOWED_ORIGINS` | `http://` + each allowed host | origins that may POST/PUT/PATCH/DELETE (comma list, replaces the default) |
| `HEARTBEAT_CONSOLE_DEV_PORTS` | none | the Vite dev and preview ports (`5173,4173`), only for a second Console used for development (`docs/FRONTEND.md`; `frontend/vite.config.ts` proxies `/api` with `changeOrigin: false`). Never for the live Console: a page on these ports could then change things in it |
| `HEARTBEAT_CONSOLE_LANES_FILE` | `~/.config/heartbeat-console/lanes.json` | lane → Herdr space pins (read here; `scripts/lanes.py` writes it) |
| `HEARTBEAT_CONSOLE_CHAT_RUNS_DIR` | `~/.config/heartbeat-console/chat-runs` | chat runs saved across restarts (written by the service; set empty to keep them in memory only) |
| `HEARTBEAT_CONSOLE_USAGE_CACHE` | `~/.cache/heartbeat-console/usage-parse.jsonl` | what the usage report counted per unchanged transcript, kept across restarts (written by the service: each transcript's full path, which includes project folder names, its file times, size and inode, and the counted times, session ids, model names, provider, token and call counts; no conversation text; set empty to keep it in memory only; safe to remove while the Console is stopped). A second file beside it, `usage-parse-heads.jsonl`, keeps what ties a transcript to its job: its path and the same file details, session id, start time and SHA-256 digests of up to 5 opening prompts, never their text |
| `HEARTBEAT_CONSOLE_GOALS_FILE` | `~/.config/heartbeat-console/goals.md` | the private goals file (read only; the operator writes it; set empty to read none). The default place needs a backup rule that encrypts the file (Heartbeat `integrations/backup/backup.json`, `secret_paths`); a custom place needs the same rule |
| `HEARTBEAT_DISPATCH_DIR` | `~/.hermes/cache/dispatch` | `scripts/dispatch.py` job dirs (open jobs per lane; staff jobs in the Office view) |
| `HEARTBEAT_CONSOLE_COMPANY_DIR` | `<HEARTBEAT_WORKSPACE>/company` | the company folder behind `/api/office` (`org.json`, `ledger.jsonl`, `staff/`, `alumni/`; only `scripts/company.py` writes it) |
| `HERDR_APP_BIN` | `herdr-app` on PATH, else `~/.local/bin/herdr-app` | the Herdr app CLI (`ls` for lanes; `scripts/lanes.py` also runs `do`) |

## How each source is read

### heartbeat (`sources/heartbeat.py`)
1. **Packet**: `python -m hermes_bag.cli packet --workspace <ws> --format json` (cwd =
   `HERMES_BAG_DIR`, 30 s timeout, interpreter = the backend's `sys.executable`; hermes_bag is
   stdlib-only). Supplies project ordering, `open_first`, `mode` and the text fields as a
   **fallback only**: the packet clips every section (mission 350, `current_summary` 700,
   `current_state` / `resume_from` / `next_moves` 500 chars), so `mission`, `state_summary`
   (`## Current State` ∥ `## Current Summary`), `resume_steps` and `next_moves` come from the backend's
   own brief parser (full sections) whenever the brief parses locally. If the checkout is missing or
   the command fails, `build_packet_from_briefs()` produces the same shape from the briefs directly.
2. **`PROJECTS.md`**: `## Priority Order` numbered list → `status: active` + `priority`;
   `Active, not yet ranked` → `unranked`; `Paused` → `paused`; briefs not listed → `unranked`.
   `### Name` + ``- Home: `path` `` blocks give a fallback `home` when a brief has no `**Root:**`.
3. **`AUTONOMY.md`** `## Register` table: `Certified` column by project name (case-insensitive,
   matched on the brief's display name); the `all others` row is the default. No table → `null`.
4. **Briefs** (`projects/*.md`, skipping `_*`, `.*`, `index`, `readme`): `**Root:**`,
   `**Last Heartbeat Review:**` (first `YYYY-MM-DD`), and the `Do Not Assume` section. Heading
   variants mirror hermes_bag (`Current Summary|Current State`, `Resume From|Best Resume Path|…`,
   `Next Moves|Current Likely Next Move|…`). Bulleted/numbered items become list entries;
   markdown links and inline code spans are flattened to plain text.
5. **Slug** = lowercase kebab of the brief filename (`MeridianTechnicalNOC.md` → `meridiantechnicalnoc`),
   identical to hermes_bag's `name`.
6. **Handoff pack**: for each of README / CURRENT_STATE (or RESUME) / SESSION_SAVE / TODO /
   CHRONOLOGY the first hit among `<home>/`, `docs/`, `todo/`, `chronology/`; missing → `null`.
   `/context` returns file bodies and the last 60 chronology lines.
7. **git**: `git -C <home> rev-parse|status --porcelain|log` with a 4 s timeout each; not a
   repo / missing home → the git object is `null`. A command that fails or times out makes only its own field `null`
   (`dirty`, `last_commit_at`, `last_commits`); a repository git cannot open has branch `"unknown"` (see
   `docs/API_CONTRACT.md`). `dirty` includes untracked files.
8. **What could not be read**: `/api/portfolio` answers `available` and `errors`. A project route answers 404 for an
   unknown slug only when the list could be read, else 503 with the reason.

### herdr (`sources/herdr.py`)
Two backends behind one shape; `available` = either answers.

**Primary — herdr-core (`hc` 0.1.18, the runtime behind herdr-app).** `HcClient`: JSON-RPC 2.0, one message
per line, one request per connection, over `$XDG_RUNTIME_DIR/herdr-core/${HC_SESSION:-default}.sock`
(`HC_SOCKET_PATH` overrides; schema = `hc schema`). Methods used: `server.status` (availability),
`terminal.list {all: true}` (every terminal incl. finished), `terminal.get`, `terminal.read {terminal,
lines: 0}` (visible screen only — never scrolls the operator's full-screen apps; last 2 non-empty,
non-box-drawing lines become `last_output`, the whole screen the `transcript_tail`), and `events.subscribe`
(snapshot answer, then `{"method": "event", "params": {type, terminal, seq, data}}` notifications →
normalised to `{"event": "terminal.<type>", "terminal", "seq", "data"}`). Mapping: `address` → `id`/`pane`;
`name ∥ labels.where ∥ title ∥ program` → `name`; `foreground.name ∥ basename(argv[0])` → `program`, shells
→ `kind: "shell"`; hc `status` → `status` + `state` (`unknown` when none — never guessed from the screen);
hc `state` → `lifecycle` (live|finished); `labels.where` ("space / tab") → `where`, `workspace`, `tab`;
`parent`/`children`; `created_ms` → `started_at`, max(created/status/finished ms) → `last_active_at`;
`role: "agent"` when a status is reported or the program is a known coding agent (`AGENT_PROGRAMS`:
hermes/claude/codex/…), else `"pane"`. Every row carries `backend: "hc"`.

**Fallback — legacy `herdr` 0.9.5 server (protocol 22).** `HerdrClient`: newline-delimited JSON
(`{"id","method","params"}` → `{"id","result"}` | `{"id","error":{"code","message"}}`) over
`HERDR_SOCKET_PATH` → `HERDR_SESSION` → `~/.config/herdr/herdr.sock`. Methods: `ping`, `agent.list`
(`role: "agent"`), `pane.list` (every other open pane → `role: "pane"`, `kind: "shell"` unless an agent is
detected), `workspace.list` + `tab.list` (labels), `pane.read` (`source: recent`, `strip_ansi`) for
`last_output` / `transcript_tail`, `events.subscribe` (pane.agent_detected/created/closed/exited,
workspace.created/closed). Rows carry `backend: "legacy"`; timestamps are process-local best effort.

`agents()` returns hc rows (live first, most recent first, then finished) followed by legacy rows (agents,
then panes), block fields `backend` (first answering backend) and `backends` (per-backend availability/error);
`agent(id)` tries hc then legacy; `events()` streams hc when `server.status` answers, else the legacy
subscription — the `HerdrListener` daemon thread (reconnect every 15 s) publishes an `agents` SSE refresh per
event either way. Missing socket, refused connection, timeout or API error → that backend is marked
unavailable; both down → `{"available": false, "error": "hc: …; legacy: …", "agents": []}`; never a 500.
Tests are hermetic: `tests/conftest.py` points `HC_SOCKET_PATH` at a non-existent file, `HcReplayTransport`
replays `tests/fixtures/herdr/hc_responses.json` (captured from the live core), and a fake JSON-RPC Unix
server covers the socket client and `events.subscribe`.

### hermes (`sources/hermes.py`)
- `state.db` `sessions` (+ `messages`): `last_active_at = COALESCE(last_activity_at,
  MAX(messages.timestamp), started_at)` (most historical rows have NULL `last_activity_at`);
  **`active` = `ended_at IS NULL` and `last_active_at` within 10 minutes**; hidden/archived rows
  skipped; `subagent` reported as `delegate`, other `source` values pass through (`cli`, `matrix`,
  `cron`, `local`, `acp`, `oneshot`, `kanban`…); `profile_name` NULL → `default`; NULL title →
  `"<source> session"`. Detail = last 40 user/assistant/tool/system messages (tool rows render as
  `tool_name: content`; assistant rows with only tool calls as `[tool calls: …]`).
- Kanban: `default` board at `<home>/kanban.db`, named boards at
  `<home>/kanban/boards/<slug>/kanban.db` with `board.json` (`name`, `archived` → skipped).
  `parents`/`children` from `task_links`; `updated_at = max(created_at, started_at,
  completed_at, last_heartbeat_at)`; `summary` = first line of `result`, else of `body`.

### claude_code (`sources/claude_code.py`)
`~/.claude/projects/<encoded-cwd>/<session>.jsonl`: only `type: user|assistant` lines count
(`isMeta` skipped; `mode`, `attachment`, `api-request*`… ignored). `cwd` from the lines (else
decoded from the directory name, lossy); `first_prompt` = first user text that is not a
tool_result, else `history.jsonl` `display` for that `sessionId`. Transcript roles: user,
assistant, and `tool` for tool_result users; `thinking` blocks dropped, `tool_use` →
`[tool use: Name]`. **`running`** = a live `claude` process (via `/proc`) whose cwd equals the
session cwd or whose command line contains the session id — best effort.

### codex (`sources/codex.py`)
`~/.codex/sessions/YYYY/MM/DD/rollout-<ts>-<id>.jsonl`: `session_meta` (id, cwd),
`turn_context.model` (→ `model`), `response_item` messages (user/assistant; developer and
`<environment_context>`/permissions preambles skipped), `function_call`/`custom_tool_call` (+
outputs) as `tool` rows, `reasoning` dropped; `event_msg.user_message` also feeds `first_prompt`.
**`running`** = live `codex` process by cwd or session id in the command line.

### usage (`sources/usage.py`, `GET /api/usage?days=N`)
Not a `Sources` member: `create_app(usage=...)` builds one `UsageSource(hermes_home, claude_home, codex_home,
hermes_bag_dir)` (injectable for tests) and memoises the payload per window in its own `TTLCache(30 s)`
(`USAGE_CACHE_TTL`). Everything is turned into `Record`s (ts, store, source, profile, session, model, provider,
api_calls, token counts, `cost | None`) and bucketed on the **local date** (`tz` injectable; default
`system_timezone()` = `TZ` → `/etc/localtime` → named `ZoneInfo`, else the fixed local offset) over the last
`days` calendar days (clamped 1–90).
- **Hermes**: `session_model_usage u LEFT JOIN sessions s` (read-only URI), `WHERE COALESCE(u.last_seen,
  u.first_seen, s.started_at) ≥ window start − 1 day`; day = local date of `last_seen`; `source =
  "hermes:<s.source>"` (raw Hermes vocabulary, `subagent` kept), `profile = profile_name ∥ default`, `provider =
  billing_provider ∥ unknown`; cost = stored `estimated_cost_usd` when `cost_status` ∈ {estimated, included, actual,
  exact, reported}, `None` for `unknown`, legacy NULL status → positive estimates only.
- **Claude Code**: `projects/*/*.jsonl` + `projects/*/*/subagents/*.jsonl` (subagent files report the parent
  `sessionId`); per file (memoised by `FileParseCache`) one fact per distinct `message.id` (fallback `requestId`,
  `uuid`) with `input_tokens` / `output_tokens` / `cache_read_input_tokens` / `cache_creation_input_tokens` /
  `output_tokens_details.thinking_tokens`; all-zero (`<synthetic>`) messages skipped; `api_calls = 1` each.
- **Codex**: `sessions/**/*.jsonl`, read as bytes with a substring pre-filter (`"token_count"`, `"turn_context"`,
  `"session_meta"`) before `json.loads` — tool outputs dominate the 700 MB store; the **last**
  `info.total_token_usage` is the session total (cumulative, never summed), `api_calls` = snapshots that grew,
  `tokens_in = input − cached`, `cache_read = cached`, day = timestamp of the last snapshot, model = last
  `turn_context.model` (∥ `session_meta.model`), provider = `session_meta.model_provider` ∥ `openai`.
- Files whose mtime is older than the window start minus a day are skipped (`_fresh_enough`); >200 MB files too.
- **Rate limits** (`rate_limits()`, memoised 30 s): `sys.executable -m hermes_bag.cli usage --format json` and
  `… --runtime codex --format json`, run in parallel (`ThreadPoolExecutor`) with `util.run(timeout=10)` from
  `HERMES_BAG_DIR`; any failure → that block `null` + `errors.<runtime>`; windows normalised (epoch or ISO
  `resets_at` → local ISO), `weekly_pct_used` from the `weekly` window, `band` from hermes-bag's `decision`.
- Measured on this laptop: cold 7-day ≈ 3–4 s (≈ 1.6 s of it the two hermes-bag probes), warm ≈ 10 ms, cold 90-day
  scan (98 Codex files, 463 MB) ≈ 0.6–3 s. `hermes insights --days 7` and the Hermes part of `/api/usage?days=7`
  agreed to the dollar and the token when run back-to-back (2026-11-06 20:11: $362.97 / 324,657,349 tokens on both
  sides; insights counts 41 sessions vs 35 here because it also counts sessions that never made an API call).

### lanes (`lanes.py` + `lane_actions.py`, `/api/lanes`, added 2026-11-19)
Not a `Sources` member: a join built per request (cache key `lanes`, `?fresh=1` bypasses it) from the
portfolio and board caches, `<HERMES_BAG_DIR>/checkpoints/*.md` (parsed like hermes-bag's `read_lane_entry`, plus
`## Blockers` bullets), open dispatch jobs (`<HEARTBEAT_DISPATCH_DIR>/*/meta.json` with `closed_at` null), the pins
file, and `herdr-app ls` (~4 ms; the injectable `herdr_app_ls` runner). When herdr-app does not answer, spaces
are rebuilt id-less from hc's `terminal.list` rows (`HerdrSource._hc_rows()`: live terminals only), so names still
match but nothing can be shown or opened. The matching rule and the resolver are in `docs/DECISIONS.md` and
`docs/API_CONTRACT.md`. `POST /api/lanes/{key}/resume` resolves on a fresh join, then runs
`scripts/lanes.py resume <lane> --row - --json [--new] [--no-focus]` in a worker thread (20 s, exit code → HTTP like
`approvals.py`) and drops the cached join. A crash inside the join answers 200 with an `errors` note, never a 500.

### chat runs and history (`chat_runs.py` + `chat_sessions.py`, `/api/chat/runs`, `/api/chat/sessions`, added 2026-11-19)
Not a `Sources` member. The pieces:
- **`RunHub`** (`app.state.chat_runs`) starts each chat turn with the bridge's `start_run` (gateway `POST /v1/runs`)
  and follows it in one daemon thread per run (`run_events`).
  - Each Hermes event becomes Console events through the pure normalizer `apply_event`. Its rules table is
    `RULE_IDS`, with one `test_r_<id>` test per rule.
  - The events are kept in memory (finished runs for 2 h, newest 100) and replayed to every SSE subscriber.
  - A broken stream is reopened 3 times (Hermes replays; duplicates are dropped by Hermes `seq`). After that the
    hub polls `run_status` every 2 s, and a run Hermes no longer knows ends `lost`. A polled
    `waiting_for_approval` shows the waiting state and its approval card.
  - The hub publishes `chat` on `/api/events` when a run starts, changes status or ends.
- **`chat_sessions.py`** builds the chat list and one chat's messages and turns from the gateway's `/api/sessions`
  (`console-` ids only).
- **`chat_subject.py`** works out which project a chat is about (`subject` on `GET /api/chat/sessions/{id}`).
  - It is pure, with rules R-SUBJ-* and `RULE_IDS`, and runs over the cached lanes join.
  - Lane terminals also carry `activity` and `last_active_at` from the Herdr source's `hc` rows (`lanes.py`).
- **`readable_result`** reads a terminal result's `{"output", "exit_code", "error"}` as text before the 500-char cut.
- **Bridge:** the Runs and Sessions calls are on `HermesApiBridge` (`orchestrator.py`; `RunRefused` carries the
  HTTP status). A bridge without them answers 501, and the UI falls back to `POST /api/chat/stream`.

### office (`office.py`, `/api/office` and the staff buttons, added 2026-12-26)
Not a `Sources` member: the Office view of the operator's company (Your Company; plan
`plans/2026-12-26-your-company.md` in Heartbeat).
- **`build_office(company_dir, dispatch_dir, agents, orchestrator_busy=...)`** is pure over its inputs and writes
  nothing. It loads `scripts/company.py` as a module (once, `office.company()`) and reuses its readers: `load_org`,
  `roster`, `read_ledger`, `reviews_by_job`, `list_jobs` and `scorecard`, so the script and the view never disagree.
  - A person's **open job** is their newest staff job (meta `employee` = their slug) that is not closed, not
    reviewed, and did not finish (or lose its terminal) more than `rules.done_hours` ago.
  - A job's state comes from its `exit` file first (0 → `done`, else `error`), then its live herdr row (the row whose
    `name` is the job name; Herdr `idle`/`done` reads `done` for a `session` job and `working` for a one-shot one),
    else `working` for its first 30 s and `error` after (the terminal vanished without an exit code).
  - `status` is `paused` when the roster says so, else the open job's state, else `idle`. The Chief of Staff
    (`agent_kind: profile`) shows `working` while `RunHub.any_active()` reports a chat turn.
  - A job blocked right now counts in `scorecard.blocked` even before `dispatch.py` has recorded `blocked_seen`.
  - **Visitors** are live herdr agent rows (role `agent`, not finished) that no staff job explains.
  - **Events** (newest 20) mix ledger events (fired, hired, paused, resumed, reviewed) with staff jobs starting and
    finishing, in plain sentences.
- `GET /api/office` runs it over the cached agents snapshot (`cached("agents:200")`), so it costs no extra source
  reads.
- **Buttons:** `POST /api/office/staff/{slug}/{fire|pause|resume}` and `POST /api/office/jobs/{name}/review` check
  the request (slug and job patterns, a 1-500 character reason for fire, a known verdict), then run
  `scripts/company.py ... --json` in a worker thread (30 s) with `HEARTBEAT_COMPANY_DIR` and
  `HEARTBEAT_DISPATCH_DIR` set from `Settings`, the `approvals.py` pattern. The script's last JSON line is the
  answer and its exit code the status (0 → 200, 2 → 400, 3 → 404, 4 → 409, else 502; a timeout is 504).
  `office.get_runner` is the test seam. A review from the Office is the CEO's: it passes `--by=ceo`, and
  `company.py review` requires `--by` and records it, with the job's `stage` when the verdict sets one (the CEO's accept on a job that is not escalated does not; `company.places_job`) (rows from before `by` read as `unknown`
  through `company.review_author`; see API_CONTRACT for the review chain). `/api/office` events carry `by` (the verdict's author, null for other events).
- **Full report (2027-01-01, Heartbeat Next phase 0):** `GET /api/office/jobs/{name}/report` →
  `read_job_report(dispatch_dir, name, company_dir)`: the job name must match `JOB_RE` (400) and be a folder directly
  in the dispatch dir, not a link, whose `meta.json` names it (404). The folder is opened with
  `O_DIRECTORY|O_NOFOLLOW` and every file is read through it with `O_NOFOLLOW|O_NONBLOCK`, regular files only
  (`_read_regular`), so a linked report, a FIFO or a folder outside serves nothing. The report file follows
  dispatch.py's `report_file` rule (a one-shot codex run's `last.md`, else `report.md`, then the other one), cut at
  200 KB (`REPORT_CAP`) on a character boundary. The desk's first line (`_first_line`) uses the same reader.
- Tests: `tests/test_office.py` (the join over a scratch company, scratch job folders and a fake agents
  snapshot; the routes with a fake runner; end-to-end pause and review through the real script on a scratch company)
  and `tests/test_office_report.py` (the report route, its traversal cases and the desk line).

### guard (`guard.py`, every request, added 2027-01-01)
`HostOriginGuard`, a plain ASGI middleware added first in `create_app`: the Host header must be one of
`Settings.host_allowlist()` (DNS rebinding), and POST/PUT/PATCH/DELETE and websockets must carry an Origin in
`Settings.origin_allowlist()`, else a Referer whose origin is (cross-site POST); any request carrying an Origin must
carry an allowed one. Refusals are 403 `{ok: false, error, message, reason}` (`host_not_allowed`,
`origin_not_allowed`, `origin_missing`; a websocket is closed with 1008) and a `guard: refused` warning in the log.
Local scripts (`lanes.py`, `sessions.py`, the standing check, `console_up.sh`) only GET, with Host
`127.0.0.1:<port>`, so they pass. Tests: `tests/test_guard.py`; `tests/conftest.py` makes every `TestClient` call
as the Console's own page (`http://127.0.0.1:8787` with that Origin) unless a test sets its own.

### Common rules
Malformed JSON lines, missing files, unreadable DBs and failing subprocesses are skipped —
sources never raise into the API. Lists are sorted by `last_active_at` desc, capped at 50
(`?limit=1..500`). `generated_at` is set when the payload is built (so cached responses repeat it
within the TTL).

## Caching and events
- `TTLCache` (5 s) wraps `/api/health`, `/api/portfolio`, `/api/agents?limit=N`, `/api/board`; a separate
  `TTLCache` (30 s, `usage.USAGE_CACHE_TTL`) wraps `/api/usage?days=N` per window.
  Detail endpoints are uncached. Uncached `/api/agents` on real data ≈ 1.7 s cold (parsing
  ~40 MB of Claude transcripts) and milliseconds warm thanks to `FileParseCache` (per-file
  mtime/size memo); `/api/portfolio` ≈ 0.2 s cold (git on every home).
- `GET /api/office` and the joined `GET /api/board` are not kept. `SharedBuilds` gives the requests that wait together
  one build, and none takes a build that began before it arrived (so a request can wait for the running build and then
  its own). The cached inputs above can still be up to the TTL old for changes made outside the Console.
- Every `POST`, `PUT`, `PATCH` or `DELETE` that the guards let through empties the `TTLCache` before it answers
  (`ForgetAfterChanges`).
- Kept across requests: what git says about a commit of `main` (the board still runs `rev-parse` for each build; a
  shallow clone that is deepened needs a restart), and the masking patterns' answer for a text of up to 8192
  characters (the gateway's key is read every time).
- That masking memo holds up to 8192 texts with their answers, in memory only. The texts are kept as the patterns got
  them, before masking, so passwords and the gateway's key can be among them, until newer texts push them out or the
  Console stops. Full, it can reach about 130 MB for plain ASCII text, and up to about four times that for other
  scripts.
- `/api/events` (SSE): on connect and then every `poll_interval` seconds emits `agents` and
  `board` with `reason: "poll"` (`portfolio` every 6th tick); Herdr subscription events publish an
  immediate `agents` (and `board` for workspace events) with `reason: "herdr"`. `?max_events=N`
  closes the stream after N events (tests/curl). Clients should refetch the matching endpoint.

## Orchestrator bridge
`POST /api/chat` answers `503 {"error": "orchestrator not configured"}` while `NullBridge` is
installed. Two real bridges ship in `orchestrator.py` (details, env vars and the verified round trip in
`docs/ORCHESTRATOR.md`):

- `HermesApiBridge` (preferred): the `orchestrator` profile's OpenAI-compatible API server on
  `127.0.0.1:8643`; `POST /v1/chat/completions` with `X-Hermes-Session-Id` for continuity, bearer key read
  from `ORCHESTRATOR_API_KEY_FILE` (default: the profile's `.env`, `API_SERVER_KEY=`). `available()` =
  key readable + `GET /health` 200 → `health.sources.orchestrator`.
- `HermesCliBridge` (fallback): `hermes --profile orchestrator [--resume <sid>] -z <message>` per turn,
  session id recovered read-only from the profile's `state.db`.

Select with `HEARTBEAT_CONSOLE_BRIDGE=heartbeat_console.orchestrator:HermesApiBridge` (the class is
instantiated without arguments and reads `ORCHESTRATOR_*` from the environment) or pass any object
implementing `OrchestratorBridge` (`available()`, `chat(message, session_id) -> {"reply","session_id"}`,
raise `BridgeUnavailable` when down) to `create_app(bridge=...)`. The chat route is a sync `def`, so a
long orchestrator turn (minutes) runs in the threadpool and does not block SSE/polling.
Tests: `tests/test_orchestrator_bridge.py` (fake HTTP server + fake subprocess).

## Additive fields beyond the contract examples
`health.sources.orchestrator`, `board.tasks[].project_slug` (kanban `workspace_path` under a project
home → slug, else board slug == project slug, else `null`), Herdr agents' `started_at`/`last_active_at`
(process-local first-seen / last revision change), and the SSE `hello` event. All listed in the
"Implementation notes" section of `docs/API_CONTRACT.md`; they answer the requests in `docs/FRONTEND.md`.

## Adding a source
1. Create `sources/<name>.py` with a class exposing `available()` plus the read methods you need;
   accept every path/process/transport dependency in `__init__` so tests can inject fixtures.
2. Register it in `sources/registry.py` (`Sources` field, `SOURCE_NAMES`, `build_sources`).
3. Wire the route(s) in `app.py`; wrap polled payloads with `cached(...)`; add the name to the
   health `sources` map (automatic via `Sources.availability()`).
4. Add fixtures under `tests/fixtures/<name>/` and a `tests/test_<name>_source.py`; keep the
   contract additive (`docs/API_CONTRACT.md`).

## Tests and fixtures
`tests/fixtures/heartbeat_ws` (fake workspace: 4 briefs incl. legacy headings, `_backlog.md`
skip, `{HOMES}` placeholder substituted into tmp copies by `conftest.py`, alpha home made a real
git repo), `tests/fixtures/homes` (root-level and `docs/`/`todo/`/`chronology/` handoff layouts),
`tests/fixtures_hermes.py` (synthetic `state.db`, `kanban.db`, a second board, archived board),
`tests/fixtures/claude`, `tests/fixtures/codex` (sample
JSONL incl. malformed lines), `tests/fixtures/herdr/responses.json` (recorded from the live
herdr 0.9.5 socket; the two-agent list is synthesised from the API schema because no agent panes
were running when recorded). `docs/reference/fixtures/*.json` are real responses captured from
the running app with `curl` for the frontend author.
`tests/fixtures/usage/` (claude transcript with a duplicated `message.id`, a `<synthetic>` line, a subagent file and
an old session; codex rollouts with cumulative `token_count` snapshots incl. a repeated one and `info: null`;
hermes-bag `rate_limits/*.json` captured from the CLI) back `tests/test_usage_source.py`, which builds its own
synthetic `state.db` (`sessions` + `session_model_usage`, incl. a 03:30Z row that must bucket on the previous New
York day) and injects a fake hermes-bag runner, `now` and `tz`.

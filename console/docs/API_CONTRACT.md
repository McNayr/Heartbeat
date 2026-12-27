# Heartbeat Console — API Contract v1

Backend binds `127.0.0.1:8787`. All endpoints are read-only except `/api/chat`, `/api/chat/stream`,
`/api/chat/approval` and `/api/agents/{terminal}/approval` (the last two answer pending Hermes approvals; added 2026-11-13),
and `POST /api/lanes/{key}/resume` (shows a lane's agent, or starts Hermes in its Herdr space; added 2026-11-18).
Every response carries `generated_at` (ISO-8601) where data is derived. Shapes
below are the contract between `backend/` and `frontend/`; both sides test
against fixtures that match these shapes (`docs/reference/fixtures/*.json`).

## GET /api/health
```json
{"ok": true, "version": "0.1.0", "time": "...", "sources": {"heartbeat": true, "herdr": false, "hermes": true, "claude_code": true, "codex": true, "antigravity": true}}
```

## GET /api/portfolio
```json
{"generated_at": "...", "workspace": "$HEARTBEAT_HOME", "mode": "NORMAL",
 "open_first": ["MISSION_BOARD.md", "PROJECTS.md"],
 "projects": [{
   "slug": "heartbeat-console", "name": "Heartbeat Console", "priority": 1,
   "status": "active",                 // "active" | "unranked" | "paused"
   "home": "$HEARTBEAT_HOME/console",
   "brief_path": "$HEARTBEAT_HOME/projects/heartbeat-console.md",
   "mission": "...", "state_summary": "...",
   "resume_steps": ["README.md", "docs/CURRENT_STATE.md"],
   "next_moves": ["..."], "do_not_assume": ["..."],
   "last_review": "2026-11-06",        // or null
   "autonomy_level": 1,                // from Heartbeat AUTONOMY.md register, or null
   "git": {"branch": "main", "dirty": false, "last_commit_at": "..."}   // or null
 }]}
```
Source: `python -m hermes_bag.cli packet --workspace <ws> --format json` plus
`PROJECTS.md` (priority/status), `AUTONOMY.md` (levels), brief headers.

## GET /api/projects/{slug}
The project object above plus
`"handoff": {"current_state": "<abs path or null>", "session_save": ..., "todo": ..., "chronology": ..., "readme": ...}`.

## GET /api/projects/{slug}/context
```json
{"slug": "...", "brief_md": "...", "readme_md": "...", "current_state_md": "...", "session_save_md": "...",
 "todo_md": "...", "chronology_tail_md": "... last ~60 lines ...",
 "git": {"branch": "main", "dirty": false, "last_commits": [{"hash": "a32d624", "date": "...", "subject": "..."}]}}
```
Missing files → `null` for that field, never a 500.

## GET /api/agents
```json
{"generated_at": "...",
 "herdr":       {"available": false, "error": "socket not found", "agents": []},
 "hermes":      {"available": true, "sessions": [{"id": "...", "title": "...", "source": "cli|matrix|cron|kanban|delegate", "profile": "default",
                  "model": "...", "started_at": "...", "last_active_at": "...", "active": true, "message_count": 12, "cwd": "..."}]},
 "claude_code": {"available": true, "sessions": [{"id": "...", "project_dir": "...", "cwd": "...", "started_at": "...", "last_active_at": "...",
                  "first_prompt": "...", "message_count": 40, "running": false}]},
 "codex":       {"available": true, "sessions": [{"id": "...", "cwd": "...", "started_at": "...", "last_active_at": "...",
                  "first_prompt": "...", "message_count": 7, "running": false, "model": "..."}]},
 "antigravity": {"available": true, "error": null, "sessions": [{"id": "10bcc963-...", "title": "...", "preview": "...",
                  "cwd": "$HEARTBEAT_HOME/console", "workspaces": ["$HEARTBEAT_HOME/console"],
                  "started_at": null, "last_active_at": "...", "last_user_input_at": "...", "step_count": 3, "status": "idle",
                  "active": false, "killed": false, "agent_name": null, "parent_id": null, "nesting_depth": 0,
                  "project_id": "default-cli-project"}]}}
```
Herdr agent shape: `{"id": "w1:p2", "name": "reviewer", "kind": "claude|codex|hermes|...", "state": "working|blocked|done|idle|unknown",
"workspace": "console", "tab": "...", "pane": "w1:p2", "cwd": "...", "last_output": ["...", "..."]}`.
hc-backed rows (herdr-core 0.1.19) also carry `activity` (the program's own status message, at most 200 chars, else
`null`) and `blocked_kind` (`"permission" | "question" | "auth" | null`: the status kind while blocked, else `null`).
For a Hermes approval, `activity` is the program-status plugin's `"<description>: <redacted command>"` (the description
alone from a Hermes process that loaded the plugin before 2026-11-13).
`running` for Claude Code/Codex = a live process whose cwd/session matches (best effort; `ps`).
`antigravity` (added 2026-11-18) lists agy's conversations from `~/.gemini/antigravity-cli/conversation_summaries.db`
(see "Implementation notes (Antigravity)"); unreadable → `{"available": false, "error": "...", "sessions": []}`.
Lists are sorted by `last_active_at` desc and capped at 50 per source (`?limit=`).

## GET /api/agents/{source}/{id}
Detail object (same shape as the list item) plus
`"transcript_tail": [{"role": "user|assistant|tool|system", "ts": "...", "text": "..."}]` (last ~40 entries).
For `antigravity` the tail is always `[]`: agy stores its steps as protobuf blobs, which are not decoded.

## GET /api/board
```json
{"generated_at": "...", "available": true,
 "boards": [{"slug": "default", "name": "Default"}],
 "tasks": [{"id": "...", "board": "default", "title": "...", "status": "todo|ready|running|blocked|review|done|scheduled|triage|archived",
            "assignee": "...", "priority": 0, "parents": [], "children": [], "updated_at": "...", "summary": "..."}]}
```

## GET /api/events
Server-Sent Events. `event: agents|board|portfolio`, `data: {"ts": "...", "reason": "herdr|poll"}`;
clients refetch the matching endpoint. Poll interval ≥ 5 s when Herdr events are unavailable.

## POST /api/chat
Request `{"message": "...", "session_id": "optional"}` → `{"reply": "...", "session_id": "..."}`.
Returns `503 {"error": "orchestrator not configured"}` until the orchestrator bridge exists; the UI must show that state cleanly.

## POST /api/chat/stream
Same request as `POST /api/chat` (added 2026-11-12). Answers `200 text/event-stream` (a `: ping` comment every
15 s) with any number of:
- `event: progress`, `data: {"tool": "...", "preview": "..."}`: a tool started; `preview` is its label on one
  line (at most 160 chars, `""` when there is none). `tool: "approval"`: Hermes waits on a dangerous-command
  approval; the preview is `<command> (waiting for approval)` and an `approval` event follows. `tool: "status"`: a
  Hermes status line (provider wait, retry, compaction).
- `event: approval` (added 2026-11-13), `data: {"run_id", "command", "description", "choices", "pattern_key",
  "request_id", "execution_generation", "timeout_s"}`: Hermes' `approval.request` frame. `run_id` is the completion
  id; `command` and `description` arrive redacted; `choices` are the answers this prompt offers (a subset of
  `once`, `session`, `always`, `deny`, in that order). `pattern_key`, `request_id`, `execution_generation` and
  `timeout_s` are `null` when Hermes omits them (under the gateway's session authority there is no pattern key and an
  `execution_generation` is present). The stream stays open: answer with `POST /api/chat/approval`. Hermes denies
  the command itself after `approvals.timeout` (300 s) and the turn continues.
- `event: delta`, `data: {"text": "..."}`: reply text. Hermes 0.23 sends it at the end of the turn (live: 78
  deltas within 60 ms), so the live part is the progress lines and the UI's elapsed-seconds counter.

Then exactly one terminal event: `event: done`, `data: {"reply", "session_id"}` (the same body, session-id
fallback and `[orchestrator turn ended with finish_reason=…]` note as `POST /api/chat`), or `event: error`,
`data: {"error": "..."}` (the same wording as `POST /api/chat`, e.g. `orchestrator turn exceeded the 600 s
timeout`). Before the stream starts it answers plain JSON: `503 {"error": "orchestrator not configured"}`, or
`422` for an invalid body. The turn is capped at the bridge timeout (600 s); keep-alives do not extend it. A
client that disconnects does not cancel the turn; it runs to completion, like `POST /api/chat`.
`HermesApiBridge` relays Hermes' streaming Chat Completions (`stream: true`, same `X-Hermes-Session-Id` /
`X-Hermes-Session-Key` headers); bridges without streaming (`HermesCliBridge`) send a single `done`. The UI
tries this endpoint first and falls back to `POST /api/chat` when the stream fails before its first event
(404 from an older backend, 503, network error).

## POST /api/chat/approval
Answers the orchestrator's own pending approval (added 2026-11-13). Request: `{"run_id": "...", "choice": "once" |
"session" | "always" | "deny", "request_id": "optional", "execution_generation": optional int}`; echo `request_id`
and `execution_generation` from the `approval` event (a gateway with a session authority, every current Hermes
gateway, accepts only `{request_id, execution_generation, choice}`). The backend sends `{choice[, request_id][,
execution_generation]}` to `POST {ORCHESTRATOR_API_URL}/v1/runs/{run_id}/approval` with the bridge's Bearer key and
waits at most 15 s. Answers:
- `200 {"run_id", "choice", "resolved": true}`
- `400 {"error": "choice must be one of: once, session, always, deny"}` (also for a missing choice)
- `422` for a missing or empty `run_id` or a wrongly typed field
- `409 {"error": "no pending approval (already answered or expired)"}` when Hermes answered 409 (approval_not_pending,
  approval_not_active, stale_generation, not_found), 404 (it no longer knows the run) or 200 `already_resolved`
- `502 {"error": "<reason>"}` when the orchestrator is unreachable or Hermes answers any other error
- `503 {"error": ...}` when no bridge can answer (`orchestrator not configured`; the `hermes -z` bridge; a bridge
  without `approve()`)

The UI shows one card per approval inside the live chat bubble: the description, the command, seconds waiting, and a
button per offered choice (Approve once / Approve for this chat / Always allow, which adds it to the orchestrator's
allowlist / Deny), then the outcome or the 409 text. Verified live 2026-11-13: Deny kept a scratch folder, Approve
once deleted it.

## Chat runs and history (added 2026-11-19)

Design: `docs/specs/2026-11-19-chat-history-activity-design.md`. The Console server runs each chat turn through the
orchestrator gateway's Runs API (`POST /v1/runs`, `GET /v1/runs/{id}/events`, `POST /v1/runs/{id}/stop`). It keeps
each run's events in memory (the run hub), so a page, a second browser tab or a reload re-attaches to a running
turn. Chat history is the orchestrator's own sessions (`GET /api/sessions`, `GET /api/sessions/{id}/messages` on the
gateway), limited to the Console's `console-` ids. `POST /api/chat` and `POST /api/chat/stream` are unchanged. They
are the fallback when the bridge has no Runs API.

**ChatStep**: one thing the orchestrator did in a turn:
```json
{"id": "toolu_01XBgucXQDXbNPNTEBwQgZxs", "seq": 0, "kind": "tool", "tool": "terminal", "label": "date +%H:%M",
 "status": "ok", "started_at": 1795123362.200, "ended_at": 1795123362.324, "duration_s": 0.124, "result": "17:22"}
```
- `kind`:
  - `tool`: a tool call; `id` is Hermes' `tool_call_id`.
  - `subagent`: a helper it started; `id` is `subagent-<child session id, else Console seq>`.
  - `note`: its mid-turn commentary. `label` is the text (at most 300 chars); `status` is `ok`, with no duration.
- `status`: `running | ok | error`.
- `label`: one line, at most 200 chars. For a tool it is Hermes' argument preview; for a subagent, its goal.
- `result`: at most 500 chars, or null. For a tool it is Hermes' result preview, or the tool message's content in
  history; for a subagent, its summary.
- `duration_s`: Hermes' `duration` when it is > 0, else `ended_at - started_at`. Null while running.
- `seq`: the Console seq of the event that last changed it.

**ChatRun**: a turn the hub knows:
```json
{"run_id": "run_0213fad266e142d3801e3482586c0975", "session_id": "console-7a307cb64ec243a3", "status": "running",
 "active": true, "message": "what's Nebula Idle doing?", "started_at": 1795123360.1, "ended_at": null,
 "current": "terminal: hc read t31", "step_count": 4, "error": null}
```
- `status`:
  - Active: `starting | running | waiting_for_approval | stopping`.
  - Finished: `completed | failed | cancelled | interrupted | lost`. `lost` means the hub lost Hermes' stream and
    Hermes no longer knows the run.
- `message`: the operator's message, at most 200 chars.
- `current`: `<tool>: <label>` of the newest running step, else null; at most 160 chars.

**ChatRunDetail**: a ChatRun plus `{"steps": [ChatStep], "reply": "..." | null, "approval": {…} | null, "last_seq": N}`.
- `approval` is the pending approval while `waiting_for_approval`, in the shape of the stream's `approval` event below.
- `last_seq` is the newest event seq (-1 before any event). A client that read the detail streams with `?after=last_seq`.

**ChatSession**: one chat:
```json
{"id": "console-7a307cb64ec243a3", "title": "Nebula idle status check", "started_at": 1795108701.7,
 "message_count": 31, "tool_call_count": 11, "active_run_id": null}
```
- `title`: Hermes' title, else the first user message (at most 80 chars), else `New chat`.
- `active_run_id`: the hub's active run on this chat, else null.

### POST /api/chat/runs
Request `{"message": "...", "session_id": "optional"}`. `message` is 1 to 20000 chars. Without `session_id` a new
chat `console-<16 hex>` starts. Answers:
- `202` ChatRun (status `starting` or `running`).
- `409 {"error": "this chat is still working", "run_id": "..."}` when the hub has an active run on that session.
- `501 {"error": "runs unsupported", "reason": "unsupported"}` when the bridge has no Runs API (the `hermes -z`
  bridge, an older gateway). The UI then uses `POST /api/chat/stream`.
- `502 {"error": "<reason>"}` when the gateway is unreachable or refuses; the reason is its error text.
- `503 {"error": "orchestrator not configured"}`.
- `422` for an invalid body.

### GET /api/chat/runs
`?active=1` lists only active runs. Answers `{"runs": [ChatRun]}`, newest first. The hub keeps finished runs for 2
hours, at most the newest 100. A Console restart forgets them; their chats keep the history.

### GET /api/chat/runs/{run_id}
Answers ChatRunDetail, or `404 {"error": "run not found"}`.

### GET /api/chat/runs/{run_id}/events?after=N
Answers `text/event-stream` with a `: ping` every 15 s. It replays the run's events with `seq > N` (default: all),
then sends live ones, and closes after the terminal event. Every event has an SSE `id: <seq>` and `seq` in its data.
Seqs run 0, 1, 2, … per run, without gaps. Events:
- `event: step`, data ChatStep: a new or changed step. The client replaces it by `id`.
- `event: status`, data `{"seq", "status", "note": "..." | null}`: a status change (`waiting_for_approval`, back to
  `running`, `stopping`).
- `event: approval`, data: the approval event as in `POST /api/chat/stream`, plus `seq`. Answer it with
  `POST /api/chat/approval` (`run_id` is this run).
- The terminal `event: done`, data `{"seq", "run_id", "session_id", "status", "reply", "error", "usage"}`. `status`
  is one of the finished statuses; `reply` is null unless the run completed.

An unknown run gets a `404` JSON answer before the stream starts.

### POST /api/chat/runs/{run_id}/stop
Answers:
- `202 {"run_id", "status": "stopping"}`;
- `404` for an unknown run;
- `409 {"error": "run already finished"}`;
- `502` for a gateway error.

Hermes stops at its next safe point, and the run then ends `cancelled`.

### GET /api/chat/sessions
`?limit=N` (1..200, default 50) answers `{"sessions": [ChatSession]}`. These are the orchestrator's `console-`
sessions: chats with an active run first, then the newest `started_at`. Errors: `503` not configured, `501`
unsupported bridge, `502` unreachable.

### GET /api/chat/sessions/{session_id}
Answers `{"session": ChatSession, "messages": [ChatMessage], "turns": [ChatTurn], "subject": ChatSubject | null}`, or
`404` for an unknown id or one that is not a `console-` id.
- **ChatMessage** `{"role": "user" | "assistant", "text": "...", "at": epoch}`: each user message, and each turn's
  final assistant reply (the last assistant message with text before the next user message). Mid-turn commentary
  goes into `turns` as `note` steps, not here.
- **ChatTurn** `{"index": 0, "user": "...", "at": epoch, "steps": [ChatStep]}`: one per user message, with steps
  rebuilt from the transcript. Each assistant tool call becomes a `tool` step:
  - `started_at` is that message's timestamp; `ended_at` is its tool result's.
  - `result` is the result content, cut to 500 chars.
  - `status` is `error` when the result JSON has a non-null `error` or a non-zero `exit_code`.
  - With no matching result, the step is `running` if the chat has an active run, else `error` with the result
    `no result recorded`.
  - History labels come from the tool arguments: `command` (terminal), `path` (file tools), `query` (search),
    `goal` or `tasks[].goal` (delegate_task), else the arguments as compact JSON. One line, at most 200 chars.
  - An assistant message with text and tool calls also adds a `note` step with that text.
- Rows with any role other than user, assistant or tool (for example `session_meta`) are skipped.
- **ChatSubject** (added 2026-11-19, chat auto-check) `{"lane": "nebula-idle", "project": "nebula-idle",
  "name": "Nebula Idle", "matched": "title" | "message"}`: the project the chat is about, else `null`. It is
  matched from the chat's title, then its first user message, against the lanes of `GET /api/lanes` (rules R-SUBJ-*
  in `docs/plans/2026-11-19-chat-auto-check.md`, code `chat_subject.py`). It uses the cached lanes join, so it can
  lag a lane change by the cache lifetime, and it is `null` when the lanes cannot be read.

### Live updates
`GET /api/events` gains `event: chat` (`data: {"ts", "reason": "run"}`) when a run starts, changes status or ends.
Clients then refetch `GET /api/chat/runs` and `GET /api/chat/sessions`.

### As built (2026-11-19)
Accepted details from the build. Where they differ from the text above, they win.
- **Unsupported bridges:**
  - `GET /api/chat/sessions` and `GET /api/chat/sessions/{id}` answer `501 {"error": "chat history unsupported",
    "reason": "unsupported"}` for a bridge without the Sessions calls.
  - A gateway 404 on `POST /v1/runs` or `GET /api/sessions` (an older gateway) also answers 501.
  - The session detail answers 503/501/502 like the list.
  - The UI treats 501, 404 and 405 on the chat endpoints as "unsupported" and falls back to `POST /api/chat/stream`.
- **Step results:** a result reads as text. A terminal result's `{"output", "exit_code", "error"}` becomes its
  output, plus `(exit code N)` when it failed and `Error: …` when there is one. This happens before the 500-char
  cut, and also for Hermes' live previews that its own 500-char cut left unclosed (`chat_runs.readable_result`).
  Other JSON stays JSON.
- **Rebuilt history:**
  - A step with no result is `running` only in the last turn of a chat with an active run; elsewhere it shows
    `error` with "no result recorded".
  - A turn's reply is the last assistant message with text and no tool calls. Commentary with tool calls is a
    `note` step only.
  - History steps carry `seq` as their position in the turn; note ids are `note-<message row id>`.
- **Events:** `GET /api/chat/runs/{id}/events` also honours `Last-Event-ID`, and `after` must be ≥ -1 (else 422).
- **409 and stop errors:** a 409 from `POST /api/chat/runs` carries `run_id: null` while another start for the same
  chat is still in flight. Hermes' own 409 on stop (`run_not_active`) answers 502.
- **Chat titles:** the gateway's session items carry `last_active` and `preview` (the first user message, cut to 60
  chars plus "..."). The list's fallback title uses `preview`, and the detail uses the first message cut to 80, so
  a long untitled chat's title can differ slightly between the two.

## POST /api/agents/{terminal}/approval
Answers a Hermes approval prompt waiting in an hc (herdr-core) terminal (added 2026-11-13): the Agents view's buttons
and the orchestrator use the same script, `scripts/approve.py <terminal> <choice> --json [--expect=<text>]`, run in a
worker thread with a 20 s timeout. Request: `{"choice": "once" | "session" | "always" | "deny", "expect"?: string}`;
`expect` is the prompt text the operator saw (the row's `activity`; blank is ignored). The script answers only
while that text is on the approval panel, or is still the terminal's status message and names the panel's command.
It checks that the terminal is `blocked` (kind `permission` when reported), finds Hermes' "Dangerous Command" panel on
the screen and the choices it offers, re-checks the status, presses that choice's number key (`hc keys`), then waits
up to 6 s for the prompt to go. Every body is `{ok, terminal, choice, key, state_after, error, reason, offered}`:
- **200** answered (`key` is the digit pressed; `state_after` the status afterwards)
- **400** `reason: usage`: bad or missing choice, or a terminal id outside `[A-Za-z0-9][A-Za-z0-9_.:@-]{0,63}`; nothing runs
- **409** nothing was sent; `reason` is `not_waiting` (not blocked, another kind, finished, unknown, or changed while
  checked), `not_offered` (see `offered`), `no_panel` or `expect_mismatch`
- **502** `hc_error`, `script_error` or `error` (when `key` is set, the key may have been sent)
- **504** `unconfirmed` (key sent, the prompt still showed after 6 s) or `timeout` (over 20 s): check the pane

`scripts/approve.py` exit codes: 0 answered, 1 unexpected error, 2 usage, 3 not waiting, 4 not offered, 5 no panel,
6 expect mismatch, 7 hc error, 8 unconfirmed. `HC_BIN` overrides the hc binary; `machine/t7` ids work only through
the script. Verified live 2026-11-13 on a throwaway Hermes session: Deny from the Agents view (pressed 4, the command
did not run), then the orchestrator approved the next prompt once (pressed 1, the command ran).

## GET /api/office

The company behind the Office view (added 2026-12-26, McNayr Industries part 3): its rooms, its staff and what
each person is doing. Read-only. It joins four things the backend only reads:
- the roster, `company/org.json` in the Heartbeat workspace (`HEARTBEAT_CONSOLE_COMPANY_DIR` overrides the folder),
  written only by `scripts/company.py`;
- the company ledger, `company/ledger.jsonl` (hires, firings, pauses, reviews), appended only by `company.py`;
- dispatch job folders (`~/.hermes/cache/dispatch/*/meta.json`) whose `employee` names a staff member, written by
  `scripts/dispatch.py start <runtime> --as <slug> ...`;
- the live agents snapshot (`/api/agents`): a job's hc terminal is the herdr row whose `name` is the job name.

Body (fixture: `frontend/src/fixtures/office.json`):

```
{ configured, generated_at, setup_hint?, company: {name, ceo, motto} | null, rules: {judge_after, done_hours},
  rooms:     [{id, name, kind: "office"|"boardroom"|"department"|"breakroom", description, head, head_seat,
               projects: [slug], serves_all}],
  staff:     [{slug, name, title, tier: "board"|"management"|"middle"|"employee", room, seat, reports_to_seat,
               reports_to, manager_label, agent_kind: "catalog"|"profile", agent_file, model, hired_at,
               status: "working"|"blocked"|"done"|"error"|"idle"|"paused", activity, job, approval, scorecard}],
  vacancies: [{seat, title, tier, room, reports_to_seat, candidates: [agent file]}],
  alumni:    [{slug, name, title, seat, agent_file, left_at, reason, rehired_at}],
  visitors:  [{id, source, label, state, activity, blocked_kind, terminal}],
  events:    [{at, text, slug}] }
```

- `head` and `reports_to` are staff slugs, or `null` when the seat is vacant (`reports_to_seat: null` means the
  person reports to the CEO; board members advise the CEO). `manager_label` is display text: `"CEO"`,
  `"Owen Mercer, Software Lead"` or `"Software Lead (vacant)"`.
- `job` is the person's newest open job: `{name, runtime, mode, project, lane, task, started_at, finished_at, state,
  agent_id, terminal}`. `task` is the first line of the task, 200 characters at most. `state` is `working`, `blocked`,
  `done` (finished with exit code 0), `error` (another exit code, or the terminal vanished) or `idle`. A job stays
  open until it is closed, reviewed, or finished more than `rules.done_hours` ago. `agent_id` and `terminal` name
  its live herdr row, when there is one.
- `status`: `paused` while the CEO has them paused; otherwise the open job's state, with `done` meaning finished
  and waiting for his review; otherwise `idle`. The Chief of Staff (`agent_kind: "profile"`) is the orchestrator
  profile itself, so her status is `working` while an orchestrator chat run is going.
- `approval` (blocked jobs only) is `{terminal, kind, description, command}`. Answer it with
  `POST /api/agents/{terminal}/approval`, the same as the Agents view.
- `scorecard` (D6) is `{jobs_started, jobs_finished, judge_after, reviewed, accepted_first_pass, first_pass_rate,
  rework, blocked, blocked_rate, median_cycle_minutes, tokens_per_accepted, overrides}`. A rate is `null` until there
  is something to divide. `tokens_per_accepted` stays `null` because per-job tokens are not measured yet. The
  scorecard informs the CEO, and nothing acts on it (D4); he judges after `judge_after` finished jobs.
- `visitors` are live herdr agent terminals (role `agent`, not finished) that no staff job explains, such as the
  operator's own Hermes panes. Claude Code, Codex and Hermes sessions outside Herdr stay on the Agents view.
- `events` are the newest 20, newest first: ledger events (fired, hired, paused, resumed, reviewed) and staff jobs
  starting and finishing, as plain sentences ("Kai Nakamura started a job on console").
- `alumni[].rehired_at` is set when a former employee was hired again.
- No `org.json`: `configured: false`, empty lists and `setup_hint` saying how to start a company
  (`company.py init --name "..."` copies `docs/reference/company/org.example.json`: the 30 seats and names, no
  projects).

## POST /api/office/staff/{slug}/fire, /pause, /resume

The Office view's Fire, Pause and Resume buttons (added 2026-12-26). Only the CEO fires (D4). The backend changes
nothing itself: it runs `scripts/company.py fire <slug> --reason <text> [--stop-live] --json`,
`company.py pause <slug> [--note <text>] --json` or `company.py resume <slug> --json`, in a worker thread with a
30 s timeout, the way approvals run `approve.py`.

Requests: fire `{"reason": string (1 to 500 characters), "stop_live"?: boolean}`; pause `{"note"?: string}`;
resume `{}`. Every body is `{ok, slug, action, message, error, reason}`:
- **200** done; `message` says what happened, for example how many jobs were left to finish.
- **400** `reason: usage`: a slug outside `[a-z0-9-]{1,48}`, or an empty or too-long reason; nothing runs.
- **404** `reason: unknown`: no staff member has that slug.
- **409** `reason: conflict`: already paused, not paused, or already gone.
- **502** `reason: script_error`; **504** `reason: timeout`.
- Any other action word is **404** `reason: unknown`, and nothing runs.

Firing follows the plan's protocol: pause; close the person's live jobs through `dispatch.py close` when
`stop_live` is set, otherwise let them finish (their reports stay in the job folders); move the persona file to
`company/alumni/`; leave the seat vacant with candidates from the bench; record the reason in the ledger. Nothing is
deleted, so the person can be hired again.

## POST /api/office/jobs/{name}/review

The CEO's verdict on a finished staff job, which feeds the scorecard (added 2026-12-26). It runs
`scripts/company.py review <name> <verdict> [--note <text>] --json` the same way as the staff actions. Request:
`{"verdict": "accept" | "rework" | "override", "note"?: string}`. `accept` means the result is good, `rework` sends it
back, and `override` records that he overruled the employee. The body is the same `{ok, slug, action: "review",
message, error, reason}`, where `slug` is the employee whose job it was. Statuses: **200**; **400** `usage` (a bad
job name or verdict); **404** `unknown` (no such job, or not a staff job); **409** `conflict` (the job already has
that verdict); **502** and **504** as above. A reviewed job is no longer open, so the person goes back to `idle`.

## Office additions (2026-12-26 evening)

`GET /api/office` adds, all additive (design `docs/specs/2026-12-26-every-door-name-voice-design.md`):

- `chief_of_staff`: the Chief of Staff's slug (the seat whose role is chief-of-staff), or null.
- `can_start` (with `configured: false`): true when there is no `company/org.json` at all, so the page offers
  "Start my company"; false when the roster exists but cannot be read. The client treats a missing value as
  `!configured`.
- `staff[].conversations[]`: `{kind: "herdr"|"chat", label, state, activity, blocked_kind, terminal, run_id,
  session_id, project, room, space, tab}`. Only the Chief of Staff's list is filled: every Hermes pane in Herdr, plus
  the Console chat while a run is active. Her `status` follows them (working, or needs-you when one waits on him).
- `visitors[]` add `app`, `started_by` (`you` | `chief_of_staff` | `agent`), `project`, `room`, `space`, `tab` and
  `conversation_of` (her slug when the pane is one of her conversations; the page shows those only on her card).
  A pane's project comes from the Lanes join (pins, then space names); its room is the one whose `projects` list
  holds that project. Agent panes he started with a known room are drawn in that room as "Started by you".

## POST /api/office/show/{terminal}

"Show in Herdr". Runs `scripts/lanes.py focus <terminal> --json`, which checks `herdr-app ls` and then runs
`herdr-app do agent.focus --terminal <t>`. It is the only Console call that moves Herdr's focus, and the page calls it
only on his click. 200 `{ok, action: "shown", message, space_id, tab_id, terminal, error, reason}`; 400 a malformed
terminal; 404 not shown (unknown terminal); 503 no Herdr window; 504 timeout; 502 the helper broke.

## POST /api/office/company, POST /api/office/company/rename

Body `{name}`: 1–60 characters after trimming, spaces squeezed, no control characters (the same rule in
`company.py`, the backend and the form). `company` runs `company.py init --name` (409 when a company exists);
`rename` runs `company.py rename --name` (the default motto follows the name, a custom motto stays, the persona files
are rewritten, the ledger records `renamed` with `old_name` and `new_name`). Both answer `{ok, action:
"start"|"rename", message, name, old_name?, error, reason}`; script exit 2→400, 3→404, 4→409, other→502, timeout→504.
`company.py later` (the startup's "not now": marker `company/.name-later`, which `init` removes) has no route; only
the kit's startup line (`scripts/office_name_check.sh` in Heartbeat) reads the marker.

## Voice: /api/voice/* (2026-12-26 evening)

Free parts only: faster-whisper listens on this computer; edge-tts (Microsoft's free Edge voice, needs the internet)
speaks. Settings come read-only from the orchestrator profile's Hermes config
(`$HERMES_HOME/profiles/<ORCHESTRATOR_PROFILE|orchestrator>/config.yaml`, then `$HERMES_HOME/config.yaml`):
`stt.local.model` (default `base`), `stt.local.language` (empty means auto) and `tts.edge.voice` (default
`en-US-AriaNeural`). When Hermes names another provider, the Console still uses the free ones and says so in `notes`.

- `GET /api/voice/status` → `{ready, reason (one sentence when not ready), listen: {installed, engine:
  "faster-whisper", model, language, state: idle|loading|ready|error, downloaded, download_mb, error}, speak:
  {installed, engine: "edge-tts", voice, needs_internet: true}, notes: [str], limits: {max_upload_bytes: 10485760,
  max_seconds: 120, max_speak_chars: 2000}}`.
- `POST /api/voice/prepare` → the same body; loads the listening model in the background (the first use downloads
  it once, about 145 MB for `base`).
- `POST /api/voice/transcribe`: the raw recording as the body (webm, ogg, mp4, wav or mp3) → `{text, language,
  duration_s, dropped}`. `text` is empty when nothing real was heard; `dropped` is true when a Whisper silence
  phantom was removed. One transcription at a time, off the event loop.
- `POST /api/voice/speak` `{text}` → `audio/mpeg` with `Cache-Control: no-store`.
- Refusals are `{error: "<one plain sentence>", reason}`. Transcribe: 400 `empty` | `bad_audio`; 413 `too_big` (over
  10 MiB, counted while reading) | `too_long` (over 120 s); 503 `not_installed` | `not_ready`. Speak: 400 `empty`;
  413 `too_long` (over 2000 characters); 503 `not_installed`; 504 `timeout` (30 s); 502 `offline`.
- Add-ons: `faster-whisper>=1.2.1` and `av>=11,<19` carry platform markers (Linux x86_64/aarch64, macOS arm64 on
  macOS 14+, Windows AMD64/ARM64: where Python 3.14 wheels exist); `edge-tts>=7.0` and `pyyaml>=6.0` install
  everywhere. `av` stays below 19 because faster-whisper 1.2.1 passes `metadata_errors`, which PyAV 19 removed.
  Elsewhere the Console still starts and the status says listening isn't available.
- Verified 2026-12-26 20:31 on the live Console: speak returned 28,944 bytes of MP3, and transcribe gave the sentence
  back word for word in 1.1 s (model warm).

## GET /api/usage?days=N
Tokens, estimated cost and rate limits over the last `N` **local calendar days** (default 7, clamped to 1–90; a
non-integer is a 422). Read-only over `~/.hermes/state.db` (`session_model_usage` ⋈ `sessions`), the Claude Code
transcripts (`~/.claude/projects/**.jsonl`) and the Codex rollouts (`~/.codex/sessions/**.jsonl`), plus
`python -m hermes_bag.cli usage --format json` (Anthropic) and `--runtime codex` for the rate-limit windows.
Cached 30 s per window.
```json
{"generated_at": "...", "window_days": 7,
 "totals":  {"tokens_in": 741075, "tokens_out": 4170499, "cache_read": 572293166, "cache_write": 17755432, "reasoning": 528210,
             "api_calls": 3040, "estimated_cost_usd": 357.378338, "sessions": 47},
 "by_model": [{"model": "claude-fable-5-1", "provider": "anthropic", "source": "hermes", "sessions": 31, "api_calls": 1686,
               "tokens_in": 3062, "tokens_out": 2105953, "cache_read": 295522511, "cache_write": 10829889, "reasoning": 0,
               "estimated_cost_usd": 357.378338, "share_pct": 54.3},
              {"model": "claude-opus-4-8", "provider": "anthropic", "source": "claude_code", "...": "...", "estimated_cost_usd": null, "share_pct": 28.1}],
 "by_day":   [{"date": "2026-11-06", "model": "claude-fable-5-1", "tokens_total": 298435943, "estimated_cost_usd": 302.512994}],
 "by_source": [{"source": "hermes:subagent", "sessions": 21, "tokens_total": 209407625, "estimated_cost_usd": 200.969774},
               {"source": "claude_code", "sessions": 11, "tokens_total": 234991033, "estimated_cost_usd": null}],
 "by_profile": [{"profile": "default", "sessions": 35, "tokens_total": 323392963, "estimated_cost_usd": 357.378338}],
 "rate_limits": {"available": true,
                 "anthropic": {"weekly_pct_used": 41.0, "resets_at": "2026-11-09T09:00:00-05:00", "windows": [{"name": "weekly", "used_percent": 41.0, "remaining_percent": 59.0, "window_minutes": null, "resets_at": "..."}],
                               "plan_type": null, "stale": false, "observed_at": "...", "band": "normal"},
                 "codex":     {"weekly_pct_used": 100.0, "resets_at": "...", "windows": [{"name": "5h", "used_percent": 25.0, "window_minutes": 300, "resets_at": "..."}, {"name": "weekly", "used_percent": 100.0, "window_minutes": 10080, "resets_at": "..."}],
                               "plan_type": "plus", "stale": true, "observed_at": "...", "band": "exhausted"},
                 "raw": {"anthropic": {"... hermes-bag payload ..."}, "codex": {"...": "..."}}},
 "stores": {"hermes": true, "claude_code": true, "codex": true, "antigravity": true},
 "antigravity": {"available": true, "error": null, "totals": {"sessions": 3, "steps": 268},
                 "by_day": [{"date": "2026-11-15", "sessions": 1, "steps": 263}, {"date": "2026-11-18", "sessions": 2, "steps": 5}]}}
```
`by_model[].source` is the **store** (`hermes` | `claude_code` | `codex`); `by_source[].source` is the Hermes platform
(`hermes:cli`, `hermes:matrix`, `hermes:cron`, `hermes:subagent`, `hermes:local`, …) or the other store name.
**Costs are never invented**: `estimated_cost_usd` is Hermes' own stored estimate for Hermes rows and `null` for
Claude Code and Codex rows (those stores carry no pricing) and for Hermes rows whose `cost_status` is `unknown`;
totals sum the known values and are `null` when nothing is known. `rate_limits.anthropic` / `.codex` are `null`
when hermes-bag fails for that runtime (`available` = at least one answered; the API never 500s on it).
**Antigravity** (added 2026-11-18): agy's store holds no token counts, so agy never appears in the token tables or
totals. The separate `antigravity` block counts conversations and their `step_count` per local day instead; each
conversation counts once, on the local date of its `last_modified_time`, and `step_count` is cumulative. An
unreadable store gives `{"available": false, "error": "...", "totals": {"sessions": 0, "steps": 0}, "by_day": []}`,
and `stores.antigravity` says whether `conversation_summaries.db` exists.

## GET /api/lanes
Added 2026-11-18 (`backend/heartbeat_console/lanes.py`): every Heartbeat lane joined to its Herdr space and terminals,
its hermes-bag checkpoint, its open kanban cards and its open dispatch jobs. Cached 5 s; `?fresh=1` recomputes.
```json
{"generated_at": "...",
 "available": {"portfolio": true, "checkpoints": true, "herdr_app": true, "board": true, "dispatch": true},
 "errors": [],
 "lanes": [{
   "lane": "steam", "project": "steam", "name": "Steam", "kind": "main",       // main | side | unattached
   "priority": 5, "status": "active", "home": "~/Projects/steam",  // the project's; null when unattached
   "superseded": false, "quiet": false,
   "space": {"id": "sp43c4...", "name": "Steam", "match": "exact", "tab": null}, // or null; match: pinned|exact|prefix|tokens
   "other_spaces": [],                                                           // [{"id", "name"}]
   "terminals": [{"address": "t1m", "tab": "1", "tab_id": "tb08...", "app": "hermes", "state": "working", "name": null,
                  "activity": "Locked in and encoded ...", "last_active_at": "2026-11-19T19:37:24-04:00"}],
   "state": "working",
   "checkpoint": {"path": ".../checkpoints/steam.md", "created_at": "2026-11-18T14:23:51Z", "age_hours": 0.3,
                  "active_task": "...", "next_step": "...", "blockers": []},  // or null
   "cards": [{"id": "...", "board": "...", "title": "...", "status": "ready", "assignee": null, "priority": 0, "project_slug": "steam", "updated_at": "..."}],
   "jobs": [{"name": "...", "runtime": "claude", "mode": "ask", "cwd": "...", "project": "steam", "lane": null, "address": "t2m", "started_at": "...", "closed_at": null}],
   "resume": {"action": "show", "terminal": "t1m", "hint": "Hermes is working in Steam / 1 (t1m)"}}],
 "spaces_unmatched": [{"id": "spee90...", "name": "Game mode", "terminals": [], "candidates": []}]}
```
- **Terminal activity** (added 2026-11-19, chat auto-check): each terminal also carries `activity` (the agent's own
  status line from `hc`, at most 200 chars, else null) and `last_active_at` (ISO time, else null), joined by terminal
  address from the Herdr source's `hc` rows. `GET /api/lanes/{key}` carries the same.
- **Lanes.** Each portfolio project is a main lane (`lane` = slug). A checkpoint (`<hermes-bag>/checkpoints/*.md`, parsed
  like hermes-bag's `read_lane_entry`) whose lane equals a slug (any case) is that lane's; `<slug>-<topic>` is a side lane
  of the longest such slug (its `name`, `priority`, `home` are the project's); any other is unattached. Order: main lanes
  by `priority` (null last, then name), each followed by its side lanes (newest checkpoint first), then unattached lanes
  (newest first).
- **Spaces** come from `herdr-app ls` (`$HERDR_APP_BIN`, else `herdr-app` on PATH, else `~/.local/bin/herdr-app`). Pins
  in `$HEARTBEAT_CONSOLE_LANES_FILE` (`~/.config/heartbeat-console/lanes.json`, written only by `scripts/lanes.py pin`;
  `{"version": 1, "pins": {"<lane>": {"space_id", "space_name", "pinned_at"}}}`) bind first, as `match: "pinned"`; the
  newest pin wins a contested space, and a pin to a space id that is gone is ignored with an `errors` note. Every other
  space scores against each project (slug and name) and each unattached lane, on `squash` = lower-case letters and digits
  only: 3 `exact` (equal squashes), 2 `prefix` (one starts with the other, which has 4+ characters), 1 `tokens` (one word
  set contains the other and they share a word of 4+ characters). The single best candidate gets the space; a tie, no
  score or an empty squash (`~`) leaves it in `spaces_unmatched` (`candidates` = the tied lanes). A lane's `space` is its
  pinned one, else its best match, else the one with more agents, else the first in herdr-app order; the rest are
  `other_spaces`, and `terminals` lists the terminals of all of them. A side lane shows its project's space; a tab whose
  squash equals the side lane's scopes it to that tab (`space.tab: {"id", "name"}`, the tab's terminals, which leave the
  main lane's list). A pin on a side lane gives it the pinned space.
- **herdr-app down**: `available.herdr_app: false`, an `errors` note `herdr-app: <reason>`, and spaces are rebuilt
  without ids from hc's live terminals (their `<space> / <tab>` labels), so matching still works with `space.id: null`
  (pins then bind by their `space_name`). If hc fails too (`hc: <reason>`), every `space` is null.
- **Fields.** `terminals[].app` is null for a plain shell, else the agent's name; `state` is null or
  `idle|working|done|blocked|error`. Lane `state`: `blocked` > `error` > `working` > `idle` > `done` > `shell` (terminals,
  no status) > `none`. `checkpoint.blockers` = the `- ` bullets under `## Blockers` (`None`, or a bullet that only says
  None, gives `[]`); `age_hours` is rounded to 0.1; `superseded` = the active task starts with `Superseded`. `cards` =
  the project's board tasks not `done`/`archived` (main lane only); `jobs` = dispatch jobs
  (`$HEARTBEAT_DISPATCH_DIR` or `~/.hermes/cache/dispatch`) without `closed_at` whose `lane` is this lane, else whose
  `project` is this main lane's. `quiet` = a main lane with no space, checkpoint, card or job.
- **`resume`** previews `scripts/lanes.py resume`: `show` (the agent it would focus: blocked, working, idle, done, error,
  then no status; Hermes first), `open_tab` (the space has an id), `create_space` (no space), or `null` with the reason
  in `hint`: an unattached lane or no `home` ("... open it yourself"), or herdr-app down ("the Herdr window is not
  running; open it and retry"; `terminal` still names the agent).
- A failing source never 500s: its `available` flag goes false with an `errors` note (`portfolio:`, `checkpoints:`,
  `herdr-app:`, `hc:`, `board:`, `dispatch:`); a malformed pins file means no pins (`pins:`); an unreadable checkpoint
  or job is skipped with a note.

## GET /api/lanes/{key}
`key` is a lane slug, project slug or name, or space name: 1. the lane equal to `key`; 2. else equal squashes with a
lane's `lane`, a main lane's project slug or name, or a main/unattached lane's space name; 3. else a unique lane whose
`lane`, project slug or name squash starts with `key`'s (3+ characters; a main lane hides its own side lanes, so `hermes`
is `hermes-bag`). A tie at the deciding step is ambiguous. `?fresh=1` recomputes the join.
- `200 {"generated_at": "...", "lane": <lane row>}`
- `404 {"error": "lane not found", "reason": "not_found", "candidates": [up to 5 look-alike lanes]}`
- `409 {"error": "ambiguous lane", "reason": "ambiguous", "candidates": ["macro-media", "meridiantechnicalnoc"]}`

## POST /api/lanes/{key}/resume
Request `{"new": false, "focus": true}` (both optional; `new` starts a session even when the lane has an agent, `focus:
false` keeps the operator's current space). Shows the lane's agent in its Herdr space, or starts a Hermes session there
seeded with `resume <project>` (`resume <project>, lane <lane>` for a side lane). The backend resolves `key` against a
fresh join (never the cache) and runs `scripts/lanes.py resume <lane> --row - --json [--new] [--no-focus]` with the row on
stdin, in a worker thread, for at most 20 s, then drops the cached join. The body is always the script's result object
`{ok, lane, project, action, space_id, tab_id, terminal, sent, message, dry_run, argv, error, reason, candidates}`
(`action`: `shown | opened_tab | created_space`, or `found` when `focus: false` and the lane already has an agent:
nothing runs and `terminal` names that agent; `message` is one line for a person). Double-start guard (2026-11-19):
for 90 s after a start, a request without `new` treats the terminal it started as the lane's agent even before
herdr-app detects Hermes there (`shown`/`found`, message "Hermes is still starting in <space> (<t>)…"), and resumes
run one at a time under a lock (503 `unavailable` if another holds it for 18 s; 502 `error` if the lock cannot be
taken: nothing starts):
- **200** done (exit 0)
- **404** `not_found` (the resolver, or exit 2); **409** `ambiguous` (the resolver, or exit 3) or `refused` (exit 4: no
  Heartbeat project with a home folder)
- **503** `unavailable` (exit 5: the Herdr window is not running)
- **400** `usage` (exit 64, or a lane that starts with `-`); `422` for a wrongly typed body
- **502** `error` (exit 1: herdr-app failed; any other exit; no JSON result)
- **504** `timeout` (over 20 s; it may have acted: look at the Herdr window)

Resolver answers (404/409) carry the same keys (`ok: false`, `reason`, `error`, `message`, `candidates`) and run nothing.

## Implementation notes (backend, 2026-11-06)

Additive details of the shipped backend (`backend/`, see `docs/BACKEND.md`); nothing above changed shape.

- `GET /api/health` → `sources` also carries `orchestrator: bool` (chat bridge configured and reachable).
- `GET /api/board` → each task also carries `project_slug` (Heartbeat slug or `null`): the task's kanban
  `workspace_path` under a project home wins, else a board slug equal to a project slug, else `null`.
- `GET /api/agents` Herdr agents also carry `started_at` / `last_active_at` (process-local: first seen by this
  backend / last revision or state change seen; Herdr itself reports no timestamps). Hermes `source` passes
  through Hermes' own values (`cli`, `local`, `matrix`, `cron`, `acp`, `oneshot`, …); `subagent` is reported as
  `delegate`.
- `GET /api/events` first emits `event: hello` / `{"ts", "reason": "connect"}`, then `agents` + `board` ticks
  every 5 s (`portfolio` every 30 s); Herdr socket events push an immediate `agents` (`reason: "herdr"`).
  `?max_events=N` closes the stream after N events (debug/curl aid).
- Error bodies are `{"error": "..."}` with 404 for unknown project/source/agent, 422 for bad query/body,
  503 for the unconfigured chat bridge. `hermes.active` = session not ended and activity within 10 minutes.
- `POST /api/chat` with the live bridge (`docs/ORCHESTRATOR.md`): a request without `session_id` opens a
  new orchestrator conversation and returns its id (`console-<hex>`); send it back to continue. A turn can
  take seconds to minutes (the orchestrator runs tools) — the UI should keep the request open (server
  default 600 s). `503 {"error": "<reason>"}` also covers a configured-but-unreachable orchestrator
  (`health.sources.orchestrator` is `false` then).
- Lists are capped at 50 by default; `?limit=` accepts 1–500.

## Implementation notes (polish, 2026-11-06 evening)

- `GET /api/portfolio` → `mission`, `state_summary`, `resume_steps`, `next_moves` are read from the **full**
  brief sections by the backend's own brief parser. The hermes-bag packet clips every section (mission 350,
  state 500/700, resume/next 500 chars — the drawer showed `…Architecture decided: Her`); it still drives
  project ordering, `mode` and `open_first`, and remains the fallback when a brief cannot be parsed locally.
- `GET /api/agents` Herdr block is **dual-backend**. Primary: **herdr-core** (`hc` 0.1.18, the runtime behind
  herdr-app) over its JSON-RPC 2.0 socket `$XDG_RUNTIME_DIR/herdr-core/default.sock` (`HC_SOCKET_PATH` /
  `HC_SESSION` override). Fallback: the legacy `herdr` 0.9.5 server socket (`~/.config/herdr/herdr.sock`).
  `available` is true when either backend answers; `error` concatenates both errors when neither does.
  hc 0.1.19 (2026-11-09) reports a terminal's `status` as `{"app", "msg", "state"}` instead of 0.1.18's
  bare string; the row's `status`/`state` take `state` from either shape. A `terminal.list` shape the
  source cannot map marks `backends.hc` unavailable (`error: "hc response not understood: …"`) and keeps
  the legacy rows, instead of failing the whole endpoint.
  Additive block fields: `backend: "hc" | "legacy" | null` (where the rows come from first) and
  `backends: {hc: {available, error}, legacy: {available, error}}`.
- Every row keeps the contract shape (`id, name, kind, state, workspace, tab, pane, cwd, last_output`) plus
  additive fields: `role: "agent" | "pane"` (a coding agent runs there vs. any other terminal/pane — the tab
  is never empty while Herdr runs), `backend`, `started_at` / `last_active_at` (ISO; real timestamps from hc,
  process-local best effort for legacy).
  - **hc rows** (every terminal of `terminal.list {all: true}`, live first, most recent activity first, then
    finished ones): `id`/`pane` = terminal address (`t7`); `name` = hc name ∥ `where` label ∥ title ∥ program;
    `program` = foreground program (`hermes`, `claude`, `codex`, `bash`…); `kind` = `program`, shells
    normalised to `"shell"`; `status` = hc's raw OSC 7501 status (`idle|working|done|blocked|error`) or `null`
    when the program reports none; `activity` = the message the agent sends with that status (hc 0.1.19+,
    trimmed, at most 200 chars) or `null`; `state` = `status` or `"unknown"` (never guessed from the screen;
    Hermes sessions report through the `program-status` plugin); `lifecycle` = `live|finished`; `where` =
    herdr-app "space / tab" label (also split into `workspace`/`tab`); `parent` / `children` = terminal
    addresses; `last_output` = last 2 non-empty, non-decorative lines of the visible screen (`terminal.read`
    with `lines: 0`, so the Console never scrolls the operator's full-screen apps). `state: "error"` is a new
    (additive) enum value.
  - **legacy rows**: detected agents from `agent.list` (`role: "agent"`), then every other open pane from
    `pane.list` (`role: "pane"`, `name` = pane label/title else terminal title, `kind` = detected `agent` else
    `"shell"`, `state` = the pane's `agent_status` or `unknown`, `last_output` = last 2 non-empty lines).
  - `?limit=` caps the combined list (hc first); `GET /api/agents/herdr/{id}` resolves hc addresses and legacy
    pane ids alike (`transcript_tail` = the screen for hc, `pane.read recent` for legacy).
- `GET /api/events`: `agents` (`reason: "herdr"`) is published for each hc fact change (`events.subscribe`
  notifications: created/status/finished/…) when herdr-core answers, else for the legacy subscription.

## Implementation notes (usage, 2026-11-06 night)

Additive details of `GET /api/usage` (`backend/heartbeat_console/sources/usage.py`, `docs/BACKEND.md` "usage").

- Extra top-level fields: `window_start` / `window_end` (`YYYY-MM-DD`, first/last local day of the window),
  `timezone` (the zone used for bucketing — `America/New_York` here, resolved from `TZ` / `/etc/localtime`, else the
  fixed local offset) and `stores: {hermes, claude_code, codex}` (which stores exist; all `false` → the UI's
  "No usage stores found" state).
- `totals` also carries `tokens_total` (= in + out + cache_read + cache_write, the same definition as
  `hermes insights`; reasoning is reported separately and not added) and `sessions_without_cost` (sessions that
  contributed no estimate). `by_model` rows carry `tokens_total`; `by_day` rows carry `api_calls`; `by_source` /
  `by_profile` rows carry `store` (by_source only), `api_calls` and `share_pct` (share of window tokens).
- **Day bucketing.** Hermes `session_model_usage` rows are cumulative per session × model × task with no per-call
  timestamps, so a row lands on the local date of its `last_seen` (a session that spans midnight is counted on the
  day it was last active). Claude Code messages use their own `timestamp`; a Codex session lands on the day of its
  last `token_count` event.
- **Claude Code** counts `message.usage` once per `message.id` (streamed transcripts repeat the same id/usage on
  several `assistant` lines), skips all-zero `<synthetic>` messages, and folds `<session>/subagents/*.jsonl` into
  the parent session (same `sessionId`); `provider` is `anthropic`; `api_calls` = distinct messages.
- **Codex** `info.total_token_usage` is cumulative per session: the last snapshot is the session total (never a
  sum); `api_calls` = snapshots whose total grew; `tokens_in` = `input_tokens − cached_input_tokens` because Codex'
  input count includes the cached tokens (so `tokens_total` equals Codex' own `total_tokens`); `provider` =
  `session_meta.model_provider` (`openai`); `model` = last `turn_context.model`.
- **Hermes costs**: stored `estimated_cost_usd` for `cost_status` in {estimated, included, actual, …} (`included` =
  subscription → a known `0.0`), `null` for `unknown`; legacy rows without a status count only a positive stored
  estimate. `source` passes Hermes' own value through (`subagent` stays `subagent` here so the numbers reconcile with
  `hermes insights`' platform table; the agents endpoint still says `delegate`). `by_profile` covers Hermes sessions
  only (`profile_name` NULL → `default`); Claude Code / Codex have no profile.
- **Window**: `days` is clamped to 1–90 (not rejected) and `window_days` reports the effective value; the window is
  calendar days in the local zone ending today, unlike `hermes insights` which uses a rolling `started_at ≥ now −
  N·86400`. Transcripts whose mtime predates the window (minus a day) are not parsed; parsed files are memoised per
  (mtime, size) so warm calls are milliseconds (cold 90-day scan ≈ 0.6–3 s, plus ≈ 1.6 s for the two hermes-bag
  probes, which are memoised 30 s inside the source).
- `rate_limits` blocks are normalised from hermes-bag: `windows[]` (`resets_at` rendered as local ISO whether the
  CLI gave an epoch or ISO string), `weekly_pct_used`/`resets_at` from the `weekly` window, `plan_type`, `stale`,
  `observed_at`, `band` (hermes-bag's decision band), `most_constrained_remaining`, `source`; `errors: {anthropic,
  codex}` carry the failure reason (`null` when fine). The Codex figures come from the newest local rollout's
  `rate_limits` and can be days old (`stale: true`).

## Implementation notes (Antigravity, 2026-11-18)

Additive: `antigravity` in `GET /api/health` `sources`, `GET /api/agents`, `GET /api/agents/antigravity/{id}` and
`GET /api/usage` (`stores.antigravity` + the `antigravity` block). Source: `backend/heartbeat_console/sources/antigravity.py`.

- **Store**: `~/.gemini/antigravity-cli/conversation_summaries.db` (override the directory with
  `HEARTBEAT_CONSOLE_AGY_DIR`): agy's SQLite (WAL) index with one row per conversation in `conversation_summaries`.
  Only these columns are selected: `conversation_id, title, preview, step_count, last_modified_time,
  last_user_input_time, workspace_uris, status, project_id, agent_name, parent_conversation_id, nesting_depth, killed,
  not_fully_idle`. **Never read**: `raw_summary` and `conversations/<id>.db` (protobuf steps, so there are no
  transcripts and no token counts) and `history.jsonl` (prompt history).
- **Strictly read-only**: nothing in `~/.gemini` is written, sidecars included. The URI is
  `file:<db>?mode=ro&immutable=1` when no `-wal` exists, because a plain `mode=ro` reader of a WAL database creates
  `-wal`/`-shm`. When a `-wal` exists it is `file:<db>?mode=ro&readonly_shm=1`. agy is live, or a killed agy left
  its sidecars, and the reader maps the `-shm` read-only. With a live agy it uses the shm agy maintains; with no
  writer SQLite reads the WAL itself into private memory. It never records read marks in, or rebuilds, agy's
  `-shm`. Busy timeout 1 s. Any failure (missing file or table, lock, corruption, a `-wal` without its `-shm`) gives
  `available: false` plus `error` (`"<ExceptionType>: <message>"`), and the other sources are unaffected.
- **Row fields**: `title` = stored title, else `preview`, else `"<agent_name> (subagent)"`, else
  `"agy conversation"`. `title`/`preview` are single-lined and capped at 200 chars (`…`); `preview` is `null` when
  empty. `workspaces` = `workspace_uris` (JSON list of `file://` URIs) percent-decoded to paths; `cwd` = the first.
  `last_active_at` = `last_modified_time` and `last_user_input_at` = `last_user_input_time`, as local ISO
  (nanoseconds dropped; Go's zero time `0001-01-01` = `null`). `started_at` is always `null`: the table has no
  creation time. `status` = `CASCADE_RUN_STATUS_*` lower-cased without the prefix (`idle`, `running`, `busy`,
  `canceling`, `unspecified`; empty → `unknown`). `agent_name`/`parent_id`/`nesting_depth ≥ 1` mark subagent
  conversations. `killed` is agy's own flag.
- **`active`** (best effort): an `agy` process whose command line names the conversation id, or whose cwd is a
  workspace of the newest top-level, not-killed conversation there; or the store says `running`/`busy`/`canceling`
  (or not fully idle) for a not-killed conversation modified in the last 10 minutes. A crashed run keeps
  `RUNNING` forever; the UI shows it as `stale`.
- **Frontend**: Agents view tab "Antigravity" after Codex (state chip, workspace, steps, subagent badge; the detail
  panel says why there is no transcript). Usage view: an "Antigravity" panel with conversations and steps per day,
  outside the token tables. The client fills in `antigravity: {available: false, error: null, sessions: []}` and
  `usage.antigravity = null` for a backend from before this change. Gemini CLI's `~/.gemini/tmp/<project>/chats/`
  is not read.

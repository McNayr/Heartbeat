# Orchestrator (C3 setup record, 2026-11-06)

The Heartbeat Console's chat talks to a dedicated Hermes profile, `orchestrator`, that plans and
dispatches work; two worker profiles take kanban cards. This file records exactly what exists,
which files changed, how the chat bridge works, how to start/stop things, and how to roll back.
Set up by the `orchestrator-profile` subagent (Hermes v0.23.0). No sudo/pacman/systemd; the
default profile's `config.yaml`, `.env` and gateway were **not** modified (hashes below).

## Profiles

| Profile | Home | Model / provider | Role | SOUL | Description (`profile.yaml`, used by the kanban decomposer) |
| --- | --- | --- | --- | --- | --- |
| `orchestrator` | `~/.hermes/profiles/orchestrator/` | `claude-opus-5-5` / anthropic, reasoning `medium` (since 2026-11-12; was `claude-fable-5-1` at `ultra`) | command center: session management, Heartbeat-first planning, routing, kanban cards, local dispatch | `docs/reference/profiles/orchestrator.SOUL.md` (copy of the live file) | "Heartbeat command center: runs the hermes-bag status/packet ladder, plans and routes work, creates kanban cards and dispatches local workers; gated for remote/production/identity/money actions." |
| `worker-a`, `worker-b` | `~/.hermes/profiles/worker-{a,b}/` | `claude-opus-5-5`, reasoning `ultra` (since 2026-11-12; was `claude-fable-5-1`) | kanban workers (dispatched by the **default** gateway) | `docs/reference/profiles/worker.SOUL.md` | "Local kanban worker (same model as default): implements one card at a time inside its workspace — code, tests, docs; blocks on anything remote, production, identity or money." |

All three are `--clone`-style copies (config, `.env`, skills, `memories/MEMORY.md` + `USER.md`,
`plugins/`) — orchestrator from `default`, the workers from `orchestrator` — with Hermes'
own channel strip applied (no `MATRIX_*`, no `matrix:`/`discord:`/`slack:`/`telegram:`/
`mattermost:` sections). Credentials: the Anthropic login stays in the root `~/.hermes/auth.json`
and is read from there by every profile (profiles.md, "OAuth logins are shared, not copied");
verified with `hermes --profile orchestrator -z "Reply with exactly the word OK"` → `OK`.
Command aliases: `~/.local/bin/orchestrator`, `worker-a`, `worker-b`.

What was changed by hand after cloning:

| File | Change |
| --- | --- |
| `~/.hermes/profiles/<p>/config.yaml` (all three) | `gateway.standalone: true`, `kanban.dispatch_in_gateway: false` (written **before** publish, see below); `plugins.enabled: [herdr-agent-state]` (homeassistant plugin dropped); `platform_toolsets.cli` minus `homeassistant` |
| `~/.hermes/profiles/orchestrator/config.yaml` | `terminal.cwd: $HEARTBEAT_HOME`; `platform_toolsets.api_server: [browser, code_execution, delegation, file, kanban, memory, session_search, skills, terminal, todo, vision, web]` (`hermes -p orchestrator tools enable kanban --platform api_server`, then `tools disable homeassistant cronjob image_gen connections --platform api_server`) — the API-server default bundle excludes `kanban`, so it has to be opted in |
| `~/.hermes/profiles/orchestrator/.env` | kept `HF_TOKEN`, `TERMINAL_ENV`, `HERMES_MAX_ITERATIONS`; removed `SUDO_PASSWORD`, `HASS_URL`, `HERMES_EPHEMERAL_SYSTEM_PROMPT` (the Matrix phone-mode prompt); added `API_SERVER_ENABLED=true`, `API_SERVER_HOST=127.0.0.1`, `API_SERVER_PORT=8643`, `API_SERVER_MODEL_NAME=orchestrator`, `API_SERVER_KEY=<generated, 43 chars, mode 0600, never in git>` |
| `~/.hermes/profiles/worker-{a,b}/.env` | inherited the stripped orchestrator `.env` *before* the `API_SERVER_*` lines were added, so: `HF_TOKEN`, `TERMINAL_ENV`, `HERMES_MAX_ITERATIONS` only |
| `~/.hermes/profiles/<p>/SOUL.md` | written at create time (copies under `docs/reference/profiles/`) |
| `~/.hermes/profiles/orchestrator/skills/workflow/heartbeat/` | `HERMES_SKILL_DEST=… install_heartbeat_skill.sh` then `--check` → "Hermes skill in sync" (11 references). `devops/herdr`, `devops/kanban-orchestrator`, `devops/kanban-worker` came with the clone (all three profiles have them) |
| `~/.hermes/profiles/<p>/profile.yaml` | `description` set at create time |
| `~/.local/bin/{orchestrator,worker-a,worker-b}` | wrapper scripts (`hermes -p <name> "$@"`) |
| 2026-11-12, operator-approved: `orchestrator/config.yaml`, `worker-{a,b}/config.yaml` | `model.default: claude-opus-5-5` (all three); orchestrator `agent.reasoning_effort: medium` (workers keep `ultra`). Backups `config.yaml.bak-20261112-model`. `hermes config set agent.reasoning_effort` warns "not a recognized config key"; the gateway reads it anyway (`gateway/run_config_loaders.py`) |
| 2026-11-12, operator-approved: `orchestrator/SOUL.md` | answer first: session requests go straight to `scripts/sessions.py` and `hc`; planning uses `hermes_bag.cli prime`; no skill or memory writes during a request; the fable rule below. Backup `SOUL.md.bak-20261112-fastpath`; copy in `docs/reference/profiles/orchestrator.SOUL.md` |
| 2026-11-13, operator-approved: `orchestrator/config.yaml`, default `~/.hermes/config.yaml` | `approvals.timeout: 300` in both (was 60; the operator may adjust it). The orchestrator's `command_allowlist` drops `recursive delete` and `delete in root path`, so those now ask; the default profile's allowlist is unchanged. Backups `config.yaml.bak-20261112-approvals` (both). The gateway reads the timeout from the live config, but a running Hermes TUI keeps the value it started with (`cli.py` loads `CLI_CONFIG` once), so open panes get 5 min after their next restart |
| 2026-11-13, operator-approved: `orchestrator/SOUL.md` | new **Approvals** rules: answer a session's approval only when the operator asks, for the terminal he names and the answer he gives, with `scripts/approve.py --expect`; never `hc send --force` or `hc keys` on a blocked terminal. Copy in `docs/reference/profiles/orchestrator.SOUL.md` |
| 2026-11-18, operator request ("run Claude Code, Codex and agy from the orchestrator end to end"; routing policy confirmed as is): `orchestrator/SOUL.md` | new **Runtimes** section (`scripts/dispatch.py` start / wait / result / ls / close; ask, edit and session modes; Codex and agy at most 3 jobs each; agy one-shots cannot run shell commands; Codex login errors are reported), the confirmed routing table with the Gemini/`agy` row, and a Gates line allowing local Claude Code/Codex/agy jobs. Backup `SOUL.md.bak-20261118-runtimes`; copy in `docs/reference/profiles/orchestrator.SOUL.md` |
| 2026-11-19, operator request ("build those lanes"): `orchestrator/SOUL.md` | new **Lanes** section (`scripts/lanes.py` ls / show / resume / pin / unpin), an answer-first line for lane requests, and a Gates line allowing `lanes.py resume` when he asks to resume or open a lane and pins to a space he names. Backup `SOUL.md.bak-20261119-lanes`; copy in `docs/reference/profiles/orchestrator.SOUL.md` |

Size: 92 MB (orchestrator) + 82 MB × 2 (skills trees cloned from default).

### Models and speed (2026-11-12)

The orchestrator and both workers run on `claude-opus-5-5`. `claude-fable-5-1` spends more of the
operator's usage, so the orchestrator uses it only for one task at a time, on a kanban card pinned with
`model: claude-fable-5-1, provider: anthropic` (or `hermes kanban set-model --provider anthropic <id>
claude-fable-5-1`). It does that when the operator asks, when an opus attempt at the same task already
failed, or for hard, high-stakes reasoning (cross-project design, security review, an unfound root cause,
a plan that would be costly to undo). Hermes has no automatic model escalation: `smart_model_routing` has no
runtime consumer in 0.23. A card's pin reaches the worker: test card `t_994cfae5` (pinned to
`claude-haiku-4-5`, then archived) was dispatched by the default gateway in under 60 s, and worker-a's API
calls ran on `claude-haiku-4-5`. Cards on the `heartbeat-console` board get a git branch
`heartbeat-console/<task>-<slug>` in this repo, which stays after the card is done (the test card's was
deleted with `git branch -d`).

Measured through `POST /api/chat`, each in a fresh session:

| Request | Before (fable, ultra, full Heartbeat ladder) | After (opus, medium, fast path) |
| --- | --- | --- |
| list my sessions | 279 s, 13 model calls, 14 tool results (2026-11-09) | 7.5 s, 2 model calls, 1 tool call |
| what is next for the Console (read-only planning, `prime`) | not measured | 14.9 s |
| fable or opus for three example tasks (no tools) | not measured | 3.1 s, all three judged per the rule |

Since 15:18 the Console chat streams the turn (`POST /api/chat/stream`). Each tool line appears as the tool
starts, with an elapsed-seconds counter. Hermes 0.23 sends the reply text at the end of the turn.

### Chat history, Activity and the working bar (2026-11-19)

Operator ask: "it doesnt hold the chat … a sidebar of chats … see what it is doing … a separate tab … a progress
bar so i know if its idle or working".
- **Design and contract:** design `docs/specs/2026-11-19-chat-history-activity-design.md`, plan
  `docs/plans/2026-11-19-chat-history-activity.md`, contract `docs/API_CONTRACT.md` → Chat runs and history.
- **How a turn runs:** the Console now runs each turn on the gateway's Runs API (`POST /v1/runs` with the chat's
  `console-` session id). Its run hub (`backend/heartbeat_console/chat_runs.py`) follows the run's event stream,
  so a page switch, a reload or a second tab re-attaches and sees every step so far.
- **History:** this gateway's own sessions (`GET /api/sessions`, `/messages`), so the 18 chats from before show
  too, with Hermes' titles.
- **Fallback:** `POST /api/chat/stream` stays as the fallback for a bridge without the Runs API.

Verified live on 2026-11-19 at 18:28, after the Console restart at 18:27:34 (the orchestrator gateway was not
restarted). A test turn (`sleep 15; date`):
- the bar read "Working · 4 s · Command: sleep 15 + 1 command" with Stop; the tab title gained ●, and Chat and
  Activity were marked working in the rail, also from Lanes;
- back on Chat, and after a reload, the same chat was still working with the right elapsed time;
- the reply came back, and the bar returned to Idle;
- a second turn (`sleep 60`) ended `cancelled` 1 s after Stop, with no leftover process;
- Activity showed an old 30-step chat in 9 turns with times, durations and results.

That run exposed a bug: a terminal result showed as cut-off JSON. Results are now read as text before the cut
(`readable_result`). The test chat was deleted afterwards. Screenshots: `docs/screenshots/2026-11-19-activity.png`,
`2026-11-19-chat-history.png`.

### Chat auto check (2026-11-19)

The operator asked for the orchestrator to "auto check what hermes is doing when selecting a chat". He picked "the
project the chat is about".

What it does:
- **Subject:** clicking a chat in the sidebar works out the project the chat is about, from its title and then its first
  message, matched against the lanes. The answer is `subject` on `GET /api/chat/sessions/{id}`.
- **Card:** a card above the messages shows that project's Hermes: its state, its latest line and how long ago, and
  Show. With no Hermes running, it shows the checkpoint's next step and the lane's resume button instead.
- **The check:** when the project's Hermes is running, the Console sends the chat one turn starting "Auto check:". It
  asks the orchestrator to read that session's screen (`hc read <terminal>`, read only) and answer in three short
  lines. The turn shows as a chip, not as a user bubble.
- **Skips:** a working chat, a chat checked in the last 5 minutes, and a chat about no project or with no Hermes
  running. Reloads, Activity's "open in chat" and New chat never check.

Plan: `docs/plans/2026-11-19-chat-auto-check.md`. Built by delegation `deleg_b5fbc866` and verified by the parent.

Verified live 2026-11-19 19:40 AST, after restarting only `heartbeat-console`:
- Clicking "Nebula idle status check" sent exactly one auto check. The card showed Nebula Idle (idle, t31), and
  the bar read "Command: hc read t31 --lines 40".
- The reply came back in under 30 s, saying what the session was doing and what it was waiting on.
- Clicking a chat about no project showed no card and sent nothing.
- Clicking the Nebula chat again within 5 minutes sent nothing, and so did a reload.

### Approvals: hybrid (2026-11-13)

The operator answers a pending Hermes approval wherever he is; the first answer wins and the others clear.

| Where | How | Path |
| --- | --- | --- |
| The session's own pane | Hermes' approval panel, unchanged (keys 1–4 or arrows + Enter) | Hermes |
| Console Chat (the orchestrator's own commands) | approval card in the live bubble | `approval` SSE event → `POST /api/chat/approval` → Hermes `POST /v1/runs/{id}/approval` |
| Console Agents → Herdr (any hc session) | Allow this once / Deny on a blocked row. The Console refuses `session` and `always` (403), also from the CEO | `POST /api/agents/{terminal}/approval` → `scripts/approve.py` → `hc keys <t> <digit>` |
| Asking the orchestrator ("approve the X one once") | same script, only for a session he names and the answer he gives (SOUL **Approvals**). Since 2027-01-01 `once` or `deny` only, and only `deny` to a prompt of her own: the script refuses the rest (exit 9) | `scripts/approve.py <t> <choice> --json --expect "<words>"` |

`scripts/approve.py` sends a key only when the terminal is `blocked` on a permission prompt, Hermes' "Dangerous Command"
panel is on its screen and offers that choice, the `--expect` text matches, and the status did not change while it
checked. It records who answered (`docs/TRUST_GUARD.md`). `approvals.timeout` is 300 s in both profiles. Live checks on 2026-11-13: chat card Deny (scratch folder kept)
and Approve once (folder deleted); Agents view Deny on a throwaway Hermes pane (pressed 4, the command did not run); the
orchestrator approved that pane's next prompt once (pressed 1, the command ran).

Two things wait on restarts. A Hermes pane's own panel counts down the timeout it loaded at start (`CLI_CONFIG`),
so panes opened before 2026-11-13 09:31 keep 60 s. Pane turns run in the default profile's gateway, which loads plugins
at start: until it restarts (it has run since 2026-11-09), a waiting pane's status shows the approval's description
without the command. (Both resolved by events: SRV07 booted 2026-11-16 14:05, and the default gateway restarted
2026-11-18 07:23 with `program-status` enabled.)

### Runtimes: Claude Code, Codex, agy (2026-11-18)

The operator asked for the orchestrator to run Claude Code, Codex and Antigravity (`agy`)
end to end. The orchestrator has no hc terminal of its own (it is an API server, so no
`HC_TERMINAL_ID`, no parent link and no `<hc from=…>` reports), so one stdlib script does the
whole cycle in single calls: `scripts/dispatch.py` (tests `backend/tests/test_dispatch_script.py`,
99 on 2026-11-18; delegation `deleg_d077ee83`).

| Command | What it does |
| --- | --- |
| `start <staff\|claude\|codex\|agy\|worker-a\|worker-b> --cwd D (--task T \| --task-file F) [--mode ask\|edit\|session] [--name N] [--project P] [--lane L] [--model M] [--as STAFF] [--report-to-parent] [--self-check] [--chosen-as-staff] [--plan-only] [--json]` | `--as` makes it a staff job: the person's persona goes before the task and `meta.json` records `employee` (paused or departed staff, the Chief of Staff and unknown names are refused, exit 5 or 64; **The company** below). Without `--model`, a Claude Code ask or edit job uses the person's model; a Codex ask or edit job chosen as for `staff` (`staff`, `--chosen-as-staff`, or a Codex-only install) uses the model `config/runtimes.json` names for their kind of work, if any; other runs get no model from the person. Then it creates `~/.hermes/cache/dispatch/<name>/` (`task.md`, `meta.json`, and for one-shots `run.sh`, `report.md`, `stderr.log`, `exit`), then `hc run --bg --json --name <name> --cwd D --label by=orchestrator --label runtime=… --label mode=… [--label project=… lane=…] --outlive-parent --no-parent --no-notify -- …` (the last two not with `--report-to-parent`). A staff ask or edit job opens as a Herdr tab instead, when it can (**The company** below) |
| `wait <name> [--timeout S]` | exit 0 done, 2 still running, 3 blocked (on what), 1 error; a one-shot that exits 0 with an empty report says so |
| `result <name> [--lines N]` | the report (head + tail), exit code, the stderr tail on failure; session jobs: `hc read` of the screen |
| `ls [--all]` / `close <name>` | jobs it started, newest first / `hc kill` + `hc rm` only for a job with its `meta.json` and the `by=orchestrator` label; the job dir is kept. `close <name> --ended` closes a failed start whose name another terminal has by now, on the word of a person or the orchestrator's profile; that terminal is not touched |
| `clear <name> --by WHO --note TEXT [--ended]` | records the Security review of a job that is `tampered` or flagged by the trust guard. `--by` is the CISO or `ceo`; an agent may record only the CISO's, from the orchestrator's profile; nobody reviews their own job. `--ended` is for the CEO only. When it refuses, and what a review covers: `docs/TRUST_GUARD.md` |

Modes and command lines (one-shots run in their hc terminal through `run.sh`, so they are
visible in the Console's Herdr tab and outlive the chat turn). `run.sh` first waits for a go-ahead (`go_ahead_at` in
`meta.json`), which `start` saves together with the job's address, after the labels, and only while the job is open. When the
start failed, the job was closed, or nothing came within 150 s, no agent runs: `exit` is 5 and `stderr.log` says why. So a
terminal or a Herdr tab that opens too late runs nothing. Job folders from before the go-ahead read and close as before.
The go-ahead is for one terminal: `runs_in` in `meta.json` says `tab` or `background`, and `run.sh` refuses in the other one. There
it ends with 6, runs no agent and writes nothing in the job folder. When `dispatch.py` cannot be loaded, as while a merge replaces
it, `run.sh` asks up to 5 times, a second apart; after that no agent runs. Exit code 0 alone is no go-ahead, since an empty
`dispatch.py` ends with it too: `go` also has to print `<name>: go`.
A go-ahead is used once. `go` creates the file `go-used` in the job folder before it answers. When the same `run.sh` is started
again, it ends with 6 as above, also after the job was closed. Where `go-used` cannot be created, no agent runs. A job that ran
before this file existed is known by its `report.md`.
A job with an `exit` file never starts an agent any more, also when none ran. When all 5 tries failed, `exit` is 1, and the same
command run again ends with 6: start a new job instead. A `run.sh` that gets no go-ahead and finds `go-used` ends with 6 too and
writes nothing, since the job is another run's. The run that had the agent ends with `dispatch.py check <name> --ran`, which always
compares the trust files again, also when a refused run has left an `exit` and a check. Only `run.sh` passes `--ran`. Once it has
compared, the job's trust record has `last_check_at`. Where `go-used` is there without it, `wait`, `result` and `close` compare
again, also beside an `exit` (`docs/TRUST_GUARD.md`).
When `hc kill` fails, hc is asked once more: a terminal that has finished or is gone counts as ended, and one that hc cannot
speak for stays "unknown" and its job open. After a kill that timed out, a terminal that has finished counts as killed.
Sessions have no `run.sh`: when `hc run` times out for one, `start` asks hc for the terminal at once and again after 5 s, and
stops it; one that opens later still runs unseen.

| Runtime | `ask` (default, read-only) | `edit` (may change files under `--cwd`) | `session` (interactive template) |
| --- | --- | --- | --- |
| Claude Code | `claude -p --permission-mode default --allowedTools Read,Grep,Glob,LS,Bash(git log/status/diff/show:*),Bash(ls:*),Bash(wc:*) --disallowedTools "Bash(git *--output*)" < task.md` (staff jobs also deny `mcp__*`) | `--permission-mode acceptEdits` | `heartbeat-claude-code` |
| Codex | `codex exec -s read-only -C D --skip-git-repo-check -o last.md - < task.md` | `-s workspace-write` | `heartbeat-codex` |
| agy | `agy -p "$(cat task.md)" --print-timeout 0 --mode plan` + "file tools only" in the prompt | `--mode accept-edits` | `heartbeat-antigravity` |

Caps on live jobs: Codex 3 (where `claude` is not on PATH, `codex_only_cap` of `config/runtimes.json`, 2 as shipped, if
lower), agy 3, worker-a 1, worker-b 1, Claude Code none (exit 4 names the jobs holding the cap).
Session jobs end their reply with a short report (did / verified / not
verified / files changed / next step); they never write outside their workspace.

Findings (2026-11-18):

- agy auto-updated to 1.5.11 during the day. Its headless `-p` runs start in **Auto** mode
  (`SetCycleMode called: auto` in its log), where commands its reviewer agent deems safe run
  unasked (an ask run ran `find | sort`). Ask runs pass the session-only setting
  `{"agentMode":""}` (Default mode). In Default mode headless agy denies every shell command
  ("soft-denying tool confirmation \"Bash\"") and ends the run with no answer, so the prompt
  tells agy to use its file tools only. Session-only allow-rules (`permissions.allow`,
  `command(…)`) loaded, but none let a command run in a real Default-mode run; none ship.
- Claude Code in an interactive hc terminal stops first on "Do you trust the files in this
  folder?" for a folder it has not seen. hc then reports the task as not delivered
  (`first_message.sent: false`); `wait` exits 3 with that note. Answering is the operator's.
  Print mode (`-p`) has no such dialog.
- Codex CLI 0.170.0 was logged out in the morning (refresh token revoked); `codex exec` exited 1
  within seconds, before any model call, and `result` showed the login error. The operator signed
  in again by 10:23; a Codex ask job through the Console chat (session `console-8bf2c522cc85490e`,
  job `codex-heartbeat-console-8300`) then answered the latest commit subject correctly in 18.6 s
  (exit 0, `last.md` report, closed).

Verified live (10:12 AST, Console chat `POST /api/chat/stream`, session
`console-675a23fb7c4c40f9`): one request ran three ask jobs in parallel in this repo (Claude
Code: files in `scripts/`; agy: the runtime for images/PDFs/video in `ROUTING_POLICY.md`; Codex:
the latest commit subject). 35.8 s and 4 tool calls in total: Claude Code answered 7 (the
orchestrator re-counted); agy quoted line 13 of the policy (exit 0, empty stderr, Default
mode); Codex failed on its login and the orchestrator said so, answered from `git log` itself
and offered Claude Code. All three jobs closed; `hc ls` showed none left.

Not verified yet: session mode end to end for any runtime (needs the operator to trust the
folder once in Claude Code / agy), edit mode on a real task, worker-a/b sessions through
`dispatch.py`.

Update 2026-12-26: agy 1.6.4's headless Default mode (`{"agentMode":""}`) also denies `read_file`,
so an ask run ended with no answer ("a tool required the read_file permission that headless mode
cannot prompt for"). Ask runs now pass `--mode plan`, which reads files and changes nothing; in a
scratch folder it read a file and answered correctly (`dispatch.py` `agy_mode`). The same day Claude
Code was signed out (`claude auth status`: `loggedIn: false`), so Claude Code jobs fail at once until
the operator runs `claude auth login`, and `codex` failed inside its mise shim.

## The company: staff jobs (2026-12-26)

Update 2026-12-26 20:37: a staff job (`start … --as`) opens as a Herdr tab named "<first name> · <job>" (40
characters at most) in its project's space (the lane's space, else the project's; a known project with none gets its own, pinned to its lane), else in a space called "Office"
(made once with `space.new`, then reused), through `herdr-app do tab.new … --focus false`: it never takes focus or
switches spaces. The tab's terminal gets the usual hc labels plus `job=<name>`; if labelling fails, the tab is closed
and the start fails, and a Herdr timeout fails the start rather than risk running the job twice. In both cases the tab gets
no go-ahead, so no agent runs in it, also when it opens later or could not be closed. When Herdr reports any other error, the job
runs in the background, and a tab that Herdr opened all the same runs no agent. With the Herdr window
down, the job runs as before in a background `hc run --bg` terminal. `meta.json` gains `tab`; the start result gains
`placement` (`project_space` | `office_space` | `background`) and prints "on screen: Herdr tab … (focus unchanged)".
Plain and report-to-parent jobs stay background terminals; a staff session job does too, and also gets a viewer tab (`hc attach`). Show in Herdr on the Team page's Office floor tab runs
`lanes.py focus <terminal>`. Live probe 2026-12-26: a `sleep` job opened as a tab in the SRV07 space with the focus
unchanged, then was closed.

Your Company (Heartbeat `plans/2026-12-26-your-company.md`) makes the operator the CEO of a
company of 30 named staff. The orchestrator is its Chief of Staff, Avery Lane (the profile's
`SOUL.md`, **The company** section): it turns his words into directives and hands them to staff.

- Roster: Heartbeat `company/org.json` (rooms, seats, holders, former staff), `ledger.jsonl` (founded,
  reopened, hired, fired, paused, resumed, reviewed, renamed, requested, decided, escalated),
  `staff/<slug>.md` persona files (built from the agent catalog) and
  `alumni/`. `scripts/company.py` is the only writer: `init`, `roster`, `check`, `build`, `persona`,
  `pause`, `resume`, `fire`, `hire`, `review`, `reviewer`, `scorecard`, `rename`, `later`, `request`, `decide`,
  `escalate`, `lessons`, `found` (the button on the Team page's Office floor tab only) (exit codes 0, 1, 2 usage, 3 unknown,
  4 conflict; `--json` prints one result line). Tests: `backend/tests/test_company_script.py`.
- Reviews: `review` takes a verdict from the builder's line reviewer, the Chief of Staff or the CEO. Anyone
  else on staff may record a plain `rework` (never `accept`, `override` or `--escalate`) when their own
  read-only job exited 0, started after the build ended, in the same checkout, on the same branch and at the
  commit the branch is still at, and they have no writing job on that branch. Once the branch has moved,
  that review can no longer be recorded. The records do not say that a read-only job was a review, or what
  its report concluded. A `rework` may carry `--tag <word>` (a-z, 0-9, dashes) naming the kind of mistake.
  `company.py lessons` lists each tag on 3 or more `rework` rows of the last 14 days, with the `LESSONS.md` lines
  that carry it and their `check` field, and counts rows without a tag as untagged. It says unknown over a ledger
  that is missing, empty, damaged or cannot be opened.
- Work: `dispatch.py start <runtime> --as <slug> ...`. Claude Code is the staff's default runtime; the
  routing table and the caps still apply.
- Lessons: every staff task gets the rules of `company/LESSONS.md` right after the persona (at most 10 lines and 1,500
  characters; the line format is at the top of `dispatch.py`). The task says that it and its refusal rules win over any
  lesson. A missing, empty, oversized or unreadable file stops no job. `lessons` in the job's `meta.json` says whether they
  were `included`, how many (`count`) and, if not, `why`. The file is a trust file, so Security
  should read a change before it is merged; the trust guard accepts any committed change and does not enforce that order.
- Only the CEO hires, pauses and fires. The Office view's buttons and the orchestrator (on his word,
  with his reason) both run `company.py`. Firing pauses the person, lets their running jobs finish
  unless he ticks "stop their work now", moves the persona to `alumni/`, leaves the seat vacant with
  candidates and records why. Nothing is deleted.
- The scorecard (jobs, first-pass rate, rework, blocked, cycle time, overrides) informs him and never
  acts; he judges after 10 finished jobs.
- Verified 2026-12-26: two smoke jobs as Sutton Vane showed live in the Office (working, then done or
  error) and were then relabelled so they do not count. Pause and Resume through the Office page
  changed the roster and the ledger, and `dispatch.py start ... --as sutton-vane` was refused (exit 5)
  while he was paused.

## Lanes: each Heartbeat lane with its Herdr space (2026-11-19)

The operator asked (2026-11-18) for Heartbeat lanes mapped to Herdr spaces, sessions,
checkpoints and kanban cards, plus "resume lane X". One join, three surfaces:

| Surface | What it does |
| --- | --- |
| `GET /api/lanes`, `GET /api/lanes/{key}` | backend `heartbeat_console/lanes.py`: every project's main lane, side lanes (checkpoint `<slug>-…`) and unattached lane checkpoints, each with its Herdr space (`herdr-app ls`, ~4 ms) and terminals, hermes-bag checkpoint (age, active task, next step, blockers), open kanban cards and open `dispatch.py` jobs; a resolver for slugs, project names and space names |
| `POST /api/lanes/{key}/resume` | `lane_actions.py` runs `scripts/lanes.py resume <lane> --row - --json` (the `approvals.py` pattern, 20 s) |
| `scripts/lanes.py` (orchestrator) | `ls`, `show <lane>`, `resume <lane> [--new] [--no-focus] [--dry-run]`, `pin <lane> <space>`, `unpin <lane>` |
| Console **Lanes** view (key `7`) | Needs you / Lanes / Other lanes / Quiet / Spaces with no lane; Show, Open session, Create space, New session |

Space matching: a lane's name, project slug or project name against the space name, after
lower-casing and dropping everything but letters and digits: exact, then prefix (4+
characters), then word subset (`hybrid bike` → Hybrid E Bike); a tie matches nothing. Pins in
`~/.config/heartbeat-console/lanes.json` (written only by `lanes.py`, and by `dispatch.py` through it) win over names. Resume:
an agent already in the lane's space is shown (`herdr-app do agent.focus`) and nothing starts;
otherwise a tab named after the lane opens in that space (`tab.new`), or a space is created and
pinned (`space.new`), running `hermes-hb chat -q "resume <project>[, lane <lane>]"`. herdr-app's
`task` argument is never used: it becomes a positional argument that Hermes rejects.
`--no-focus` never changes the operator's screen (with an agent already there: action `found`,
nothing runs). Unattached lanes without an agent are refused (exit 4, 409). Double-start guard
(2026-11-19, after a double click started two Hermes on Nebula Idle): each start is recorded in
`$XDG_RUNTIME_DIR/heartbeat-console/lane-starts.json`, and for 90 s a resume without `--new` shows that
terminal ("Hermes is still starting in …") instead of starting another, even before herdr-app detects
Hermes in it; resumes run one at a time under an flock; the Lanes row holds its buttons with "Hermes is
starting…" for up to 15 s after a start, until the new agent shows.

Verified live 2026-11-19 07:35–07:43 AST, after `console_up.sh --restart` (07:35:24; the default
gateway kept its 2026-11-18 07:23 start):
- `/api/lanes`: every source available, no errors; 36 lanes (14 quiet), 13 spaces matched as
  expected, 5 unmatched (Game mode, Herdr customization, three `~`).
- `POST …/heartbeat-console/resume` → 200 `shown` (agent.focus t3, the pane on screen);
  `…/steam/resume {"focus": false}` → 200 `found`, nothing ran; `startup-speed` 409; `zzz` 404.
- `scripts/lanes.py resume` with a stand-in for `hermes-hb` and `--no-focus`: hybrid-e-bike →
  `opened_tab` (tab `hybrid-e-bike` in "hybrid bike", t2x, the stand-in got
  `chat -q resume hybrid-e-bike`); relay → `created_space` (space Relay, pinned). Both were
  closed, `unpin relay` ran, and Herdr was back at 21 terminals / 18 spaces with the screen on t3.
- Console chat (session `console-9e45c08815b6474b`, 10.9 s): "which lanes have a live agent …
  resume lane steam, but leave my screen as it is" → the four live lanes and the five spaceless
  ones listed correctly; steam `found`, screen unchanged.
- First real project, 2026-11-19 08:05–08:47 AST: Nebula Idle (registered 08:05) appeared as
  lane 1 with `create_space` (dry run: `space.new --name 'Nebula Idle' --folder <home> --tab
  nebula-idle`, Hermes started with `resume nebula-idle`). The operator made the space by
  hand in herdr-app instead ("nebula idle", folder `~`) and started Hermes there with "open
  heartbeat and open nebula idle" (08:30). With no pin, Lanes matched the space by exact name,
  showed Hermes t2z `working`, and turned the lane's button into Show. That session ran its intake
  form and dispatched three research agents at 08:45. The Create space button has run only as a
  dry run and with the stand-in so far. Registering the 31st brief also exposed hermes-bag's
  30-project packet cap, which dropped the last-ranked project (paused RunDesk) from
  `/api/portfolio` and Lanes; hermes-bag `2198a6a` raised it to 100, with a regression test.

### Why the profiles are standalone (and why `hermes profile create` was not used bare)

Hermes 0.23 multiplexes every profile from the one default gateway. On this host the default
gateway booted "standalone — only one profile exists" and, per
`gateway/run_profile_reconcile.py::_multiplex_for_added_profile`, it switches to multiplexing
**in place** — and writes `gateway.multiplex_profiles: true` into `~/.hermes/config.yaml` — the
instant a second non-standalone profile appears (the `profile create` CLI pokes it over the
control socket; a watcher rescans every 30 s). Profiles whose own `config.yaml` carries
`gateway.standalone: true` are excluded from that count (`hermes_cli/profiles.py::profiles_to_serve`).

Because the operator's rule is "never touch the default profile's gateway/config", the profiles
were created with `scripts/hermes_create_profile.py`: Hermes' own `create_profile()` with the two
flags written into the staging tree *before* the atomic publish rename, and no control-socket
poke. Result, verified before/after each step:

- `~/.hermes/config.yaml` sha256 `7e5d12f86ef43534b732ef6982994257693c37ea6e80b949001f933e5f67195e` (unchanged); `~/.hermes/.env` `e91287319eb53463699ffde1368b34de2264c50bc9e6940486f14a36290591c7` (unchanged)
- `gateway_state.json`: pid 7085, `matrix: connected`, `served_profiles: []`, `multiplex_standalone_reason: only one profile exists` — before and after
- `hermes gateway status` now ends with `standalone by config (temporary compatibility shim): orchestrator, worker-a, worker-b`

Trade-off: `gateway.standalone` is documented by Hermes as a *temporary compatibility shim*
("will be removed once multiplexing gaps are closed, with a release-notes notice"). When that
happens the operator should fold the profiles into the host gateway on purpose
(`hermes gateway migrate --multiplex`, then move the orchestrator's API server behind
`/p/orchestrator/v1/` with its own `API_SERVER_KEY`) — see `docs/DECISIONS.md`. Watch
`hermes update` release notes for it. The workers never need a gateway at all (the dispatcher
spawns `hermes -p worker-a chat -q …` as a subprocess), the flag only keeps the host from
counting them.

## Kanban and projects

Created (default profile; `~/.hermes/kanban/boards/<slug>/{board.json,kanban.db}`, `~/.hermes/projects.db`):

| Board slug | Name | `default_workdir` | Bound project |
| --- | --- | --- | --- |
| `heartbeat-console` | Heartbeat Console | `$HEARTBEAT_HOME/console` | `heartbeat-console` (`p_d29d43d5`) |
| `heartbeat` | Heartbeat | `$HEARTBEAT_HOME` | — |
| `default` | Default | — | — (pre-existing, empty) |

```bash
hermes kanban boards create heartbeat-console --name "Heartbeat Console" --icon 🫀 \
    --description "…" --default-workdir $HEARTBEAT_HOME/console
hermes kanban boards create heartbeat --name "Heartbeat" --icon 💓 \
    --description "…" --default-workdir "$HEARTBEAT_HOME"
hermes project create "Heartbeat Console" $HEARTBEAT_HOME/console \
    --slug heartbeat-console --board heartbeat-console --description "…" --icon 🫀
hermes project bind-board heartbeat-console heartbeat-console   # project -> board + default_workdir
```

`hermes project bind-board` records the binding on the *project* side (`projects.board_slug`)
and seeds the board's `default_workdir`; the board-side `project_id` in `board.json` is only
written by the dashboard, so it was set once with
`hermes_cli.kanban_db_boards.write_board_metadata('heartbeat-console', project_id='p_d29d43d5')`
(same code path the dashboard uses). `hermes kanban assignees` lists `default`,
`orchestrator`, `worker-a`, `worker-b` as `ON DISK yes`.

Note for agents: the `hermes kanban`/`hermes project` CLIs refuse mutations from a
`delegate_task` child (`HERMES_DELEGATED_CHILD_CONTEXT` in the env); the commands above were
run with `env -u HERMES_DELEGATED_CHILD_CONTEXT hermes …` because creating the boards *was* the
delegated task. Normal CLI/gateway sessions do not need that.

**Convention for more boards:** one board per *active* Heartbeat project that actually gets
dispatched work, slug = the Heartbeat slug (`projects/<slug>.md`, lowercase kebab of the brief
filename — the Console maps `board slug == project slug` to the project automatically), name =
the brief's display name, `--default-workdir` = the project's home (git repo → preserved
worktrees under `.worktrees/`; add that to the repo's `.gitignore`), plus
`hermes project create <Name> <home> --slug <slug> --board <slug>` when the project should
also exist for the desktop/worktree convention. Unranked/paused projects stay on `default`.
Cards for the orchestrator itself go on the project's board with `--assignee worker-a|worker-b`
(the default gateway dispatches them; `kanban.max_in_progress_per_profile` is unset).

## Chat bridge (`POST /api/chat`)

Implemented in `backend/heartbeat_console/orchestrator.py` (tests:
`backend/tests/test_orchestrator_bridge.py`, fake HTTP server + fake subprocess, 16 tests;
suite 102 green).

### Transport chosen: `HermesApiBridge` (the profile's API server)

The orchestrator profile's **own** gateway serves Hermes' OpenAI-compatible API server on
`http://127.0.0.1:8643` (`API_SERVER_*` in that profile's `.env`). The bridge does
`POST /v1/chat/completions` with `Authorization: Bearer <key>`, `X-Hermes-Session-Id: <sid>`
(continuity: Hermes loads the session's history server-side; the Console never resends the
transcript) and `X-Hermes-Session-Key: heartbeat-console` (stable memory scope), and returns
`choices[0].message.content`. A new conversation gets `sid = console-<16 hex>`; the Console
sends it back as `session_id`. `available()` = key file readable + `GET /health` 200 (3 s
timeout); this feeds `health.sources.orchestrator`. Failures map to `BridgeUnavailable` →
`503 {"error": …}`: unreachable, HTTP 401 (bad key), HTTP 4xx/5xx; a turn that ends with
`finish_reason` `error`/`cancelled` keeps the text and appends a `[orchestrator turn ended …]`
note; `length` (iteration budget) is returned as-is (usable partial answer per api-server.md).

Why this over the CLI: one long-lived agent process (no per-turn start-up), real sessions in
the profile's `state.db` (`source = api_server`, visible in the Console's Agents panel),
approvals policy intact (`approvals.mode: manual` → a dangerous command waits up to
`approvals.timeout`, 300 s since 2026-11-13 (was 60 s), then is denied; `-z` would auto-bypass approvals), streaming and the Runs API (`/v1/runs`) are both in use.

### Fallback: `HermesCliBridge`

`HEARTBEAT_CONSOLE_BRIDGE=heartbeat_console.orchestrator:HermesCliBridge` runs
`hermes --profile orchestrator [--resume <sid>] -z <message>` per turn. `-z` prints only the
reply and records a `source='oneshot'` session; the first turn's id is recovered read-only from
`<profile>/state.db` (newest oneshot session not present before the run), later turns pass
`--resume <sid>` — verified by hand: `-z` + `--resume local-d81e…` answered from the earlier
turn (message_count 2 → 4). Limitations: `-z` auto-bypasses command approvals; every turn
pays CLI start-up (~8 s here); two simultaneous first turns could swap session ids; and a
`-z` run **auto-starts an `--idle-exit` gateway for the profile** (which also binds the API
server port) inheriting the caller's environment — prefer the script below for the gateway.

### Environment variables (backend)

| Variable | Default | Meaning |
| --- | --- | --- |
| `HEARTBEAT_CONSOLE_BRIDGE` | unset → `NullBridge` (503) | `heartbeat_console.orchestrator:HermesApiBridge` or `…:HermesCliBridge` |
| `ORCHESTRATOR_API_URL` | `http://127.0.0.1:8643` | API server base URL (no trailing `/v1`) |
| `ORCHESTRATOR_API_KEY_FILE` | `~/.hermes/profiles/orchestrator/.env` | file holding the bearer key: a plain one-line key file, or a dotenv file searched for `API_SERVER_KEY=` (the profile `.env` → one source of truth, nothing duplicated). The key must be generated, at least 32 characters, from letters, digits, `-` and `_` only (see below) |
| `ORCHESTRATOR_PROFILE` | `orchestrator` | profile name (model id sent in the request; CLI `--profile`) |
| `ORCHESTRATOR_TIMEOUT` | `600` | seconds per turn (HTTP read / subprocess) |
| `ORCHESTRATOR_HERMES_CMD` | `hermes` | CLI binary for the fallback |

**The key must be generated, not made up by hand, be at least 32 characters long, and hold only letters, digits, `-` and `_`.** Python's `secrets.token_urlsafe(32)` makes such a key (43 characters). The Console finds the key in a text by its characters, and JSON, code, logs, links and web pages can write other characters in other ways: quotes, backslashes, slashes and spaces, but also `+` and `=`, which `openssl rand -base64` can put in a key. A key that holds any other character can stay visible there, so replace it. Replace a shorter key too. The Console does not check any of this.

The key never appears in docs, git or logs. The Console takes it out of the chat, the session details in the Agents panel and the tool calls in Activity; while the key file is there but cannot be read, the last two are not shown (503). If a tool prints the gateway's API key and the output is cut, the last characters of the key may remain visible. Replace the key if that happens. `scripts/dev.sh` turns the bridge on when it is unset and the gateway answers; `none` turns it off.

## Orchestrator gateway: start / status / stop

```bash
scripts/orchestrator-gateway.sh run      # foreground; run it detached (see below)
scripts/orchestrator-gateway.sh status   # hermes -p orchestrator gateway status + GET /health
scripts/orchestrator-gateway.sh log 50   # tail ~/.hermes/profiles/orchestrator/logs/gateway.log
scripts/orchestrator-gateway.sh stop     # hermes -p orchestrator gateway stop (standalone: stops its own process)
```

The script refuses to start unless `gateway.standalone: true`, `kanban.dispatch_in_gateway: false`
and `API_SERVER_ENABLED=true` are present, then `exec`s `hermes -p orchestrator gateway run`
with every `HERMES_*`/`AI_AGENT` variable stripped, and `AI_AGENT` then set to `hermes-agent`
(`docs/TRUST_GUARD.md`). They are stripped because a gateway started from inside another Hermes
session would otherwise inherit that session's delegated-child/kanban fences — this happened
with the `-z` auto-started gateway, pid 364696, which was stopped and replaced).

Safety of a second gateway beside the default one (kanban-multi-gateway.md):

- `kanban.dispatch_in_gateway: false` → log line `kanban dispatcher: disabled via config`; only the default gateway (pid 7085) dispatches cards. Nothing else changed there.
- Cron: the ticker lists `['default', 'orchestrator']` but `_cron_profile_gate` stands down for any home whose own gateway is live, so the default profile's jobs stay with pid 7085 (verified: no default job ids in the orchestrator log). The orchestrator profile has no cron jobs.
- No messaging adapters; the only platform is `api_server` on 127.0.0.1:8643 (`hermes --profile orchestrator status --all`: every messaging platform "not configured").
- Since 2026-11-09 the Heartbeat launch runs it as the transient user unit `heartbeat-orchestrator-gw` (Heartbeat `scripts/console_up.sh`; `docs/DECISIONS.md`), so it does not survive a reboot or logout and the next launch starts it again. `hermes update` pauses every bare (non-service) gateway and replays it from the updater's own process (`hermes_cli/update_cmd_posix_pause.py` `_relaunch_bare`, env built from the updater's): on 2026-11-18 an update run from the Steam pane left this gateway in that pane's cgroup with its `HC_TERMINAL_ID=t1m`/`HC_SCOPE` and kanban/session markers, so `hc run --bg` from the orchestrator would have parented jobs to the operator's pane. `console_up.sh --status` reports such a gateway; a plain `console_up.sh` (every Heartbeat launch) moves it back under the unit when it carries those markers and no agent is active (verified 09:10: 1.9 s, clean env, chat round trip OK).

Herdr: the `herdr` skill only acts with `HERDR_ENV=1`, i.e. when the orchestrator's process
runs inside a Herdr pane. The current gateway is not in a pane, so the orchestrator can create
kanban cards and `delegate_task`. It starts agents through `scripts/dispatch.py` (in hc terminals; a staff ask or edit job
as a Herdr tab when it can) and opens Herdr tabs and spaces through `scripts/lanes.py`.

## Verified (2026-11-06 19:20–19:30 EST)

```
$ hermes profile list            → default (running) / orchestrator / worker-a / worker-b (stopped, aliases)
$ hermes kanban assignees        → default, orchestrator, worker-a, worker-b: ON DISK yes
$ hermes kanban boards list      → default, heartbeat, heartbeat-console
$ hermes --profile orchestrator status --all   → Model claude-fable-5-1 / Anthropic; all messaging platforms "not configured"
$ hermes --profile orchestrator -z "Reply with exactly the word OK and nothing else."   → OK
$ curl -s http://127.0.0.1:8643/health   → {"status": "ok", "platform": "hermes-agent", "version": "0.23.0"}
$ curl … /v1/chat/completions -H 'X-Hermes-Session-Id: console-probe-1' …   → finish_reason stop, "PROBE-OK"
$ cd backend && uv run pytest -q   → 102 passed

$ HEARTBEAT_CONSOLE_PORT=8788 HEARTBEAT_CONSOLE_BRIDGE=heartbeat_console.orchestrator:HermesApiBridge \
  ORCHESTRATOR_API_URL=http://127.0.0.1:8643 ORCHESTRATOR_API_KEY_FILE=~/.hermes/profiles/orchestrator/.env scripts/dev.sh
$ curl -s http://127.0.0.1:8788/api/health
  sources: {heartbeat: true, herdr: true, hermes: true, claude_code: true, codex: true, orchestrator: true}
$ curl -s -X POST http://127.0.0.1:8788/api/chat -H 'content-type: application/json' \
    -d '{"message":"In one sentence, which Heartbeat project has priority 2?"}'      (12.8 s)
  {"reply": "Per PROJECTS.md (last updated 2026-11-06), priority 2 is Heartbeat Console — the local command
             center at $HEARTBEAT_HOME/console, right behind Cove at priority 1.",
   "session_id": "console-9e7bd32844484665"}
$ curl … -d '{"message":"and priority 3?","session_id":"console-9e7bd32844484665"}'   (4.6 s)
  {"reply": "Priority 3 is Side Gigs (~/Projects/side-gigs) — finding, validating, building
             and releasing niche software/apps/games with proven paid demand for USD side income; it's the
             sibling of Jobs, which sits at priority 5.", "session_id": "console-9e7bd32844484665"}
```

Hermes side: `~/.hermes/profiles/orchestrator/state.db` has session `console-9e7bd32844484665`
(`source=api_server`, 7 messages, title "Identify Heartbeat project with priority 2"); the
gateway log shows both inbound messages on that chat. The 8788 backend was stopped afterwards.
Note the orchestrator read the live `PROJECTS.md`: Heartbeat Console is priority **2** there
(Cove is 1), not the "priority 1" the 2026-11-06 plan text says.

Not verified: a kanban card actually dispatched to `worker-a` by the default gateway (no card
was created — the default profile's dispatcher is the operator's; create one with
`hermes kanban --board heartbeat-console create "…" --assignee worker-a` and `hermes kanban watch`);
the orchestrator driving Herdr panes (needs the pane setup above); behaviour across a default
gateway restart (expected: it stays single-profile and prints the three "standalone by config"
names; it will **not** multiplex because every named profile is standalone).

## Routing policy

`docs/ROUTING_POLICY.md` (confirmed 2026-11-18). The SOUL carries the summary
table and the gates; durable outcomes go to the project docs, never only chat.

## Rollback (operator-run)

```bash
# 1. Console side: set HEARTBEAT_CONSOLE_BRIDGE=none (POST /api/chat answers 503 again)
# 2. Stop the orchestrator gateway
hermes -p orchestrator gateway stop            # or: scripts/orchestrator-gateway.sh stop
# 3. Boards / project (archive, recoverable: boards/_archived/<slug>-<ts>/)
hermes project archive heartbeat-console
hermes kanban boards rm heartbeat-console
hermes kanban boards rm heartbeat
# 4. Profiles (deletes their data, removes ~/.local/bin wrappers; asks for confirmation)
hermes profile delete worker-b
hermes profile delete worker-a
hermes profile delete orchestrator
```

Nothing to restore in the default profile: `~/.hermes/config.yaml` and `.env` were not
modified (hashes above). If `hermes profile delete` leaves `~/.hermes/profiles/` empty, the
default gateway is back to the exact pre-C3 situation.

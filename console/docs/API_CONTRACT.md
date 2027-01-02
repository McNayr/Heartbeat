# Heartbeat Console — API Contract v1

Backend binds `127.0.0.1:8787`. All endpoints are read-only except `/api/chat`, `/api/chat/stream`,
`/api/chat/approval` and `/api/agents/{terminal}/approval` (the last two answer pending Hermes approvals; added 2026-11-13),
and `POST /api/lanes/{key}/resume` (shows a lane's agent, or starts Hermes in its Herdr space; added 2026-11-18).
Every response carries `generated_at` (ISO-8601) where data is derived. Shapes
below are the contract between `backend/` and `frontend/`; both sides test
against fixtures that match these shapes (`docs/reference/fixtures/*.json`).

## Host and Origin checks (every request, added 2027-01-01)

The Console answers only requests whose `Host` is one of its own addresses: `127.0.0.1`, `localhost` or `[::1]` on its
port. A development Console also answers on the ports `HEARTBEAT_CONSOLE_DEV_PORTS` names (none by default since
2027-01-02): `npm run dev` and `vite preview` proxy `/api` and keep their own Host. A
`POST`, `PUT`, `PATCH` or `DELETE` (and a websocket) must also carry an `Origin` from those addresses (`http://...`),
or, without an Origin, a `Referer` from them; any request that carries an Origin must carry an allowed one. Anything
else is `403 {"ok": false, "error": "...", "message": "...", "reason": "host_not_allowed" | "origin_not_allowed" |
"origin_missing"}`. This stops a web page in the browser from driving the Console (cross-site POST) or reading it
(DNS rebinding). The browser sends these headers itself; a script that POSTs must send
`Origin: http://127.0.0.1:8787`. Settings: `HEARTBEAT_CONSOLE_ALLOWED_HOSTS`, `_ALLOWED_ORIGINS`, `_DEV_PORTS`
(`docs/BACKEND.md`).

## The chat gateway's key (added 2027-01-02)

The Console knows the key of the chat gateway (`ORCHESTRATOR_API_KEY_FILE`), and a session, terminal or record can quote
it. It is taken out of `/api/agents` and its details, `/api/tool-calls`, `/api/office`, a job's report, `/api/runs`,
`/api/today`, `/api/today/overview`, `/api/portfolio`, `/api/projects/{slug}` and its `/context`, `/api/progress`,
`/api/board`, `/api/lanes`, `/api/feed`, `/api/handoffs`, `/api/briefing`, `/api/health/checks`, the result of an approval and the
answers of the buttons that pass on a script's message (`POST /api/lanes/{key}/resume` and the Office's `POST` routes):
`[redacted]` stands in its place. In the vault's answers it is `‹masked: gateway key›`; a line
that also holds another secret, or spells the key with escapes, can be hidden whole, and a note with the key in its name
is left out.

No key file, or a file without a key, means there is nothing to take out. A file that is there but cannot be read is not
"no key", and nor is a damaged one (a byte that is not UTF-8, or a NUL, in the key; or anywhere in the file when no key
is found, as in UTF-16): any text may then hold the key.
- These answers are then **503** `{"error": "<what is not shown, and why>"}`.
- `/api/briefing`, `/api/health/checks` and the result of an approval stay, without the texts taken from records: see
  their sections. In the first two such a text reads `(withheld: the chat gateway's key file cannot be read)`.
- The buttons' answers stay too, with their status, `ok`, `action`, `reason`, ids and job names: `message` (and `error`,
  when there is one) says that it was done, or that it did not report success and may still have acted (check before
  trying again), and that the text is withheld; other texts are null or empty.
- The vault's lists answer `available: false` with the `reason`, and a single note is **503** `{"error"}`.

## Which notes the Vault page lists (added 2027-01-02)

A note whose path, bare file name or the name of any folder it is in looks like a secret is left out of
`/api/vault/tree`, `/search` and `/related`, and `/api/vault/note` answers **404** for it, as for a missing note. The
live views, `.base` files and images (`/api/obsidian/*`) follow the same test. A name looks like a secret to the
vault's own patterns, to the chat gateway's key, or to the rules of `/api/tool-calls` (`requirepass <value>`,
`API_TOKEN=<value>`, a password after a command's flag). Of those rules, the ones that take a plain space for a
separator do not count here: "Password manager" and "Token budget" stay listed, as a note or as a folder, and so does a
password with only a space before it.

A note or image that is there but cannot be read, or whose folder cannot be opened, is not answered as a missing one but
with **503** `{"error"}`: by `/api/vault/note`, `/api/obsidian/block` and `/api/obsidian/image`, and by
`/api/vault/related` when the folder cannot be opened (it does not read the note's text). In such a folder a link, or a
name that is not there, gets the same answer, as nobody can tell. Any other name that is hidden or refused keeps its
answer, whether it can be read or not.

When the code that hides secrets cannot be loaded, no name is listed: the lists answer `available: false` with the
`reason`, and a single note is **503** `{"error"}`. Here, and whenever the vault, a note, an image or the index of
related notes cannot be read, the `reason` or `error` is a fixed sentence without a folder's path (a folder inside the
vault may be named by its place in it). When it is the vault or that index, the error's own text is in the server's log,
or only its kind when the text may hold a secret.

`/api/vault/tree`, `/search` and `/related` also have `partial` when they are `available` (added 2027-01-02), as
`/api/obsidian/views` has. `partial` is `null` when every folder was read, else a sentence that names the folders (three
at most, the rest are counted) that could not be: the list then holds only what was found, and an empty one does not mean
that there is nothing. A folder whose name looks like a secret is neither named nor counted, as its notes are left out
anyway. A workspace whose `vault_brain.py` does not note unread folders (no `Brain.unread`) always gives `null`.

## Writing to the vault: one switch for all of it

The Console can change a task's status (`/api/vault/task`), save the answer to a question (`POST
/api/questions/{id}/answer`), change the text of a note (`/api/vault/note/save`) and make a new note and undo that
(`/api/vault/note/new`). All four are off by default.
**One switch turns on all four together**: `HEARTBEAT_CONSOLE_VAULT_WRITE`, set to the configured vault's own folder.
There is no switch for one of them alone. Each also needs `check_writable` in the workspace's `vault_brain.py`; without
either, every write is refused.

## Task status: /api/vault/task (added 2027-01-02)

Changes a TaskNotes task's `status`, `completedDate` and `dateModified` lines, and nothing else
(`backend/heartbeat_console/vault_write.py`).

- `GET /api/vault/task?path=` → `{status, default_status, version, writable, reason, message, choices: [{value, label,
  done}]}`. Writes nothing. `version` is the SHA-256 of the file.
- `POST /api/vault/task/status` `{path, status, version}` → `{ok, status, version, undo_id}`. `undo_id` is `null` when
  nothing changed, or when the change was made but no undo could be recorded.
- `POST /api/vault/task/undo` `{undo_id}` → `{ok, status, version}`. Works once, and only while the file is as the change
  left it.

A refusal is `{ok: false, reason, message}`: **403** for an agent or another origin, **409** for what can be tried again,
**422** for a note that is not changed, **503** when writing is off or its settings, hold list or undo records cannot be
used. Undo records are kept in `~/.local/state/heartbeat-vault-write/`, are never pruned and hold only the changed lines.

## Note text: /api/vault/note/edit and /save (added 2027-01-02)

Changes the text of a note that is there (`backend/heartbeat_console/vault_note_write.py`). These two routes never make,
delete, rename or empty a note; the next section has the ones that make a note and undo that.

- `GET /api/vault/note/edit?path=` → `{writable, reason, message, text, version, in_project}`. Writes nothing. `text` and
  `version` (the SHA-256 of the note) are `null` unless `writable` is `true`; `message` then says why.
- `POST /api/vault/note/save` `{path, text, version}` → `{ok, result: "saved" | "unchanged", version, in_project}`.
  `in_project: true`: the project's own file was written, and the vault sync brings it to the vault.

A refusal is `{ok: false, reason, message}`, with the statuses of the task routes and **404** when there is no such note.
When the note changed since it was read, it is **409** `conflict`, with the note's text now as `current` and its
`version`.

Read-only here: `Home.md`, `Templates/`, `_mdbase/`, `.base` files, and the files that tell agents what to do
(`CLAUDE.md`, `AGENTS.md`, `GEMINI.md` and `SKILL.md`, in any folder and any letter case, a project's document included).
A note is also refused, and its text not given, when `/api/vault/note` would mask anything in it, or when its properties
hold text that would be masked as a value of the property it stands under. That covers text `/api/vault/note` leaves out
without masking it: a comment, or the first of two properties with the same name. It can refuse a harmless one.

## New note: /api/vault/note/new and /new/undo (added 2027-01-02)

Makes a note where there is none, and undoes that (`backend/heartbeat_console/vault_note_new.py`). It never overwrites a
file, makes no folder, and has no route that deletes a note by its path.

- `GET /api/vault/note/new` → `{writable, reason, message}`: whether a note can be made here at all. Writes nothing.
- `POST /api/vault/note/new` `{path, text}` → `{ok, path, in_project, undo_id}`. `path` is from the vault's root and ends
  in `.md`. `in_project: true`: the file was made in the project's own folder, and the vault sync brings it to the vault.
  `undo_id` is `null` when the note was made but its record could not be finished.
- `POST /api/vault/note/new/undo` `{undo_id}` → `{ok, path, in_project}`. Removes the note only while it holds exactly
  what was made (an edit of the vault's copy of a project's note stops it too), and a note of the vault alone only while
  Obsidian is closed. With `in_project: true` the project's own file was removed, and the vault's copy can stay listed
  until the sync has run.

A refusal is `{ok: false, reason, message}`: **403** for an agent or another origin, **409** when the name is taken
(`exists`, in any letter case), when the note changed, or for what can be tried again, **422** for a name, folder or text
that is not accepted, **503** when writing is off or something it needs cannot be read.

Never made here: `Home.md`, notes in `Templates/`, `_mdbase/` or dot-folders, and the files that tell agents what to do
(the list above, in any folder and any letter case, in the vault and in a project: `instructions`). The folder must be
there already, in a synced project on both sides: `no_folder` when it is nowhere, `only_in_vault` or `only_in_project`
when one side has it, `folder_unread` when that cannot be told.

## GET /api/health
```json
{"ok": true, "version": "0.1.0", "time": "...", "sources": {"heartbeat": true, "herdr": false, "hermes": true, "claude_code": true, "codex": true, "antigravity": true}}
```
`sources.heartbeat` is `true` only when the projects folder can be listed and `PROJECTS.md` can be read (changed
2027-01-02). An unread `AUTONOMY.md` or brief leaves it `true`: `/api/portfolio` names those in `errors`.

## GET /api/portfolio
```json
{"generated_at": "...", "workspace": "$HEARTBEAT_HOME", "mode": "NORMAL",
 "open_first": ["MISSION_BOARD.md", "PROJECTS.md"],
 "available": true,                    // false: the project list could not be read
 "errors": [],                         // what could not be read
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

`available` and `errors` (added 2027-01-02) say what could not be read. Both are always present.
- `available: false`: the projects folder is missing or cannot be listed, or `PROJECTS.md` is missing or is not a file.
  `projects` and `open_first` are then `[]` and mean unknown, not "no projects".
- `errors`: strings, empty when all was read, each `"<what>: <reason>"` with no full path. `<what>` is
  `projects folder`, `PROJECTS.md`, `AUTONOMY.md` or `projects/<file>.md`.
- With `available: true`, an entry still means part of the answer is unknown. `PROJECTS.md`: `priority`, `status`, the
  order and any `home` taken from it (so `git`). `AUTONOMY.md`: `autonomy_level`. `projects/<file>.md`: that project's
  `name` (the file's name stands in for it), `mission`, `state_summary`, `resume_steps`, `next_moves`,
  `do_not_assume`, `last_review`, `home`, `git` and `autonomy_level` (`null`, not the register's default); also its
  `handoff` paths and, in `/context`, `brief_md`, the notes and `git`. A workspace with no `AUTONOMY.md` has no entry:
  its levels are `null`.
- A page reading an answer without these keys (an older server) treats `available` as `true` and `errors` as `[]`.

## GET /api/projects/{slug}
The project object above plus
`"handoff": {"current_state": "<abs path or null>", "session_save": ..., "todo": ..., "chronology": ..., "readme": ...}`
and `"errors": [string]` (added 2027-01-02): what this reading could not read, in the form and with the meaning of
`/api/portfolio`'s `errors`. It is read on each request, so it can differ from the cached list's. A page reading an
answer without it (an older server) uses the list's.

## GET /api/projects/{slug}/context
```json
{"slug": "...", "brief_md": "...", "readme_md": "...", "current_state_md": "...", "session_save_md": "...",
 "todo_md": "...", "chronology_tail_md": "... last ~60 lines ...",
 "git": {"branch": "main", "dirty": false, "last_commits": [{"hash": "a32d624", "date": "...", "subject": "..."}]}}
```
Missing files → `null` for that field, never a 500.

`git` is `null` without a repository. A git command that fails or times out is never read as clean or empty (added
2027-01-02):
- `dirty: null`: `git status` could not be read. `last_commits: null`: `git log` could not be read.
- `last_commits: []`: the repository has no commit yet.
- A folder with a `.git` that git cannot open: `{"branch": "unknown", "dirty": null, "last_commits": null}`.
- The `git` object of `/api/portfolio` and `/api/projects/{slug}` follows the same rule for `dirty`; its
  `last_commit_at` is `null` when it could not be read or there is no commit.

The project is looked up in the cached `/api/portfolio` answer (kept for `HEARTBEAT_CONSOLE_CACHE_TTL` seconds, 5 by
default), which is read first when there is none that recent. A slug that answer does not have is looked for once more
in a fresh reading of the projects, and only then is it `404 {"error": "project not found"}`. While the project list
cannot be read (`available: false` above), a slug not found is instead
`503 {"error": "the project list could not be read: <what>: <reason>"}` on both project routes (added 2027-01-02). A
project added therefore shows here at once; one removed can take that long to stop showing. The notes and git are read
on every request.

## GET /api/agents
```json
{"generated_at": "...",
 "herdr":       {"available": false, "error": "socket not found", "agents": [], "never_set_up": false},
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
`herdr.never_set_up` (added 2027-01-01) is `true` only when Herdr is unavailable and was never set up on this machine
(see "Never set up is not a failure"): the top bar's live pill then shows no gap. A missing field counts as `false`.
Herdr agent shape: `{"id": "w1:p2", "name": "reviewer", "kind": "claude|codex|hermes|...", "state": "working|blocked|done|idle|unknown",
"workspace": "console", "tab": "...", "pane": "w1:p2", "cwd": "...", "last_output": ["...", "..."]}`.
Secrets in `last_output` are masked as in `/api/tool-calls`, in the list (added 2027-01-02) and in the detail. So are
those in a Herdr row's `activity` (added 2027-01-02), with one exception: on a `blocked` row whose `blocked_kind` is
`permission` or missing, `activity` is as the terminal shows it, because the page sends it back as `expect`
(`POST /api/agents/{terminal}/approval`). The chat gateway's key is taken out of that text too.
The served list leaves out a session job's viewer tab (added 2027-01-02; the rule is under `GET /api/runs`). If the job
folders cannot be read, nothing is left out, and a viewer tab stays listed when the job's own terminal falls beyond the
limit. `GET /api/agents/herdr/{id}` still answers for it.
hc-backed rows (herdr-core 0.1.19) also carry `activity` (the program's own status message, at most 200 chars, else
`null`) and `blocked_kind` (`"permission" | "question" | "auth" | null`: the status kind while blocked, else `null`).
For a Hermes approval, `activity` is the program-status plugin's `"<description>: <redacted command>"` (the description
alone from a Hermes process that loaded the plugin before 2026-11-13).
hc-backed rows also carry `explain` (added 2027-01-01): the approval a blocked Hermes terminal waits on, in plain
words, else `null`. It is the same object on a chat `approval` event and on the Office's `staff[].approval`:
`{"level": "routine|careful|dangerous", "what", "worst", "always", "always_ok"}`. `what`, `worst` and `always` are
sentences about the KIND of command, never about this exact one (one sentence each per kind asked for); `always` says
what Always allow would permit from then on, and for whom, and for most kinds ends with a sentence saying that other
risky steps in the same command could pass too. `always_ok: false` means it should not be offered as a normal choice;
it is `false` for every kind today. `null` means a kind is not known, the command is for another machine, or the program
is not Hermes: show that, never a reassuring guess. The texts are in `backend/heartbeat_console/approval_risks.json`.
`running` for Claude Code/Codex = a live process whose cwd/session matches (best effort; `ps`).
`antigravity` (added 2026-11-18) lists agy's conversations from `~/.gemini/antigravity-cli/conversation_summaries.db`
(see "Implementation notes (Antigravity)"); unreadable → `{"available": false, "error": "...", "sessions": []}`.
Lists are sorted by `last_active_at` desc and capped at 50 per source (`?limit=`).

## GET /api/agents/{source}/{id}
Detail object (same shape as the list item) plus
`"transcript_tail": [{"role": "user|assistant|tool|system", "ts": "...", "text": "..."}]` (last ~40 entries).
For `antigravity` the tail is always `[]`: agy stores its steps as protobuf blobs, which are not decoded.

## GET /api/tool-calls
`?minutes=1..60` (default 15) lists every agent's recent tool calls, one lane each; `?lane=&call=` gives that one call
with its input and output. Answers are `Cache-Control: no-store`. A call asked for by `lane` and `call`:
- `404 {"error": "tool call not found"}`: it is not in the part the Console reads (agents active in the last hour, the
  end of each transcript, the newest sessions and rows of each Hermes profile, without an overlong `tool_calls` column,
  and nothing reached only by a link the system will not follow (a loop, or too many links; the reader cannot open it
  either)), so it may still exist outside that part. Only this answer says the call was looked for and not found.
- `503 {"error": "tool call unknown: <Hermes|Claude Code|Codex> could not be read: <why>"}` (added 2027-01-02): its
  transcript, or its source, could not be read, so nobody can say whether it is there. While a folder of
  transcripts cannot be listed, however deep (except a folder behind a link named under 404), a `lane` of that source
  that is not found is unknown. A Hermes profile that cannot be read does this to its own lanes only, as long as
  another profile was read.

Each entry of the list's `sources` is `{source, available, error}`; one with an `error` also has `unread` (added
2027-01-02). `true`: the source is there and was not read, wholly (`available: false`) or in part (`available: true`), so
the lanes may miss calls and an empty list does not say there were none. `false`: it is not installed, or it is
Antigravity, whose tool calls the Console never reads.

## GET /api/board
```json
{"generated_at": "...", "available": true,
 "boards": [{"slug": "default", "name": "Default"}],
 "tasks": [{"id": "...", "board": "default", "title": "...", "status": "todo|ready|running|blocked|review|done|scheduled|triage|archived",
            "assignee": "...", "priority": 0, "parents": [], "children": [], "updated_at": "...", "summary": "...",
            "source": "kanban|dispatch", "open": "/office?staff=<slug> (dispatch only)"}],
 "errors": []}
```
**`plain_title` (added 2027-01-01).** Every task, kanban and dispatch, also carries `plain_title`: a readable name, or
`null` when there is none. The rule is under `GET /api/runs`. `title` stays as written, except for its secrets: in both,
and in a kanban card's `summary`, they are masked as in `/api/tool-calls` (added 2027-01-02). The word after token,
password, passwd, secret, api_key, authorization or bearer is hidden too, also when it is harmless; after `password:` the
rest of the line is. When that word is is, was, are or were and the next one, on the same line, holds a digit and plain
characters only, both are hidden (added 2027-01-02), except when the next one holds the name of a command or of a
secret, or what a rule for `sudo` looks for; other values written in a sentence can still show (known limits in
docs/STAFF_APPROVALS.md). A title or summary that cannot be masked reads `(withheld: ...)`.
When `plain_title` is `null`, show "Job for <assignee>" ("Unassigned job" for a card with no assignee). Never fall back to
`title`: it can be the text the rule rejected.

**Staff jobs (added 2027-01-01, `board_jobs.py`).** Besides the kanban cards (`source: "kanban"`), every dispatch job
with an `employee` is a read-only card (`source: "dispatch"`), joined when the board is read. No kanban card is written.

- `id` `dispatch:<job>`; `board` `"dispatch"` (listed in `boards` as "Staff jobs" when it has cards); `assignee` the
  person's name; `project_slug` the job's `project`; `title` the job's task line (at most 80 characters);
  `priority` 2; `parents` and `children` empty; `summary` `<project> · <what is happening>`.
- `open` is the app route to the person's card in the Office (there is no route to a single job).
- `status`: working `running`; waiting for an answer to a prompt `blocked`; finished with its review open `review`; review closed
  `done`; crashed, failed, stopped or unreadable `triage` (never `done`, even when accepted). The review stage is
  `company.py`'s (`latest_reviews`, `review_stage`); closing a job's terminal does not change it. A closed `ask` job
  needs no verdict (added 2027-01-02).
- What `summary` says after the project, for a finished job:

  | Review stage | `status` | Text |
  |---|---|---|
  | no verdict, or only a CEO accept: a build (`edit`, `session`), closed or not, or an `ask` job not closed | `review` | Finished, waiting for review |
  | no verdict, a closed `ask` job | `done` | Closed; read-only, no review verdict needed |
  | sent back, and a later `-fix` or `-rework` round was started | `done` | Sent back for rework; replaced by a later round |
  | accepted by the lead | `review` | Accepted by the lead, waiting for Master Control's final check ("the final check" on the Chief of Staff's own job, or when no holder of that seat can be read) |
  | sent back | `review` | Sent back for rework |
  | escalated | `review` | Escalated to the CEO |
  | closed | `done` | Accepted, or Closed after review (the closing verdict was not an accept) |
  | any `review` row above except escalated, with the whole ledger read and `follow_up` `merged`, or `later_job` by a staff job on the same branch (not by the next name alone) | `done` | Merged, or Carried on by a later job; no final verdict on record |

  On a `triage` or `review` card of a job that was sent back at a time that cannot be read, `summary` also ends with
  `; the time of the send-back cannot be read` (added 2027-01-02).

  Both added `done` rows (2027-01-02) need the whole ledger. A ledger with unread lines, or one that is missing or empty
  though a staff job is closed, gives a closed `ask` job without a verdict `triage` ("Review state unknown") and keeps
  sent-back work in `review`. A replacement is recognised only by its job name, and an `ask` round does not replace a
  build.

- `follow_up` (added 2027-01-02): on a staff card that would be `triage` or `review` and may no longer wait for
  anybody. Absent while the job waits, on an escalated job, and on every other card. With `merged`, or `later_job` on
  the same branch, a `review` card is `done` (see the table above); with `later_job` by the next name alone it stays
  `review`. `triage` never changes. The Work page counts by it. The first that fits, except that `merged` comes before
  the next name (a name is a guess, a merge is a fact):

  | `follow_up` | Meaning | On the Work page |
  |---|---|---|
  | `"closed_reviewed"` | an `ask` or `edit` job closed with no exit code, whose review a verdict closed (`status` stays `triage`) | not counted |
  | `"later_job"` | a later job was launched on the same `checkout` and `branch` (not `main` or `master`; an `ask` job does not carry a build on; for sent-back work, only a job launched since the send-back); or, for sent-back work, under the next name (below) | not counted |
  | `"merged"` | a commit the job made is on `main`, or its branch was merged into `main` after it finished. For sent-back work, only what reached `main` after the send-back (a commit arrives at the time of the commit on `main`'s first-parent line that took it in) | not counted |
  | `"unknown"` | git, a job's record or the ledger was not read, so neither of the above, or the next, can be said; or Herdr was not read, so the job's own state is not known (then never `later_job` or `merged`) | "I can't tell whether it still waits" |
  | `"closed_unreviewed"` | closed, with no verdict | "closed without a review verdict": not done, not waiting to be checked |

  The next name (added 2027-01-02): sent-back work also counts as `"later_job"` when a later job that could write (not
  `ask`) in the same repository has its name with a higher number at the end (`x-8`, then `x-9`), or with the first
  number added (`x`, then `x-2`). It must have started after this job, and no more than five minutes before the
  send-back or at any time after it: the review loop may start the next round just before it records the send-back,
  while a job that had been running longer does not carry the rework. The repository is the Console's or the Heartbeat
  workspace's (its checkout or its worktrees), else the same `checkout`.
  This goes by the name only: nothing checks that the later job took over the
  work (a separate `phone-slice-2` may follow `phone-slice-1`). So the name alone leaves a `review` card in `review`,
  and only the Work page stops counting it. A later job on the same branch, launched since the send-back, does make it
  `done` (the table above). A `-fix` or `-rework` round is also the table above, not this.

  An accepted next round (added 2027-01-02) is a fact, not a guess by name: sent-back work is also `"later_job"`, and
  its `review` card is `done` ("Sent back for rework; a later round was accepted"), when the whole ledger is read and it
  holds a closing `accept` that was recorded after the send-back or no more than five seconds before it (the two are
  often recorded in one go, the accept first), of a later job that could write, in the same repository, by the next name,
  where the job, the later job and that verdict row all name the same branch (not `main` or `master`).
  Here a round written `-rN` counts as a number too (`x`, then `x-r2`). The five-minute limit above does not apply.
  Another branch, no branch in the row, no closing accept, or a ledger or time that cannot be read: as above.

  Another job's start time that cannot be read is not taken for old (added 2027-01-02): when that job would otherwise be
  the later one and nothing else answers, `follow_up` is `"unknown"` and `errors` names it.

  Merges are looked for in the Console's checkout (jobs in its `console-*` worktrees) and the Heartbeat workspace (its
  `.worktrees/heartbeat-*`); other repositories are not read. A git failure adds a `git: ...` note to `errors`.
  Every `"unknown"` has a note in `errors` naming what was not read: `git: ...`, `herdr: ...`, `ledger: ...` or
  `dispatch: ...` (such as a job folder with a report or exit code but no `meta.json`, or an unreadable exit file).
- `triage` covers: the task was not delivered; the job stopped with an exit code or ended without finishing; an
  `ask` or `edit` job closed with no exit code ("Stopped before it finished"); Herdr could not be read; the ledger
  could not be read ("Review state unknown"). On an escalated job, the text for an undelivered task, an exit code, an
  unfinished job or "Stopped before it finished" ends with ", escalated to the CEO".
- A job that is not running, not blocked and has no live terminal shows for 7 days after it ended, reviewed or not.
  An escalated job stays until the CEO's verdict.
- `errors` (strings, empty when all was read) names what is missing or uncertain: `kanban: ...` (a board's database
  cannot be read), `board: ...` (no kanban board was found and something says one could not be read, see below),
  `dispatch: ...` (the join failed, a job or job folder was left out, or a job's exit file cannot be read), `git: ...`
  and `herdr: ...` (see `follow_up`) and `ledger: ...` (the ledger, or some of its lines, cannot be read, or it is
  missing or empty when rows are needed). A `reviewed` row with an unknown `stage` is one of those lines and
  closes no card; when lines cannot be read and no `reviewed` row can, no review state is known.
- An unreadable board (added 2027-01-01) stays in `boards` as `{"slug", "name", "tasks": null, "reason": "..."}`, never
  as a board with no cards; `tasks` holds the readable boards' cards. A readable entry has only `slug` and `name`.
  A folder or a dead link where a board's database belongs, `default`'s included, is such a board, also beside healthy
  ones (added 2027-01-02); a named one's `slug` and `name` then have their secrets masked, and `name` is the folder's
  name as written when `board.json` gives none. An archived board is not listed and gives no `error`.
  A dead link at the boards folder or at `kanban`, a file at `kanban`, or a pipe or socket at the boards folder,
  hides every named board: it is listed as `{"slug": "named-boards", "name": "Named"}` with a `reason`, also beside a
  healthy default board (added 2027-01-02).
- `available` is `true` when there is a staff card, even without a readable kanban database. It is `false` when there
  is no staff card and no board can be read; `error` then names each unreadable board and why. With `boards` empty,
  `error` (added 2027-01-02) says that the Hermes home is there and cannot be read as one, or
  that the Hermes home is not there
  although it should be (`HERMES_HOME` or another home is set, or `hermes` is installed); no `error` means there is no
  kanban board at all. When a staff card makes `available` `true` all the same, that text is in `errors`
  as `board: <error>`.
- `GET /api/lanes` uses the kanban cards only (it lists dispatch jobs itself).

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
  "request_id", "execution_generation", "timeout_s", "explain"}`: Hermes' `approval.request` frame (`explain`: see
  `GET /api/agents`). `run_id` is the completion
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
`X-Hermes-Session-Key` headers); bridges without streaming (`HermesCliBridge`) send a single `done`. An `error`
carries `"maybe_sent": true` (added 2027-01-02) when the message may have reached the orchestrator, so sending it
again could run it twice. The UI tries this endpoint first and falls back to `POST /api/chat` only when it answers
an error status other than 502 or 504 (404 from an older backend, 503). After a 502 or 504 (a proxy that gave up), no
answer, or a stream lost before its first event, it does not send again.

## POST /api/chat/approval
Answers the orchestrator's own pending approval (added 2026-11-13). Request: `{"run_id": "...", "choice": "once" |
"deny", "request_id": "optional", "execution_generation": optional int}`; echo `request_id`
and `execution_generation` from the `approval` event (a gateway with a session authority, every current Hermes
gateway, accepts only `{request_id, execution_generation, choice}`). The backend sends `{choice[, request_id][,
execution_generation]}` to `POST {ORCHESTRATOR_API_URL}/v1/runs/{run_id}/approval` with the bridge's Bearer key and
waits at most 15 s. Answers:
- `200 {"run_id", "choice", "resolved": true}`
- `400 {"error": "choice must be one of: once, deny"}` (also for a missing choice; `session` and `always` get 403)
- `422` for a missing or empty `run_id` or a wrongly typed field
- `409 {"error": "no pending approval (already answered or expired)"}` when Hermes answered 409 (approval_not_pending,
  approval_not_active, stale_generation, not_found), 404 (it no longer knows the run) or 200 `already_resolved`
- `502 {"error": "<reason>"}` when the orchestrator is unreachable or Hermes answers any other error
- `503 {"error": ...}` when no bridge can answer (`orchestrator not configured`; the `hermes -z` bridge; a bridge
  without `approve()`)
- `403 {"error": ...}` (added 2027-01-01) when an agent's own program sends anything but `deny`: the command is the
  orchestrator's own, so only the CEO approves it. Also for `session` and `always` from anyone, the CEO included: the
  Console gives no standing permission. Nothing is sent
- `500 {"error": ...}` (added 2027-01-01) when the answer cannot be recorded; the text says whether it went out

Who answered is recorded (added 2027-01-01, `docs/TRUST_GUARD.md`): `ceo` for the Console's page, else the agent.

The UI shows one card per approval inside the live chat bubble: the description, the command, seconds waiting, and a
button per offered choice (Allow this once / Deny), then the outcome or the 409 text. Verified live 2026-11-13: Deny
kept a scratch folder, Approve once deleted it.

## Chat runs and history (added 2026-11-19)

Design: `docs/specs/2026-11-19-chat-history-activity-design.md`. The Console server runs each chat turn through the
orchestrator gateway's Runs API (`POST /v1/runs`, `GET /v1/runs/{id}/events`, `POST /v1/runs/{id}/stop`). It keeps
each run's events (the run hub; saved to disk), so a page, a second browser tab, a reload or a Console restart
re-attaches to a running turn. Chat history is the orchestrator's own sessions (`GET /api/sessions`, `GET /api/sessions/{id}/messages` on the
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
- `message`: the operator's message, at most 200 chars (ChatRunDetail has it whole).
- `current`: `<tool>: <label>` of the newest running step, else null; at most 160 chars.

**ChatRunDetail**: a ChatRun, with the whole `message`, plus `{"steps": [ChatStep], "reply": "..." | null, "approval": {…} | null, "last_seq": N}`.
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
hours, at most the newest 100. A Console restart keeps them, with the same seqs (`docs/BACKEND.md` → "Restarting the
Console").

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
and the orchestrator use the same script, `scripts/approve.py <terminal> <choice> --json --by=<who> --via=console
[--from=<terminal>] [--expect=<text>]`, run in a worker thread with a 20 s timeout. `--by` is `ceo`, or the agent whose
program sent the request, and `--from` the hc terminal that agent runs in (added 2027-01-01, `docs/TRUST_GUARD.md`). Request: `{"choice": "once" | "deny", "expect"?: string}`;
`expect` is the prompt text the operator saw (the row's `activity`; blank is ignored). The script answers only
while that text is on the approval panel, or is still the terminal's status message and names the panel's command. So
take `expect` from the `activity` of `GET /api/agents` or of the Office's `staff[]`, which stay unmasked for such a
prompt; a masked text, such as the Office's `approval.description`, can be refused as `expect_mismatch`.
It checks that the terminal is `blocked` (kind `permission` when reported), finds Hermes' "Dangerous Command" panel on
the screen and the choices it offers, re-checks the status, presses that choice's number key (`hc keys`), then waits
up to 6 s for the prompt to go. Every body is `{ok, terminal, choice, key, state_after, error, reason, offered}`:
- **200** answered (`key` is the digit pressed; `state_after` the status afterwards)
- **400** `reason: usage`: bad or missing choice, or a terminal id outside `[A-Za-z0-9][A-Za-z0-9_.:@-]{0,63}`; nothing runs
- **403** `not_allowed` (added 2027-01-01): an agent asked for more than it may; nothing was sent. The orchestrator may
  send `once` or `deny`, but only `deny` to the terminal she runs in; every other agent only `deny`. Also for `session`
  and `always` from anyone, the CEO included: the Console gives no standing permission
- **409** nothing was sent; `reason` is `not_waiting` (not blocked, another kind, finished, unknown, or changed while
  checked), `not_offered` (see `offered`), `no_panel` or `expect_mismatch`. A prompt that holds the chat gateway's key is
  shown with `[redacted]`, so sent back as `expect` it does not match: `error` then says so, and to answer it in the
  terminal
- **502** `hc_error`, `script_error` or `error` (when `key` is set, the key may have been sent)
- **504** `unconfirmed` (key sent, the prompt still showed after 6 s) or `timeout` (over 20 s): check the pane

The result goes out without the chat gateway's key. While the key file cannot be read, the status and the other fields
stay, so it is still said whether an answer went out; only `error`, if there is one, becomes "The reason is withheld: the
chat gateway's key file cannot be read. Check the terminal."

`scripts/approve.py` exit codes: 0 answered, 1 unexpected error, 2 usage, 3 not waiting, 4 not offered, 5 no panel,
6 expect mismatch, 7 hc error, 8 unconfirmed, 9 not allowed for this caller. `HC_BIN` overrides the hc binary; `machine/t7` ids work only through
the script. Verified live 2026-11-13 on a throwaway Hermes session: Deny from the Agents view (pressed 4, the command
did not run), then the orchestrator approved the next prompt once (pressed 1, the command ran).

## GET /api/runs
Every agent run in one list (`runs.py`). Full example: `docs/reference/fixtures/runs.json`.
```json
{"generated_at": "...",
 "runs": [{"id": "dispatch:<job>", "source": "dispatch|kanban|delegation|chat|herdr", "who": "...", "what": "...",
           "state": "working|blocked|idle|done|error|unknown", "since": "...", "last_activity_at": "...",
           "terminal": null, "drilldown": {"kind": "...", "target": "..."}, "plain_title": "...", "project": "..."}],
 "sources": [{"source": "dispatch", "available": true, "error": null}]}
```
- `project` (added 2027-01-01) is on a dispatch job with an `employee` only: the job's `project` slug, or `null`.
  Other rows have no such key.
- `plain_title` (added 2027-01-01) is on every row: a string of at most 80 characters, or `null`. Ids, paths, prompts
  and commands are filtered out, best effort (`titles.py`: patterns and word lists, not a guarantee), and it is `null`
  when in doubt. Of ids, it catches the record's own id and job name and what is shaped like an id; another job's
  chosen name can appear.
  - When it is `null`, show "Job for <person>" (`who`). Never fall back to `what`: it can be the text the rule rejected.
  - It is the first sentence of the first line of a dispatch job's task (of `task.md` when no task line was recorded)
    or of a kanban card's title. For a brief that opens `You: <name>, <role>.`, it is the sentence after them.
  - A delegation's goal is an instruction to an agent: it is used only when all of it is one sentence of at most 80
    characters. A running helper known only from a chat run (`delegation:chat:…`) is always `null`: its goal arrives as
    one line, so a goal of several lines cannot be told from a short one.
  - `chat` and `herdr` rows are always `null`: their text is a message, a prompt or an activity line.
- Secrets in the `what` and the `plain_title` of every row are masked as in `/api/tool-calls` (added 2027-01-02), a
  permission prompt's too: it is not answered from this list. A text that cannot be masked reads `(withheld: ...)`.
- A session job's viewer tab (`viewer_tab` in its `meta.json`, running `hc attach` on the job's terminal) is not a
  row of its own while the job is not closed and its terminal is found (added 2027-01-02).
- `activity_tracked` (added 2027-01-02) is sent only as `false`, on a row whose `last_activity_at` does not move during
  work: a session job (hc's last status change and the job's files), a one-shot (`ask`, `edit`) `claude` or `agy` job
  (they write at the end) and an hc pane (hc's last status change). Do not warn of a stall on such a row. A missing
  field means the time is tracked. One-shot `codex` jobs count as tracked; their `stderr.log` holds output, but whether
  it grows during a run has not been observed. Clients call an untracked time the last recorded change, not activity.
- A dispatch job whose `exit` file is there and cannot be read has `state: "unknown"`, whatever its terminal or
  `closed_at` say, and the `dispatch` source has `available: false` with `job <name>: its exit file cannot be read`.

## GET /api/office

The company behind the Office view (added 2026-12-26, Your Company part 3): its rooms, its staff and what
each person is doing. Read-only. It joins four things the backend only reads:
- the roster, `company/org.json` in the Heartbeat workspace (`HEARTBEAT_CONSOLE_COMPANY_DIR` overrides the folder),
  written only by `scripts/company.py`;
- the company ledger, `company/ledger.jsonl` (hires, firings, pauses, reviews), appended only by `company.py`.
  Every row from a command that saves the roster (`paused`, `resumed`, `renamed`, `hired`, `fired`, `reopened`, and
  the `founded` row `init` writes) ends with `org_before` and `org_after` (added 2027-01-02): the sha256, 64
  lowercase hex, of the `org.json` bytes the command loaded (`null` when there was no file) and of the bytes it wrote.
  `reviewed` rows and the `founded` rows that save no roster (`found`, the automatic one) have neither, and older rows
  do not have them. The row is written straight after `org.json` and before the persona files are written (`fire`
  moves the person's persona file to `company/alumni/` before the save that vacates the seat; someone not yet paused
  is first saved as paused, with a `paused` row);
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
               status: "working"|"blocked"|"done"|"error"|"idle"|"paused"|"unknown", activity, job, approval,
               scorecard}],
  vacancies: [{seat, title, tier, room, reports_to_seat, candidates: [agent file]}],
  alumni:    [{slug, name, title, seat, agent_file, left_at, reason, rehired_at}],
  visitors:  [{id, source, label, state, activity, blocked_kind, terminal}],
  events:    [{at, text, slug}],
  needs_you: [{job, slug, name, by, by_name, reason, at, task, project}] | null,
  unread: [string],
  record_missing: boolean }
```

- `head` and `reports_to` are staff slugs, or `null` when the seat is vacant (`reports_to_seat: null` means the
  person reports to the CEO; board members advise the CEO). `manager_label` is display text: `"CEO"`,
  `"Advises the CEO"` (board), `"Morgan Hale, Software Lead"` or `"Software Lead (vacant)"`.
- `job` is the person's newest open job that is `working` or `blocked`, else their newest open job: `{name, runtime, mode, project, lane, task, started_at, finished_at, state,
  agent_id, terminal}`. `task` is the first line of the task, 200 characters at most. `state` is `working`, `blocked`,
  `done` (finished with exit code 0, or a session job whose terminal is idle or done), `error` (another exit code,
  the terminal vanished, or the terminal reports an error) or `unknown` (the exit file is there and cannot be read;
  a job at a live prompt stays `blocked`). A job stays
  open until it is closed, its review closes it, or it finished more than `rules.done_hours` ago (an escalated job
  stays until the CEO's verdict). `agent_id` and `terminal` name its live herdr row, when there is one. Review chain
  (added 2027-01-01): `stage` is `awaiting_lead`, `awaiting_avery`, `sent_back` or `escalated`; `reviewer` is the
  slug from the reporting lines (`company.py reviewer`); `waiting_on` is the name of who acts next, `null` once sent
  back or escalated.
- Merged and restarted work (added 2027-01-01) is no longer open, so it does not keep a person waiting:
  - A finished job whose branch was merged into `main` after it finished. A job matches `next/<job name>`, or
    `next/<x>` when its folder is the worktree `console-<x>`. A job with a send-back or escalation is not freed by a
    merge. When another open staff job (not `ask` mode) shares the folder, the merge frees only a job that has a
    verdict of its own.
  - A sent-back job once a later `-fix`, `-fixN` or `-rework` round of it was launched after the send-back. A round
    with no terminal address or with an error never launched and does not count.
- `needs_you`: the jobs a reviewer escalated and the CEO has not answered, oldest first. The only reviews on his list.
  `[]` means nothing waits. `null` means it could not be checked: the roster is unreadable, or the ledger was not read
  in full and no escalation was found in what was read. A list can come with `unread` naming `ledger`: it may then be
  incomplete or already answered.
- `unread` (added 2027-01-01): the sources not read in full, `[]` when all were. `roster` (then the only one),
  `ledger` (cannot be opened; has a line that is not a JSON object in UTF-8, or a `reviewed` row with an unknown
  `stage`; or is missing or empty though a staff job is already closed), `dispatch` (a job folder or `meta.json` cannot be
  read) and `approvals log` (`company/approvals.jsonl` cannot be opened, or has a line that is not a JSON object in
  UTF-8, within the part read from its end). Apart from that missing ledger, and a missing roster beside a ledger
  (`roster`), a file that does not exist is not unread.
- `record_missing` (added 2027-01-01): `true` when the CEO has to be asked "Has your company recorded anything before?". The
  company is configured, `company/ledger.jsonl` is missing, empty or only blank lines, and `company.py` will not start
  it by itself (below). Verdicts, Pause, Resume, Hire, Fire and Rename are refused until it is answered. "No, start the
  record" is `POST /api/office/company/record`. "Yes" makes no call: the page says to put the old
  `company/ledger.jsonl` back. It is `false` with `configured: false`, when the ledger has anything in it (damage is
  `unread`), when it cannot be opened (`unread`), and when the next roster change made from the Console will start it.
  It does not depend on `unread`: a missing ledger can have `record_missing: true` with `unread: []`.
- Starting the record by itself (added 2027-01-01): when Pause, Resume, Hire, Fire or Rename meets a missing or empty
  ledger, `company.py` writes the founding row with `"auto": true` and carries on, only if the Console runs it (it sets
  `HEARTBEAT_RECORD_AUTO=1`, with its own company and dispatch folders), the dispatch folder holds no staff job, the
  company has no former staff and nobody is paused. Any other caller is refused, since it may be looking in another
  dispatch folder. A dispatch folder, job folder or `meta.json` that cannot be read (a job folder with no `meta.json`,
  or a broken link on the way to the dispatch folder, included) counts against it. A verdict never starts the record.
- The `activity` of a `done` desk is "Finished: " and the first line of `report.md`, else of `last.md`. With no such
  line it is "Finished; the report could not be read" when one of the two is there and cannot be read (a link or a
  pipe counts), else "Finished; the report is in the job folder".
- The `activity` of an `unknown` desk whose `exit` file is there and cannot be read is "Its exit file could not be read,
  so how it ended is unknown".
- `status`: `paused` while the CEO has them paused; otherwise the open job's state, with `done` meaning finished
  and not yet closed; otherwise `idle`. The Chief of Staff (`agent_kind: "profile"`) is the orchestrator
  profile itself, so her status is `working` while an orchestrator chat run is going.
- Master Control's tick (added 2027-01-01), read from `master-control-tick` in the orchestrator profile's
  `cron/jobs.json`, unless she is paused. While the job holds a `fire_claim` less than 300 s old (at most 60 s in the
  future), an `idle` or `done` Chief of Staff is `working` with activity "Checking finished work". When the store
  cannot be read, or the claim is older or malformed, an `idle` one is `unknown` with "Tick state unknown". A dead
  claim on a paused or disabled job is ignored. No store or no such job changes nothing.
- `approval` (a blocked job, or the Chief of Staff's desk when one of her Hermes panes waits on a prompt) is
  `{terminal, kind, description, command, explain}`. Answer it with
  `POST /api/agents/{terminal}/approval`, the same as the Agents view. It also has `escalation` (added 2027-01-01), one
  line on why the prompt was left to the CEO, when the newest line for that job in `company/approvals.jsonl`
  (`scripts/staff_approvals.py`, see `docs/STAFF_APPROVALS.md`) is an `escalate` for this same prompt.
- Secrets are masked as in `/api/tool-calls` (added 2027-01-02) in every `activity` (staff, conversations, visitors),
  `job.task`, `approval.description` and `approval.escalation`, the `reason` and `task` of `needs_you`, the reasons in
  `events`, and `alumni[].reason`. The one exception is `staff[].activity` while that desk is blocked on a prompt of
  kind `permission`: it is as the terminal shows it, because the page sends it back as `expect`. To show what a blocked
  desk waits for, use `approval.description`. A paused person's `activity` is always masked. A text that cannot be
  masked reads `(withheld: ...)`.
- `scorecard` (D6) is `{jobs_started, jobs_finished, judge_after, reviewed, accepted_first_pass, first_pass_rate,
  rework, blocked, blocked_rate, median_cycle_minutes, tokens_per_accepted, overrides}`. A rate is `null` until there
  is something to divide. `tokens_per_accepted` stays `null` because per-job tokens are not measured yet. The
  scorecard informs the CEO, and nothing acts on it (D4); he judges after `judge_after` finished jobs.
- `visitors` are live herdr agent terminals (role `agent`, not finished) that no staff job explains, such as the
  operator's own Hermes panes. Claude Code, Codex and Hermes sessions outside Herdr stay on the Agents view. A session
  job's viewer tab (as under `GET /api/runs`) is not a visitor while the job is not closed and its terminal is found
  (added 2027-01-02).
- `events` are the newest 20, newest first: ledger events (fired, hired, paused, resumed, renamed, reviewed) and staff jobs
  starting and finishing, as plain sentences ("Parker Reed started a job on console"). Each has `by` (added
  2027-01-01): who gave a verdict (`ceo`, `cli`, a staff slug, or `unknown` for verdicts recorded before verdicts
  named their author), `null` for every other event.
- `alumni[].rehired_at` is set when a former employee was hired again.
- No `org.json`: `configured: false`, empty lists and `setup_hint` saying how to start a company
  (`company.py init --name "..."` copies `docs/reference/company/org.example.json`: the 30 seats and names, no
  projects).

## POST /api/office/staff/{slug}/fire, /pause, /resume

The Office view's Fire, Pause and Resume buttons (added 2026-12-26). Only the CEO fires (D4). The backend changes
nothing itself: it runs `scripts/company.py fire <slug> --reason <text> [--stop-live] --json`,
`company.py pause <slug> [--note <text>] --json` or `company.py resume <slug> --json`, in a worker thread, the way
approvals run `approve.py`. The timeout is 300 s for `fire` with `stop_live`, otherwise 30 s. Over a missing or empty
ledger they first try to start it (see `record_missing` under `GET /api/office`).

Requests: fire `{"reason": string (1 to 500 characters), "stop_live"?: boolean}`; pause `{"note"?: string}`;
resume `{}`. Every body is `{ok, slug, action, message, error, reason}`:
- **200** done; `message` says what happened, for example how many jobs were left to finish.
- **400** `reason: usage`: a slug that is not 1 to 48 of `a-z`, `0-9` and `-` with a letter or digit at both ends, or
  an empty or too-long reason; nothing runs.
- **404** `reason: unknown`: no staff member has that slug.
- **409** `reason: conflict`: already paused, not paused, or already gone.
- **502** `reason: script_error`; **504** `reason: timeout`. Nothing is changed over a ledger that is missing, empty
  or cannot be opened or written (**502** `reason: error`; `message` says which and what to do). Rename refuses it the
  same way. Rename also changes nothing when anyone's persona is missing from the catalog.
- Any other action word is **404** `reason: unknown`, and nothing runs.

Firing follows the plan's protocol: pause; close the person's live jobs through `dispatch.py close` when
`stop_live` is set, otherwise let them finish (their reports stay in the job folders); move the persona file to
`company/alumni/`; leave the seat vacant with candidates from the bench; record the reason in the ledger. Nothing is
deleted, so the person can be hired again.

## POST /api/office/company/record

The CEO's "No, start the record" (added 2027-01-01), for an Office with `record_missing: true`. It runs
`scripts/company.py found --json` the same way as the staff actions. Request: `{"recorded_before": false}`, his answer
to "Has your company recorded anything before?"; the value must be the JSON `false`. Only the Console's own page may send
it: as for every change, another origin or an agent's program is **403** (see Host and Origin checks). The files cannot
tell "never recorded" from "lost", so nothing else answers for him: `company.py found` is refused unless the Console
runs it (`HEARTBEAT_RECORD_AUTO=1`). That mark stops mistakes, not a caller that sets it on purpose. The refusal of a
change or verdict over a missing or empty ledger reads: "The company ledger {path} is missing. Nothing was recorded or
changed. Open the Office floor tab on the Console's Team page and answer the question at the top: "Has your company recorded anything
before?" If the page asks nothing, pause and resume someone there: that starts the record. Then try again." ("is
empty" for an empty file). Every body is
`{ok, slug: null, action: "found", message, error, reason}`:
- **200** the founding row is written; read `GET /api/office` again.
- **400** `reason: usage`: any other body, `true` included; nothing runs.
- **409** `reason: conflict`: the ledger already has its founding row (a stale page); read the Office again.
- **502** `reason: error`: the ledger cannot be opened or has a damaged line, or there is no company (`message` says
  which). **502** `reason: script_error`; **504** `reason: timeout`.

## POST /api/office/jobs/{name}/review

The CEO's verdict on a finished staff job, which feeds the scorecard (added 2026-12-26). It runs
`scripts/company.py review <name> <verdict> --by=ceo [--note <text>] --json` the same way as the staff actions. Request:
`{"verdict": "accept" | "rework" | "override", "note"?: string}`. `accept` means the result is good, `rework` sends it
back, and `override` records that he overruled the employee. The body is the same `{ok, slug, action: "review",
message, error, reason}`, where `slug` is the employee whose job it was, plus `by: "ceo"`. Statuses: **200**; **400** `usage` (a bad
job name or verdict); **404** `unknown` (no such job, or not a staff job); **409** `conflict` (the job already has
that verdict from him on the same commit, or has it with no commit and none can be read now); **502** and **504** as
above. No verdict is recorded, for anyone, over a ledger that is
missing, empty, cannot be opened or has a damaged line (`reason: error`; `message` says which and what to do).
`company.py init` writes the ledger's first row (`founded`); where `org.json` is missing but the ledger already has
rows, it keeps them and adds `reopened` instead, and it writes no roster over a ledger it cannot open or append to.
The Office's `events` leave `reopened` out. For a company that started without a `founded` row, a roster change
made from the Console writes it when that is safe (see `GET /api/office`), else only the CEO's answer on the Office
floor tab does (`POST /api/office/company/record`). A last line with no line ending is not damage.
His `accept` on a job that is not escalated is recorded, but the
stage does not change (the job stays on the desk), unless only he reviews it: then it closes the job. `rework` sends
it back and `override` closes it. On an escalated job his `accept` or `override` closes it and his `rework` sends it
back. The answer carries `stage`, the job's stage afterwards. The ledger row records `by` (added 2027-01-01) and, when
the verdict sets one, `stage`. Rows from before `by` read as `unknown`. Rows from before `stage` read as closed, except
a `rework`, which sends the job back, and `by: ceo` accepts, which do not close a job.

The review chain (added 2027-01-01): at the command line, `company.py review <job> <verdict> --by <slug>
[--escalate "<reason>"]` is accepted only from the job's reviewer (`company.py reviewer <job>`), the Chief of Staff or
`ceo`, never from the employee themselves. A lead's accept gives `awaiting_avery` and the Chief of Staff's accept
closes; rework sends it back; `--escalate` (remote or production, money, accounts, deleting data, the default Hermes
profile, sudo or system) puts it in `needs_you`, and only the CEO's verdict moves it on. A lead's override sends the
job back; the Chief of Staff's override closes it.

## GET /api/today

The home page (added 2027-01-01). Read-only; always 200 with every key; times are epoch seconds.

```
{ generated_at,
  needs_you: [{id, kind: "approval"|"escalation"|"question", title, why, if_nothing, from, open}] | null,
  needs_you_partial: [same items],  needs_you_unread: [string],
  working_now: [{id, who, role, what, project, state, since, open}] | null,
  finished_today: [{id, who, what, verdict, reviewed_by, merged, open}],
  next_up: [{id, what, owner, source: "tick"|"plan"|"directive"}],
  health: {usage: {weekly_pct, resets_at, read_at}, tick: {last_run, next_run, last_summary},
           checks: {backend, frontend}, services: {console, gateway}, orchestrator_set_up},
  ticker: [{at, text, open}],
  lists_unread: {finished_today: [string], next_up: [string], ticker: [string]} }
```

- `lists_unread` (added 2027-01-01): for each of those lists, the sources it was not read from in full, so an empty or
  short list is not complete. `finished_today`: `dispatch`, `runs`, `herdr`, `ledger`, `git log`. `next_up`: the same
  and `workspace git log`, `plan folder`, `directive`, `cron store`. `ticker`: `office`, `dispatch`, `ledger`,
  `tick log`. A list that failed whole also names `finished today` or `ticker`; `not checked` means this check itself
  failed. A source that was never set up is empty, not unread. `finished_today` and `next_up` also name `dispatch`
  when the report of an open session job that has gone idle is there and cannot be read: when it was written, or
  whether it says anything, is then not known. `next_up` also names `dispatch` when a job's `task.md` is there and was
  not read: it is not a regular file (a link is not followed here), is larger than 1 MiB, or reading it failed. The
  plan folder's `DIRECTIVE.md` and task files and the tick's cron store may be links; one that is not a regular file of
  at most 1 MiB is not read, and is named as `directive`, `plan folder` or `cron store`. Of a longer `TICK_LOG.md` only
  the whole lines of its last 1 MiB are read, and it is not named.
- `needs_you`: everything waiting for the CEO; `[]` only when every source was read, `null` when one was not. Secrets in
  the `why` of an approval or escalation, and in the `title`, `why` and `if_nothing` of a question, are masked as in
  `/api/tool-calls` (added 2027-01-02), also in `needs_you_partial`. A text that cannot be masked reads `(withheld: ...)`.
  A question's `id` is `question:` and the note's own id, or else its path in the vault. When that id or path looks
  like a secret, to the same rules or to the vault's patterns, a hash stands in its place. The names in the path count
  only when the path is used as the id: the file name alone is tested too, and, when the vault's patterns are there, so
  is the name of each folder. The question's `title`, which is the note's file name, its `why` and its `if_nothing` are
  masked by those patterns too (added 2027-01-02). When the vault's patterns are there but cannot be used, every id
  and path counts as one that looks like a secret, and every question's `title`, `why` and `if_nothing` is withheld.
- `needs_you_partial`, `needs_you_unread` (added 2027-01-01): both `[]` while `needs_you` is a list. When it is `null`,
  `needs_you_partial` holds the items that were found (it may be incomplete; empty does not mean nothing waits) and
  `needs_you_unread` names what failed: `office`, `ledger`, `runs`, `dispatch`, `company`, `chat`, `herdr`, `approvals log`,
  `approvals`, `escalations`, `questions`, or `needs_you` (the whole check). `questions` is also named when a folder
  below the questions folder could not be read (added 2027-01-02, with a `vault_brain.py` that notes it): the questions
  that were found are then in `needs_you_partial`, and the folder is not named. It is named too (added 2027-01-02)
  when `integrations/obsidian/vault_sync.json` is there and is not read, because it is not a regular file, is larger
  than 1 MiB or cannot be opened: no question is listed then. The same holds for a question note, with a
  `vault_brain.py` that has `Brain.iter_notes`: the other questions are still in `needs_you_partial`. With an older
  one, a question that its list still gives and whose note the Console then does not read is listed by its title, and
  `questions` is named too. A note that has gone since the folder was listed is not named.
- `working_now`: who is working or blocked; `[]` when nobody is. `null` when it could not be read in full: the runs
  were not read, or a runs source other than `company` (`dispatch`, `kanban`, `delegation`, `chat`, `herdr`) is
  unavailable. A missing Hermes `state.db` makes `delegation` unavailable, unless Hermes was never set up. There is
  no partial list. While Master Control's tick runs (a fresh claim, as under `GET /api/office`) and she has no row
  and is not paused, she has one: `id` `tick:<cron job id>`, `what` "Checking finished work", `project` and `since`
  `null`, `open` her Office card.
- `health.usage` (`read_at` added 2027-01-02): Anthropic's weekly limit. `read_at` is the reading's own `observed_at`,
  in epoch seconds: when the figure was read, not when this answer was built. It is `null` when `weekly_pct` is `null`
  or the reading gives no time; a figure with a `null` `read_at` is of unknown age. `weekly_pct: null` means unknown,
  not 0.
- `health.orchestrator_set_up` (added 2027-01-01): `false` when the chat gateway and the self-check are not set up;
  `services.gateway` is then `null`.
- `what`, for a job or plan task, is the task's short title: the first line of its title or file, or for a brief that
  opens `You: <name>, <role>.` the first sentence after that; the job or task name when that would hold a worktree
  path. A merge row's `what` is the commit subject. A `working_now` row that is not a dispatch job has the `what` of
  `GET /api/runs` (except Master Control's tick row, above), a directive row the item's text, and the next tick a
  fixed line. Secrets in a job's title are masked as in `/api/tool-calls` in `working_now` and `finished_today` (added
  2027-01-02); commit subjects, plan tasks and directive items are not.
- `open` of an escalated review (`needs_you`) and of a job in `finished_today` is `null` when the job's name looks like a
  secret to the same rules, or cannot be checked (added 2027-01-02). The item's `id` still holds the name.
- `finished_today`: jobs that finished today, and today's merges on main that none of them explains. Merges of main
  into a branch are left out. A job and the merges of its branch are one row. `verdict` is the last one that set the
  job's stage, so a CEO accept that was only recorded does not replace a lead's rework.
- `next_up`: the next tick; the plan folder's task files; DIRECTIVE.md items that name a job (`job <name>`). A job
  and its later `-fix`, `-fixN` and `-rework` rounds are judged by the one started last: the task or item leaves when
  that round succeeded, is running, or had finished before its branch was merged. When any round was sent back after
  that round started, it stays unless the branch was merged after the send-back. A branch is `next/<job name>`, or
  `next/<x>` for a job in the worktree `console-<x>`, merged into the Console's `main`; for a job in
  `.worktrees/heartbeat-<x>` it may also be `next/<job name>` or `next/<x>` on the Heartbeat workspace's `main`
  (added 2027-01-02). `lists_unread` says `git log` when the Console's history could not be read, and
  `workspace git log` (under `next_up` only) when the workspace's could not.
- `health.checks`: from TICK_LOG entries that say `main: backend N ..., vitest N ...`. Each count comes from the newest
  entry that has it, with that entry's time, so the two can come from different entries. Counts are separated by `,`
  or `;` and end at the first `)` or end of sentence.
- A job or terminal whose name looks like a secret to the rules of `/api/tool-calls` is not named in the `id` or `open`
  of a `needs_you`, `working_now` or `finished_today` item (added 2027-01-02): a hash stands in the `id`, and `open` is
  `null`, or `/agents` for a terminal.

## GET /api/office/jobs/{name}/report

A job's whole report (added 2027-01-01, Heartbeat Next phase 0); the desk shows only its first line. Read-only, for
any dispatch job, staff or not.

```
{ generated_at, name, employee | null, project | null, lane | null, runtime, mode, task,
  status: "done" | "error" | "closed" | "running", exit: int | null, started_at, finished_at | null,
  report: string | null, report_file: "report.md" | "last.md" | null, report_bytes: int | null, truncated: bool,
  reviews: [{at, verdict, by, by_chief?, note, escalate?}], unread: [string] }
```

- `status` comes from the job folder alone: the exit code (0 → `done`, else `error`), else `closed` (the job was
  closed without one), else `running`. The live state (working, blocked) stays on `GET /api/office`.
- `report` is the job's report file, `null` while there is none: a one-shot codex run's `last.md`, else
  `report.md`, then the other one (dispatch.py's `result` rule). At most 200 KB, cut on a character boundary, with
  `truncated: true`; `report_bytes` is the file's size.
- Secrets in `report`, `task` and each review's `note` and `escalate` are masked as in `/api/tool-calls` (added
  2027-01-02). A `heartbeat-message` block that is a JSON object is masked value by value and stays JSON; when something
  in it was hidden, the block is laid out anew. `report_bytes` is still the file's size.
- `reviews`: the ledger's verdicts on this job, oldest first, with `by` as in `events`, the `note`, if any, and
  `escalate` on a verdict that sent it to the CEO. `by_chief: true` (added 2027-01-02) marks a verdict the Chief of
  Staff gave, which the page signs Master Control; `by` stays the slug. It is absent on every other verdict, and on all
  of them when the roster could not be read.
- `unread`: `["ledger"]` when the ledger is there but was not read in full, or is missing or empty though a staff job
  is already closed, so an empty or short `reviews` does not mean none was given. `"exit"`: the exit file is there and
  was not read, so `exit` is `null`, and a `status` of `running` or `closed` does not say how the job ended; the page
  shows `running` as unknown then. `"report"`: a report file is there and was not read, so a `null` `report` does not
  mean there is none, and a report that is given may be the other file. `"roster"`, alone or beside the others: the
  roster could not be read, so `task` was not checked against people's names. Else `[]`.
- **400** `{ok: false, name, error, message, reason: "usage"}`: not a job name (`[a-z0-9][a-z0-9_-]{0,31}`).
- **404** `reason: "unknown"`: no folder of that name directly in the dispatch dir, or its `meta.json` names another
  job. A linked folder or file, a FIFO, or a path outside the dispatch dir serves nothing.
- **503** `{"error": "the report is not shown: <why>"}`: the masking code cannot be loaded, or the chat gateway's key
  file cannot be read.

## Office additions (2026-12-26 evening)

`GET /api/office` adds, all additive (design `docs/specs/2026-12-26-every-door-name-voice-design.md`):

- `chief_of_staff`: the Chief of Staff's slug (the seat whose role is chief-of-staff), or null.
- `can_start` (with `configured: false`): true when there is neither `company/org.json` nor `company/ledger.jsonl`,
  so the page offers "Start my company"; false when the roster exists but cannot be read, or is gone while the ledger
  is still there. The client treats a missing value as `!configured`.
- `staff[].conversations[]`: `{kind: "herdr"|"chat", label, state, activity, blocked_kind, terminal, run_id,
  session_id, project, room, space, tab}`. Only the Chief of Staff's list is filled: every Hermes pane in Herdr that he
  started himself, plus the Console chat while a run is active. While she has no open job of her own, her `status`
  follows them (`working`, or `blocked` when one waits for him).
- `visitors[]` add `app`, `started_by` (`you` | `chief_of_staff` | `agent`), `project`, `room`, `space`, `tab` and
  `conversation_of` (her slug when the pane is one of her conversations; the page shows those only on her card).
  A pane's project comes from the Lanes join (pins, then space names); its room is the one whose `projects` list
  holds that project. Agent panes he started with a known room are drawn in that room as "Started by you".

## POST /api/office/show/{terminal}

"Show in Herdr". Runs `scripts/lanes.py focus <terminal> --json`, which checks `herdr-app ls` and then runs
`herdr-app do agent.focus --terminal <t>`. The page calls it only on his click. (`POST /api/lanes/{key}/resume` can
move Herdr's focus too.) 200 `{ok, action: "shown", message, space_id, tab_id, terminal, error, reason}`; 400 a malformed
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
 "unread": [],
 "antigravity": {"available": true, "error": null, "totals": {"sessions": 3, "steps": 268},
                 "by_day": [{"date": "2026-11-15", "sessions": 1, "steps": 263}, {"date": "2026-11-18", "sessions": 2, "steps": 5}]}}
```
`by_model[].source` is the **store** (`hermes` | `claude_code` | `codex`); `by_source[].source` is the Hermes platform
(`hermes:cli`, `hermes:matrix`, `hermes:cron`, `hermes:subagent`, `hermes:local`, …) or the other store name.
**Costs are never invented**: `estimated_cost_usd` is Hermes' own stored estimate for Hermes rows and `null` for
Claude Code and Codex rows (those stores carry no pricing) and for Hermes rows whose `cost_status` is `unknown`;
totals sum the known values and are `null` when nothing is known. `rate_limits.anthropic` / `.codex` are `null`
when hermes-bag fails for that runtime (`available` = at least one answered; the API never 500s on it).
**`unread`** (added 2027-01-02) names the stores (`hermes`, `claude_code`, `codex`) that are there but could not be
read, wholly or in part: a locked or damaged `state.db` or one without an expected table or column, a folder that
cannot be listed, a transcript that cannot be opened, or one over 200 MB that changed inside the window. Every total
then covers only what was read, so a 0 or an empty list means unknown. Every `share_pct` is then a share of what was
read, too high for the whole, so the page shows it as unknown. A store that is not there is not unread, and
malformed lines are skipped without being named. Antigravity reports itself in its own block.
**Antigravity** (added 2026-11-18): agy's store holds no token counts, so agy never appears in the token tables or
totals. The separate `antigravity` block counts conversations and their `step_count` per local day instead; each
conversation counts once, on the local date of its `last_modified_time`, and `step_count` is cumulative. An
unreadable store gives `{"available": false, "error": "...", "totals": {"sessions": 0, "steps": 0}, "by_day": []}`,
and `stores.antigravity` says whether `conversation_summaries.db` exists.

## GET /api/usage/value (added 2027-01-01)
Tokens by model and by person, and tokens per result (`usage_value.py`). Read-only; no parameters; read at most once
every 5 minutes. There is no money figure: these are subscriptions.
```json
{"generated_at": "2027-01-15T12:00:00Z", "week_days": 7, "results_days": 28, "min_jobs": 10,
 "stores": {"hermes": true, "claude_code": true, "codex": true}, "unread": [],
 "tokens": 4400000, "tokens_before": 2000000, "change_pct": 120.0, "tokens_without_person": 500000,
 "by_model": [{"model": "claude-sonnet-5-6", "tokens": 3500000, "tokens_before": 2000000, "change_pct": 75.0,
               "sessions": 14, "sessions_before": 9,
               "value": {"jobs": 12, "results": 6, "tokens_per_result": 2000000, "rank": 1}}],
 "by_person": [{"slug": "parker-reed", "name": "Parker Reed", "tokens": 900000, "tokens_before": 0, "change_pct": null,
                "jobs": 3, "jobs_before": 0,
                "value": {"jobs": 3, "results": 2, "tokens_per_result": 450000, "rank": null}}],
 "outcomes": {"results": 20, "sent_back": 9, "failed": 4, "waiting": 3, "without_tokens": 1,
              "counted": {"results": 11, "sent_back": 9, "failed": 4}},
 "cannot_tell": ["..."]}
```
- `tokens` covers the last `week_days` days up to now, `tokens_before` the same length of time before that.
  `change_pct` is `null` when nothing was used then. `sessions` and `jobs` (and `_before`) are what the tokens rest on.
- A session belongs to the job whose saved prompt it opens with. `tokens_without_person` is the rest of this week's.
- A result is a job whose work was accepted (its review closed, or the CEO's accept) or merged, and never sent back. A
  rework or override verdict, or a later `-fix` or `-rework` round, is a send-back.
- `value` rests on build jobs only (mode `edit` or `session`), started in the last `results_days` days, with a known
  outcome and known tokens. `tokens_per_result` is all their tokens divided by their results (`null` without a
  result), so failed and sent-back jobs count against it. Reviews and other `ask` jobs count in the token figures only.
- `rank` 1 is the fewest tokens per result; equal rows share a rank. It is `null` below `min_jobs` jobs, and when fewer
  than two rows have that many.
- `outcomes`: `results`, `sent_back`, `failed` and `waiting` count all jobs of those days, `ask` jobs included.
  `without_tokens` is the build jobs with an outcome but no matched tokens. `counted` is the build jobs the `value`
  figures rest on; it is `null` when there are no token records, or `claude_code` or `codex` is unread.
- `unread` names what could not be read: `tokens`, `jobs`, `reviews`, `merges`. The figures that depend on the first
  three are `null`, never 0. Without `merges` they stay, but merged work with no closed review counts as waiting, or as
  failed when its job ended with an error.
- `unread` also names a token store that could not be read in full (`hermes`, `claude_code`, `codex`, as for
  `/api/usage`). The sums of what was read stay, but a sum of 0 is `null`, and every `change_pct` of the totals and of
  models is `null`. With no record read at all, `tokens`, `by_model`, `by_person` are `null`. With `claude_code` or
  `codex`, the stores whose sessions are matched to jobs, people's figures follow the same rule and every `rank` is
  `null`.
- A Claude Code or Codex transcript whose opening prompt cannot be read while jobs are matched also names its store in
  `unread`, even when its tokens were read earlier and still count. With either store unread, `cannot_tell` does not say
  that finished jobs have no matched token record.
- A Claude Code or Codex job whose saved prompt is missing, cannot be read or is over 1 MB while jobs are matched has no
  tokens matched to it. `cannot_tell` says how many such jobs there are.
- `cannot_tell`: sentences to show with the figures, on what they leave out or cannot show.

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
   "cards_partial": false, "boards_unread": [],                                  // see "Unreadable boards"
   "jobs": [{"name": "...", "runtime": "claude", "mode": "ask", "cwd": "...", "project": "steam", "lane": null, "address": "t2m", "started_at": "...", "closed_at": null}],
   "resume": {"action": "show", "terminal": "t1m", "hint": "Hermes is working in Steam / 1 (t1m)"}}],
 "spaces_unmatched": [{"id": "spee90...", "name": "Game mode", "terminals": [], "candidates": []}]}
```
- **Terminal activity** (added 2026-11-19, chat auto-check): each terminal also carries `activity` (the agent's own
  status line from `hc`, at most 200 chars, else null) and `last_active_at` (ISO time, else null), joined by terminal
  address from the Herdr source's `hc` rows. `GET /api/lanes/{key}` carries the same. Secrets in `activity` are masked
  as in `/api/tool-calls` (added 2027-01-02), a permission prompt's too: it is not answered from here.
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
  the project's board tasks not `done`/`archived` (main lane only), with the secrets in `title` masked as in
  `/api/tool-calls` (added 2027-01-02); `jobs` = dispatch jobs
  (`$HEARTBEAT_DISPATCH_DIR` or `~/.hermes/cache/dispatch`) without `closed_at` whose `lane` is this lane, else whose
  `project` is this main lane's. `quiet` = a main lane with no space, checkpoint, card or job, and `cards_partial` false.
- **Unreadable boards** (added 2027-01-01). Each kanban board that cannot be read gets an `errors` note
  `board: the <name> board could not be read: <reason>` (for the `named-boards` entry:
  `board: the named boards could not be read: <reason>`). Every main lane then has `cards_partial: true` and
  `boards_unread: [{"slug", "name", "reason"}]` (any board can hold any project's card). `cards` still lists the readable
  boards' cards, so its length is a minimum: never show it as the count, and never show an empty one as none. Side and
  unattached lanes carry no cards, so theirs are `false` and `[]`. If the board source fails as a whole, main lanes have
  `cards_partial: true` with `boards_unread: []`. `available.board` is `false` when no board was read. No board at all is
  not unreadable: the note is `board: no Hermes kanban board was found` and `cards_partial` is `false`. When no board is
  listed and `/api/board` has an `error` (something is there that cannot be read as a board, or the Hermes home is not
  there), the note is instead `board: <error>`, secrets masked, and main lanes have `cards_partial: true` with
  `boards_unread: []`.
  `lanes.py ls` and `show` print a partial count as "at least N" or "unknown".
- **`resume`** previews `scripts/lanes.py resume`: `show` (the agent it would focus: blocked, working, idle, done, error,
  then no status; Hermes first), `open_tab` (the space has an id), `create_space` (no space), or `null` with the reason
  in `hint`: an unattached lane or no `home` ("... open it yourself"), or herdr-app down ("the Herdr window is not
  running; open it and retry"; `terminal` still names the agent).
- A failing source never 500s: its `available` flag goes false with an `errors` note (`portfolio:`, `checkpoints:`,
  `herdr-app:`, `hc:`, `board:`, `dispatch:`); a malformed pins file means no pins (`pins:`); an unreadable checkpoint
  or job is skipped with a note.
- What `/api/portfolio` lists in `errors` is repeated as `portfolio: <what>: <reason>` (added 2027-01-02).
  `available.portfolio` stays `true` while projects are listed, but what that source gives their rows may be unknown.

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

## GET /api/progress (added 2027-01-01)
How each project moves: one row per `<workspace>/plans/<folder>/progress.json`, newest `updated_at` first (rows
without one last). Read-only. Full example: `docs/reference/fixtures/progress.json`.

The file, one per plan, written at each merge (`state`: `merged | in_review | building | not_started`; `job` and
`commit` may be missing or null):
```json
{"project": "heartbeat-console", "title": "Heartbeat Next", "updated_at": "2027-01-01T18:45:00-04:00",
 "phases": [{"id": "1", "name": "Messages and runs"}],
 "items": [{"phase": "1", "item": "All runs page", "state": "merged", "job": "runs-timeline-fix", "commit": "bddb8c4"}]}
```

Response:
```json
{"generated_at": 1767307500.0,
 "projects": [{"id": "<folder>", "project": "...", "title": "...", "updated_at": 1767307500.0, "error": null,
   "phases": [{"id": "1", "name": "...",
     "counts": {"merged": 3, "in_review": 1, "building": 2, "not_started": 4, "not_recorded": 0},
     "items": [{"item": "...", "state": "merged", "job": "...", "commit": "bddb8c4", "open": "/office?job=...&report=1"}]}],
   "latest": {"at": 1767307500.0, "text": "..."}}],
 "errors": []}
```
- Times are epoch seconds or null.
- An item with no state, or one not in the list, has `state: null` and is counted in `not_recorded`.
- A phase with no item has `counts: null` and `items: []` (not recorded, not 0).
- `open` is `/office?job=<job>&report=1` (the job's report, also after it is closed), or null when the item has no job or the job's folder is gone.
- `latest` is the newest `- YYYY-MM-DD HH:MM LIVE: ...` line of the folder's `TICK_LOG.md` (local time, without `LIVE:`),
  or null. Only the last 512 KiB of the log is searched.
- A folder without `progress.json` is not listed. A file that cannot be read or is not valid (also: over 256 KiB, or a
  link) gives a row with `error` (a sentence), `phases: []` and null `project`, `title` and `updated_at`. Required
  text: `project`, `title`, each phase's `id` and `name`, each item's `item`.
- `errors` names anything else: an unreadable folder or log, a folder that is a link out of the plans folder, items
  naming a phase that is not listed. No plans folder at all is `projects: []` with no error.
- Display text is one line, cut at 200 characters. Before the cut, secrets in it are masked as in `/api/tool-calls`, and
  so are those in `job` and `commit`. `open` is null for a job whose name looks like a secret, and a phase's `id` that
  looks like one is a hash (added 2027-01-02).
- The chat gateway's key is taken out of every text; **503** while its file cannot be read (added 2027-01-02).
- `id` is the folder's name. When that name looks like a secret to the rules of `/api/tool-calls`, or cannot be checked,
  `id` is a hash of it, and `errors` has the name masked or as `(withheld: ...)` (added 2027-01-02).

### Never set up is not a failure (added 2027-01-01)

A source that was never set up on this machine has nothing to check: it gives an empty result and is not named as
unread, here, in `/api/today/overview` and in the `sources` flags of `/api/runs`. A source that is set up and fails is
still `null` or unavailable. "Never set up" takes positive evidence; in doubt it is a failure. "Not there" below means
the path does not exist and that could be checked (a dangling link or a refused folder is a failure).

| Source | Never set up only when all of this holds |
| --- | --- |
| `herdr` | no `hc`, `herdr` or `herdr-app` on `PATH`, in `~/.local/bin` or in `~/.cargo/bin`; none of `HC_SOCKET_PATH`, `HC_SESSION`, `HERDR_SOCKET_PATH`, `HERDR_SESSION`, `HERDR_APP_BIN` set; no `herdr`, `herdr-core` or `herdr-app` folder in `~/.config` or `$XDG_CONFIG_HOME`, and no `$XDG_RUNTIME_DIR/herdr-core` |
| `kanban`, `delegation` | no `hermes` program (same places); `HERMES_HOME` unset; `~/.hermes` not there, or holding nothing but `cache` |
| `dispatch` (and `work_by_hour`) | `HEARTBEAT_DISPATCH_DIR` unset; `~/.hermes/cache/dispatch` not there; no line of the company's `ledger.jsonl` names a job |
| `questions` | the workspace folder is there, and either it is empty or `integrations/obsidian/vault_sync.json` has `vault` equal to `""` (as shipped). A folder with other things in it and no config, a config with a missing or `null` `vault`, and a named vault folder that is missing are failures |
| `company`, `office` | no `company/org.json`; for `needs_you`, also `HEARTBEAT_CONSOLE_COMPANY_DIR` unset, no `ledger.jsonl` in the company folder, and no job with an `employee` |
| `new_today` | the workspace folder is there and no plan folder has a `progress.json`. Without a `plans` folder the workspace must also be empty or hold `scripts/vault_brain.py` |
| chat gateway, self-check | the gateway does not answer; none of `HEARTBEAT_CONSOLE_BRIDGE`, `ORCHESTRATOR_PROFILE`, `ORCHESTRATOR_API_URL`, `ORCHESTRATOR_API_KEY_FILE` set; no `profiles/orchestrator` in the Hermes home (when that home is itself a folder under `profiles`, in the root two levels up) |

## GET /api/today/overview (added 2027-01-01)
The data of the one-screen Today page (`today_overview.py`). Read-only, cached like the other polled documents.
```json
{"generated_at": 1767307500.0,
 "work_by_hour": [{"hour": 1767240000.0, "finished": 0}],
 "finished_total": 0,
 "new_today": [{"title": "All runs page", "at": 1767303900.0, "open": "/office?job=...&report=1"}],
 "questions": {"count": 1, "oldest_at": 1767290000.0}}
```
- Every key is always present. A source that is missing or was not read in full gives `null`, never 0 or `[]`. One
  that was never set up (see "Never set up is not a failure") gives 0 or `[]`.
- Times are epoch seconds. The day is the machine's local day.
- `work_by_hour`: one row per elapsed hour from local midnight to now, empty hours included (23 or 25 hours in a day
  on a daylight-saving change). It counts each staff job (one with an employee, that started) once, when its exit code
  was written, else when it was closed. A job that stopped with an error counts too. A session job that is idle but
  still open is not counted until it is closed.
- `finished_total` is the sum of `work_by_hour`. Both are `null` when there is no job folder or any job's `meta.json`
  cannot be read.
- `new_today`: the progress files' `merged` items whose `commit` reached the Console checkout's `main` today, newest
  first; `at` is when it reached `main` (for a branch commit, the merge). `title` is the item's name; `open` is the
  item's link as in `/api/progress`. An item without a commit, or with one this checkout does not know, is left out.
  `[]` when there is no progress file. `null` when one of them (or the plans folder, or the workspace) cannot be
  read, the workspace is the wrong folder (no `plans`, not empty, no `scripts/vault_brain.py`), or git cannot be
  read.
- `questions`: the vault questions waiting for an answer. `count` counts notes: a note that holds several questions
  counts as one. `oldest_at` is `null` when there is none, or when any of them has no `asked` time. The key is `null`
  when the vault cannot be read, the vault has no questions folder, or a note in it cannot be opened.

## GET /api/health/checks (added 2027-01-01)
The latest results of the Heartbeat standing checks (`checks.py`). Read-only: nothing is run or written. The list is
`<HEARTBEAT_WORKSPACE>/integrations/standing-checks/checks.json`; the results are the engine's
`$XDG_STATE_HOME/heartbeat/standing-checks/state.json` (default `~/.local/state`).
```json
{"generated_at": "2027-01-01T22:00:00-04:00", "available": true, "ok": false, "errors": [],
 "counts": {"pass": 0, "fail": 1, "unknown": 0, "stale": 0, "never": 0},
 "checks": [{"id": "disk-free-root", "question": "...", "severity": "high", "every": "15m", "listed": true,
   "status": "fail", "out_of_date": false, "checked_at": "2027-01-01T21:55:00-04:00", "found": "...",
   "fix": "...", "failing_since": "2027-01-01T20:00:00-04:00"}]}
```
- `status`: `pass | fail | unknown | stale | never`. `stale` is a pass older than `every` plus 30 minutes; an old
  failure stays `fail` with `out_of_date: true`. A result that cannot be read, has no usable time or is dated more than
  5 minutes ahead is `unknown`.
- `severity`: `critical | high | low`. Rows that are not `pass` come first, then by severity.
- `ok` is true only when there are checks, every one is `pass` and `errors` is empty.
- `found` is what the check said, with secrets masked, or null. `fix` is null for `pass`. `question` and a row's own
  `fix` are masked the same way.
- `every`, `checked_at` and `failing_since` may be null. Times are local ISO-8601.
- A finding still open for a check that is not on the list is kept, with `listed: false`.
- `errors` is `[{message, detail}]`: unreadable results, or a missing or broken list. Also "What the checks said is not
  shown.", with the reason as `detail`, when a check is listed or said something and the masking code cannot be loaded
  or the chat gateway's key file cannot be read: each such `found`, `question` and own `fix` is then a "(withheld: ...)"
  text, `ok` is false, and the statuses stay.
- `available: false` (no `checks`, no `errors`): this install has no standing checks.

## GET /api/briefing (added 2027-01-01)
The morning report (`briefing.py`): what happened while the CEO was away. Read-only, built from records, not cached.
`?since=` is the last visit in epoch seconds. Without it the report goes 24 hours back; it never goes further back than
14 days, and a time in the future counts as now.
```json
{"generated_at": 1767307500.0, "since": 1767221100.0,
 "live": {"items": [{"id": "merge:bddb8c4", "text": "All runs page", "detail": "Merged into main", "at": 1767303900.0,
                     "open": null, "record": ["Commit bddb8c4, 2027-01-01 16:45: Merge next/runs: All runs page"]}],
          "unread": []},
 "sent_back": {"items": [], "unread": []},
 "made_it": {"items": [], "unread": []},
 "decided": {"items": [], "unread": []},
 "needs_you": {"items": [], "unread": []}}
```
- `live`: the `LIVE:` lines of the plan folders' tick logs, and the merges on the Console checkout's `main`.
  `sent_back`: the verdicts that sent work back. `decided`: work accepted or overruled, and commands allowed or denied,
  without the CEO; one line per job. `needs_you`: what waits for him now, from `/api/today`, whatever `since` is.
- `made_it`: work that was sent back, then accepted, then reached `main` after `since` (added 2027-01-02). The ledger's
  verdicts are grouped by person and branch. A group gives one item when it has a send-back with a branch other than
  `main` and a commit, its last verdict is an accept (an override does not count), the accepted commit differs from every
  sent-back commit, that commit reached `main` after `since` (found by hash), and neither it nor its merge was reverted.
  The send-back may be older than `since`. `text` is the accepted job, `detail` is "accepted and merged", `at` is the
  time of the merge, `open` is null and `record` holds the job, each send-back, the accept and the merge. Its send-backs
  are left out of `sent_back`. It does not say that a fault is gone, only that a new commit was accepted. Verdicts
  recorded without a branch (before about 21:30 on 2027-01-01) give no item. `unread` is the ledger's, plus "the git
  history" when git cannot say; then there are no items and `sent_back` keeps everything.
- Empty `items` with empty `unread` means nothing happened. A name in `unread` (words for the page, such as "the
  ledger") means that source was not read in full, and `items` holds only what was found.
- `open` is a Console address, or null when there is no page for it; `record` holds the record's own lines. `detail`
  and `at` may be null.
- A `LIVE:` line's `id` is `live:`, a hash of its plan folder's name, its time and its place among that folder's lines of
  the same minute, so it does not hold the name and stays the same from one reading to the next. Secrets in a plan
  folder's name are masked in `record` and in `unread` (added 2027-01-02).
- Secrets in a job's name are masked in `record`, and `open` is null when the name itself looks like one. A key file that
  cannot be read withholds the name in `record` and drops no link by itself (added 2027-01-02).
- Secrets in the records' texts are masked. While the chat gateway's key file cannot be read, each such text is the
  "(withheld: ...)" text, and `needs_you` has no items and "what needs you: the chat gateway's key file cannot be read"
  in `unread`. **503** `{"error"}` when the masking code cannot be loaded.
- A question's `id` is the one of `/api/today`, also when that is a hash, and its `open` is its note on the Vault page.
  When the note's path, its file name or the name of a folder it is in looks like a secret (as under `/api/today`),
  `open` is the one of `/api/today` instead (added 2027-01-02).

## GET /api/feed (added 2027-01-01)
The team feed (`feed.py`): what the staff said and did, from real records only. Read-only; the list of posts is cached
like `/api/today/overview`.
`?limit=` (1 to 100, default 20), `?before=` (the `next_before` of the page before), `?person=` (a staff slug or `ceo`).
```json
{"generated_at": 1767307500.0,
 "posts": [{"id": "report:runs-list", "type": "report", "at": 1767303900.0,
            "person": {"slug": "parker-reed", "name": "Parker Reed", "title": "Frontend Developer", "room": "tech"},
            "text": "Finished a job", "quote": "The runs list shows every source", "want": null,
            "title": "Fix the header", "project": "console",
            "record": {"open": "/office?job=runs-list&report=1", "details": null}}],
 "next_before": null,
 "people": [{"slug": "parker-reed", "name": "Parker Reed", "title": "Frontend Developer", "room": "tech"}],
 "unread": []}
```
- `type` is `report`, `question`, `review`, `sent_back` or `merge`. `text` is a plain statement of the event; `quote`
  and `want` are the record's own words, on one line and without invisible characters, such as those that turn the
  direction of text. Newest first; a post whose record has no time has `at: null` and comes last.
- `person` is `null` when the record does not name one. `record.open` is `null` when there is no page for it.
- "Finished a job" is said only for a readable message with status `done`. A closed session without a readable
  message is dated when it was closed; one with an incomplete message (next point) is dated when its report was
  written.
- A block that is valid JSON but breaks a rule of the staff message is quoted by its `headline`, or else its `want`
  (masked, one line, cut at 300 characters). `text` ends "; its message is incomplete", `type` is always `report` and
  `want` is `null`: it is never a question, an approval or a decision. Routing and gates still read it as unsorted.
- A merge is one on `main`'s first-parent line. `person` is the staff member named first in a pair of parentheses;
  later names are not looked at. A merge that a later commit on `main` reverts reads "Work merged into main, later
  taken back", until that revert is itself reverted.
- A vault question whose note name, or the name of a folder it is in, looks like a secret is shown with its quote
  masked, `record.open: null`, and a hash of the path in place of the path in its `id`. A job whose name looks like a
  secret has no `record.open` either, and a hash of the name in its post's `id` and in `next_before` (added 2027-01-02).
- `people` lists everybody with a post, whatever the filter. `unread` names the sources not read in full
  (`roster`, `reports`, `reviews`, `merges`, `questions`). A job whose exit or report file is there and cannot be read
  names `reports`. A one-shot job whose exit code is not known because the exit file is not read has no post: it is not
  said to have been closed before it finished, or stopped at launch. Another job has no post either when its message
  is asked for and cannot be read, unless its exit code is known and not 0: then it keeps "A job stopped with an
  error", with `quote: null`.
- Merges are those of the Console's own checkout. Every text is masked as in `/api/tool-calls`; 503 when the masking
  code cannot be loaded or the chat gateway's key file cannot be read. 400 for a `before` this feed did not give.

## GET /api/wake-budget (added 2027-01-02)
The alert trial (`wake_budget.py`): which lane each question, approval and message that reached the CEO would have had.
A shadow: it reads records, and changes, holds back and sends nothing. Cached like `/api/today`.
`?days=` (1 to 30, default 7) counts whole local days, today included.
```json
{"generated_at": 1798675200.0, "shadow": true, "cap": 3,
 "days": [{"day": "2026-12-30", "arrived": 5, "now": 1, "today": 3, "waiting": 0, "digest": 1, "silent": 0}],
 "counts": {"now": 1, "today": 3, "digest": 1, "silent": 0},
 "held": 0, "waiting": 0, "late": 0, "undated": 0,
 "items": [{"id": "question:1f0c", "source": "question", "title": "Pick a name", "detail": null, "from": "Master Control",
            "at": 1798635600.0, "open": "/vault?note=Hermes/Questions/Pick%20a%20name.md", "lane": "today",
            "why": "A question for you, with time to wait for a batch.", "due": null, "blocked": false,
            "shown_on": "2026-12-30", "late": false}],
 "unread": []}
```
- `lane` is `now`, `today`, `digest` or `silent`; `why` is the rule that chose it. What no rule places, and every record
  without a usable time, is `now`.
- `today` has a cap of `cap` a day. The rest wait for a later day: earliest deadline first, then blocked work, then the
  oldest. `shown_on` is the day it would have been shown, null while it still waits and in the other lanes. Nothing from
  before the window is in the queue.
- In `days`, `now`, `digest` and `silent` count what came that day, `today` what would have been shown that day, and
  `waiting` what was still waiting at its end.
- `held` counts what would have been shown on a later day than it came, `waiting` what still waits, `late` what would
  have missed its deadline, `undated` the items with `at: null`, which are in `counts` and on no day.
- `source`: `question` (the vault's notes, answered ones too), `approval` (prompts left unanswered by the staff approval
  policy, prompts the CEO answered through the Console or `approve.py`, jobs escalated to him) or `message` (staff
  messages that `staff_message.route` sends to the CEO by the roster as it is now). The same prompt judged again counts
  once until somebody's answer succeeded or another prompt was judged in that terminal; from then on its title says
  "was waiting", not "is waiting". His retry after an answer that failed is the same alert; when nobody had judged the
  prompt, only within an hour of his last failed answer. A prompt answered by typing in its own terminal leaves no
  record and is not counted. Nor is a prompt in Master Control's chat that ran out unanswered, or a staff prompt that
  ran out before anybody judged or answered it: neither log read here gets a line for them.
- A job whose message and escalated review both reached him is one item, the one in the more urgent lane. A question
  note and a message about the same thing share no key, so they count as two.
- A message of a job that stopped with a non-zero exit code is `now`, whatever it says, and so is one of a one-shot job
  that was closed without an exit code: it never finished. A session needs no exit code.
- `unread` names, in words for the page, what was not read in full. Every text is masked; 503 as for `/api/feed`.

## GET /api/goals (added 2027-01-02)
The operator's private goals file (`goals.py`), read on each request. Read-only: no route writes it.
```json
{"state": "ok", "file": "~/.config/heartbeat-console/goals.md",
 "goals": [{"name": "Open the bakery", "projects": ["alpha", "Beta Site"]}], "error": null}
```
- The place is `HEARTBEAT_CONSOLE_GOALS_FILE`, else the path above; set but empty: no file is read.
- The file is Markdown, UTF-8, at most 64 KiB: each `## ` heading is a goal, and a `Projects:` (or `Project:`) line
  under it lists the project slugs or names that serve it, split at commas. The whole of that line after the colon is
  shown, so keep reasons and notes off it. When nothing follows the colon, the bullets below are the names; blank
  lines may come before the first one. The whole of each such bullet is shown. Only bullets at the first bullet's own
  indent are names: deeper ones are skipped, and a shallower one, or after the first bullet any line that is not a
  bullet (a blank one too), ends the list (under a bulleted `- Projects:`, the first bullet must be indented further).
  Everything else is notes and is never sent.
- A code block is skipped. It closes only with its own mark, at least as long, alone on its line.
- `state` is `none` (no place, no file, a blank file, or a lone `# Goals` title), `ok`, or `unread` (a file is there
  but cannot be used, gives no goal, or leaves a code block open; `error` says why, without its text). A link is not
  followed. With no place set, `file` is null and Today shows no goals panel.
- `Cache-Control: no-store`. Nothing from the file is logged, cached or read by another view. Keep it outside every
  repository and the Heartbeat workspace.

## GET /api/replay (added 2027-01-01)
One local day of who worked on what (`replay.py`), for Team, History. Read-only. `?day=YYYY-MM-DD` (default today);
400 for anything else. The page reads a day once.
```json
{"generated_at": 1767307500.0, "day": "2026-12-30", "today": "2027-01-01", "start": 1767135600.0, "end": 1767222000.0,
 "people": [{"id": "parker-reed", "name": "Parker Reed", "title": "Frontend Developer",
             "segments": [{"id": "job:runs-list", "kind": "ran", "from": 1767168000.0, "to": 1767171600.0,
                           "start": 1767168000.0, "end": 1767171600.0, "what": "Fix the header", "source": "job",
                           "open": "/office?job=runs-list&report=1"}]}],
 "no_record": ["Morgan Hale"], "unread": []}
```
- `kind`: `ran` (start and end recorded), `running`, `open` (a session job's terminal; work inside is not recorded),
  `no_end` (`to` is the last sign of work, often the start). A later `close` is not a one-shot job's end.
- `end` is a recorded time or `null`: always `null` for `running` and `no_end`, and for a session still open when read.
  A delegation with no recorded end and no owner process is `no_end`.
- `by_close: true` (only on `open`, else absent): the session records no end of its own, so `end` is when it was
  closed. Its terminal may have ended earlier.
- Chats are incomplete: the Console keeps a finished chat run for about two hours (at most the newest 100 runs), so
  older chats are missing and `unread` does not name them.
- Time that no segment covers is unknown, never idle. `no_record` is the staff with no segment that day.
- `unread`: `roster`, `jobs`, `kanban`, `delegations`, `chats`, `terminals`. Texts are masked as in `/api/tool-calls`.

## GET /api/handoffs (added 2027-01-02)
Who handed work to whom (`handoffs.py`): one chain per piece of work, from the job records, the ledger's verdicts and
the merges on the Console checkout's `main`. Read-only; cached and masked like `/api/feed`, with the same 503.
```json
{"generated_at": 1767307500.0,
 "pieces": [{"id": "header", "title": "Fix the header", "project": "console", "at": 1767303900.0,
             "steps": [{"kind": "directive", "text": "Who gave it is not recorded", "at": 1767300300.0, "started": null,
                        "person": null, "quote": null, "open": null, "details": null, "missing": true}]}],
 "older": 0, "unread": []}
```
- `kind` is `directive`, `built`, `review`, `sent_back` or `merged`. Steps are in order of time. `pieces` are the 30
  with the newest records; `older` counts the rest. `id` is the first job's name.
- A piece of work is every staff job on one recorded branch of one checkout (not `main` or `master`), or one job alone.
  A later round by name (`x-fix2`) goes with `x`. Read-only jobs (mode `ask`), such as a review in the builder's
  worktree, are left out and not counted in `older`; a reviewer is in the chain through the ledger's verdict.
- `missing: true` is a link no record holds, or one that could not be read; `text` says which. `directive` is always
  missing: a job's record has the time it was handed out (`at`) but not who gave it. A job that is over without a
  verdict has a missing `review`; accepted work that is in no merge has a missing `merged`.
- `started` is set on `built` only. A job without a recorded end has `at: null` and the text "No end is recorded": it
  may be at work or have died, and the terminal is not checked. A merge's `person` is always null.
- A merge is matched by the piece's branch, also when that branch came in through a batch, or by a reviewed commit that
  is not the one the job began from. Work outside the Console's own worktrees says that its merge is not known.
- `unread` names the sources not read in full (`roster`, `reports`, `reviews`, `merges`).

## GET /api/decisions (added 2027-01-02)
What was decided without the CEO (`decisions.py`): every verdict and decision row of the company ledger, newest first.
Read-only; cached and masked like `/api/feed`, with the same 503.

Query, all optional: `who` (a staff slug, `ceo`, `cli`, `unrecorded` or `everyone`; without it, everybody but the
CEO), `kind`, `project`, `q` (every word must be in the row as shown), `limit` (1 to 2000, default 50).
```json
{"generated_at": "2027-01-02T09:00:00+00:00",
 "rows": [{"line": 12, "at": 1767303900.0, "kind": "rework", "label": "Sent back",
           "who": {"slug": "morgan-hale", "name": "Morgan Hale"}, "about": "Parker Reed",
           "why": "The empty state is missing", "undo": null, "job": "header", "title": "Fix the header",
           "project": "console", "want": null, "class": null, "to": null, "report": true,
           "record": {"event": "reviewed", "job": "header"}}],
 "total": 1, "of": 1, "own_left_out": 0,
 "people": [{"slug": "morgan-hale", "name": "Morgan Hale"}], "kinds": [{"kind": "rework", "label": "Sent back"}],
 "projects": ["console"], "unread": [], "damaged": []}
```
- A row is any ledger line that is not a staff change (`founded`, `reopened`, `renamed`, `hired`, `fired`, `paused`,
  `resumed`). `kind` is `accept`, `rework`, `override` or `escalated` (a review's verdict, the last one escalated to
  the CEO); `approved`, `denied` or `returned` (a `decided` row, by its `decision`); `moved_up` (an `escalated` row: a
  request moved up a level); or else the event's own name (`requested`, and any event this code does not know).
- `want` and `class` are what a request asked for and its risk class. `to` names who a `moved_up` request went to.
- `job` is the row's `job`, or else its `links.job`.
- `who` is null when the row does not name anybody, as in rows from before `--by`. `why` is the first of `escalate`,
  `why`, `reason` and `note`. Whatever a row does not hold is null.
- `record` is the whole ledger row, masked; `line` is its line in `ledger.jsonl`. `report` says the job's folder is
  there, so its report can be opened (`GET /api/office/jobs/{job}/report`).
- `total` rows match, of `of` in all. `own_left_out` is how many of the CEO's own the default leaves out (0 with `who`).
- `people`, `kinds` and `projects` are what the filters can offer, from all rows.
- `damaged` numbers the ledger lines that cannot be read. `unread` names, in words for the page, what was not read in
  full (`the ledger`, `job records`, `the team list`).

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
- `rate_limits.absent` lists the limits whose command (`claude`, `codex`) is not on the Console's PATH and for which no
  window was read: their block and their error are `null`. `rate_limits.order` is the gauge order: one with a reading
  first, then one whose command is found.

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

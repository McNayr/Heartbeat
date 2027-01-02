# Vault brain (Vault)

The operator's Obsidian vault `~/Projects/Vault` holds
every project's docs (two-way sync: [`README.md`](./README.md)) plus his own
notes, and its plugins index all of it. `scripts/vault_brain.py` lets a lane
use that as memory and as a channel to the operator, with Obsidian open or
closed. Set up 2026-12-09; plan:
`plans/2026-12-09-vault-brain.md`.
Hermes skill: `vault-brain`. Handling the Obsidian app itself (open or
closed, settings, restarts, what may be edited):
[`RUNBOOK.md`](./RUNBOOK.md).

## Commands

Run from the Heartbeat repo; add `--json` before the command for machine
output.

| Need | Command |
| --- | --- |
| What we already know about X (every project, his notes, daily logs) | `python3 scripts/vault_brain.py search 'gpu power cap after wake' --related 5` |
| Only one project | `... search 'sleep' --project SRV07` |
| Notes or sections close in meaning to a doc | `... related ~/Projects/SRV07/docs/POWER_IDLE.md [--blocks]` |
| Something only the operator can do (a click, a password, an approval) | `... task-add 'Title' --context operator --project SRV07 --lane srv07 --priority high --due 2026-12-10 --body-file F --if-absent` |
| A decision or question for him (on his Home, answered from his phone) | `... ask 'Remove the stale hook?' --option 'Remove it' --option 'Keep it' --suggest '1: ...' --until 'what waits meanwhile' --project SRV07 --lane srv07 [--priority high] [--due D] [--context-file F]` |
| What he answered | `... questions --lane srv07` (answered first; `--status all` adds closed ones), then read the note |
| After recording his answer in the lane docs | `... question-close id:<id> --note 'what Hermes did with it'` |
| Put a question set on his Home (obsidian-operator-qa notes) | `... question-set 'vault:Hermes/Questions/<Topic YYYY-MM>/<NN note>.md' --project <p> --lane <l> [--priority high] [--due D]` |
| Did he do it | `... tasks --lane srv07 --status all` |
| Close a task Hermes verified | `... task-set id:<id> --status done` (or its `vault:` path) |
| Note on a task what Hermes checked | `... task-note id:<id> 'what you checked'` (a dated `> Hermes` line) |
| Record what the lane did today | `... log 'one line' --lane srv07` |
| What works right now: Obsidian running since, settings not loaded yet, REST port, embeddings, queue | `... status` |
| Preview a write | `task-add ... --dry-run`, `log ... --dry-run` |

- `search` ranks sections (BM25 with heading and file-name boosts) and prints
  repo paths for synced project docs: edit those repo files, never the vault
  copies. `vault:` paths are vault-only notes. Hits in `backups/`, `archive/`
  and `templates/` folders count half and print `(old copy or template)`.
- `--related N` and `related` use Smart Connections' embeddings
  (`TaylorAI/bge-micro-v2`, 384 dimensions, stored in `<vault>/.smart-env`).
  They exist only for notes Obsidian has embedded; a note edited since then
  prints `(changed since embedding)`, and a new note is not embedded until
  Obsidian runs again. Free-text semantic search would need the same model
  outside Obsidian; not set up.
- `task-add` writes the TaskNotes 5 format the vault's own settings ask for
  (title as file name, `tags: [task]`, `contexts`, `projects` linking the
  project brief, ISO `dateCreated`/`dateModified`, plus `hermes_lane` so a
  later session finds its own tasks, and `id`, a UUID it prints:
  `task-set id:<id>` still finds the task after he renames it). It never
  overwrites; `--if-absent` makes a retry exit 0 and prints the existing id.
- `log` appends `- <lane> (HH:MM): text` under `# Hermes log` in
  `Daily/YYYY-MM-DD.md` (created from `Templates/Daily note.md` when missing).
  With the REST API serving, it reads the note through the obsidian-control
  helper and writes it back only if the version is unchanged (`write
  --if-match`), rereading up to three times when he typed meanwhile, so it
  never overwrites his edits; otherwise a guarded file write (`--no-api`
  forces that). Entries stay one list with no blank lines between them, and
  the same line twice is logged once. `task-set` and `task-note` edit tasks
  the same way.
- `ask` writes one note per question in `Hermes/Questions/`: frontmatter
  `type: question`, `status: open`, `priority`, `project` (a link to the
  brief), `lane`, `asked`, `id` and an empty `answer`, which he fills in with
  an option's number or his own words; the body holds the question, context,
  numbered options, Hermes' suggestion and what waits meanwhile. It never
  overwrites (`--if-absent` makes a retry exit 0). `questions` also reads
  obsidian-operator-qa set notes (`## Qn` sections with `**Answer:**` lines
  above `## Resolved`) and counts their answers. A question is *waiting*
  (nothing answered), *answered* (any answer, or `status: answered`) or
  *closed* (`status` resolved, closed or done). `question-set` and
  `question-close` change frontmatter only, plus one dated `> Hermes` line,
  version-checked like `log`; his answers stay as he typed them.

## When lanes use it

- Before researching or deciding: `search` (and `related` on the doc you
  start from). A hit in another project is often the answer or a lesson.
- Something only the operator can do: one task per ask, context `operator`,
  with what to do and why. It shows under **Tasks for you** on `Home.md` and
  in TaskNotes on his phone.
- A decision or question: `ask`, one per decision (`--priority high` only
  when work waits on it). It shows under **Questions for you** on `Home.md`,
  linked to its project, and he answers on his phone or laptop. Say it in
  chat once as a pointer; the note is the durable copy.
- Resuming a lane, and before asking him anything: `questions --lane
  <lane>` (record each answer, then `question-close`) and `tasks --lane
  <lane> --status all`. Preflight prints one `Questions:` line for all lanes.
- Closeout: one `log` line per lane session, next to the usual checkpoint.

## Vault layout

| Path | What | Who writes |
| --- | --- | --- |
| `Home.md` | dashboard the Homepage plugin opens, built for his phone from core Bases `list` views: **Questions for you** (pressing first, ‼), answered and recently closed questions, **Tasks for you**, latest project briefs, changes of the last two days, recent daily notes; open TODO counts (Dataview) in a folded callout | Hermes, version-checked |
| `Hermes/Questions/` | one note per question (`ask`), or a topic folder of question sets with a `00 Start here` index (obsidian-operator-qa) | `vault_brain.py ask`, lanes; he types the answers |
| `Projects/<name>/` | synced project docs | lanes (in the repo) and the operator |
| `TaskNotes/Tasks/` | one note per task; `TaskNotes/Views/*.base` are the plugin's views | TaskNotes, `vault_brain.py task-add` |
| `Hermes/Operator queue.base` | TaskNotes list of open `@operator` tasks (embedded in Home) | Hermes |
| `Hermes/Open TODOs.md` | Tasks query: open items in project TODO files, by folder | Hermes |
| `Daily/` | daily notes (`# Day planner`, `# Notes`, `# Hermes log`) | operator, `log` |
| `Templates/` | core Templates and Templater folder (`Daily note.md`) | operator |

## Plugins and what they are for here

- Dataview, Tasks, Bases: live views in `Home.md` and `Hermes/`. Dataview and
  Tasks queries run only inside Obsidian (the REST API has no DQL endpoint):
  lanes use `vault_brain.py` instead.
- TaskNotes 5: operator tasks; its type and contract live in `_mdbase/` and
  `mdbase.yaml` (leave those alone).
- Smart Connections: embeddings for `related`; its pane shows the operator
  related notes.
- Omnisearch: the operator's search box. Its HTTP server stays off: it answers
  any web page (`Access-Control-Allow-Origin: *`, no auth), so any site open in
  the browser could read the vault.
- TaskNotes HTTP API and MCP stay off as well; the file format is enough.
- Day Planner, Calendar: the daily notes above. Kanban, Excalidraw, Canvas,
  Advanced Slides, PDF++, Buttons, Admonition: file formats in the
  obsidian-control skill's `references/plugin-formats.md`, used on request.
- obsidian-git: the vault is not a git repo (the project repos are the
  history), so the plugin has nothing to do; Sync keeps version history.

## Settings changed (2026-12-09)


- Daily notes: folder `Daily`, format `YYYY-MM-DD`, template
  `Templates/Daily note` (core; in effect since the operator's restart at
  21:28).
- Templates folder `Templates` for core Templates and Templater.
- TaskNotes `inlineTaskConvertFolder`: `TaskNotes/Tasks` instead of the
  current note's folder, so a converted checkbox in a project doc does not
  create a task file inside the repo.
- Local REST API port 27129 (registry in the obsidian-control skill).

## Tests

Path rules: every read and write goes through `vault_path` in
`vault_brain.py`, which refuses `..`, paths outside the vault, dot-folders and
symlinks below the vault folder (exit 1, one line saying why).

`python3 scripts/vault_brain_test.py -v`: 69 tests on temporary vaults with a
fake Smart Connections index, TaskNotes settings, a daily-note template and a
fake REST helper (version-checked rewrite, a note changing mid-edit, fallback
to the file, questions: ask, states, set notes, close); never the real vault. The REST path was also checked on a
scratch note in the real vault on 2026-12-09 21:48: rewrite, no change, and a
stale version refused with exit 3. Views: a headless render of a scratch copy
(obsidian-control `render_check.mjs` with `TEXT_CHARS`) showed **Waiting on
you** listing exactly the `operator` tasks. On 2026-12-10 the new `Home.md`
rendered in the phone layout (`app.emulateMobile(true)`, 412 px wide) on a
copy of the vault: **Questions for you** listed the 7 open questions with the
pressing one first, and each Bases block gave the expected count.

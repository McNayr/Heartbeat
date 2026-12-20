# Handling the operator's Obsidian (runbook for every runtime)

For any agent working a Heartbeat lane: Hermes, Claude Code, Codex,
Antigravity, Gemini CLI. Every tool below is a script that any runtime can
run; Hermes also has skills that load the same procedures (`vault-brain`,
`obsidian-control`).

The vault: `~/Projects/Vault`. It holds the Markdown of
every Heartbeat project (two-way sync with the repos: [README.md](./README.md)),
his own notes, his task queue (TaskNotes), daily notes, and Smart Connections'
embeddings of all of it. Obsidian Sync carries it to his phone; changes made on
this machine upload only while the desktop app runs (whether Sync is set up
for this vault is still an open task for him). Recall, tasks and the daily
log: [BRAIN.md](./BRAIN.md).

## 1. Look before you touch

```bash
cd "$HEARTBEAT_HOME"
python3 scripts/vault_brain.py status
```

It reports:
- whether Obsidian runs (`running since <time>` or `closed`);
- `settings_written_since_start`: settings files written after Obsidian
  started (more below);
- whether the REST API answers (port 27129);
- embeddings (embedded, changed since embedding, not embedded);
- open operator tasks;
- today's daily note;
- whether `Home.md` exists.

`scripts/vault_sync.py --status` reports the sync. A headless Obsidian copy
that a render check started never counts as his Obsidian.

## 2. Obsidian closed or open

| | Closed | Open |
| --- | --- | --- |
| Read notes | from disk | from disk (the REST API also works) |
| Create a new note | write the file (`vault_brain.py task-add` does) | the same |
| Change an existing note | guarded file write (`vault_brain.py` does it) | only through the REST API with a version check: `vault_brain.py task-set`, `task-note` and `log` do it; for other notes use the obsidian-control helper (below) |
| His phone | gets nothing new from this machine | gets changes through Obsidian Sync |
| Smart Connections | no new embeddings | embeds new and changed notes |

- Never quit, restart or kill his Obsidian unless he asks: it closes every
  vault window, and quitting can drop what he is typing.
- Start it only when he says yes or a project's spin-up step does, and only
  while `obsidian_api.py status` says the API does not serve the vault.
  Starting opens a window on his screen and takes focus. Command:
  `uwsm-app -t service -- obsidian 'obsidian://open?vault=Vault'`
  (details: obsidian-control `SKILL.md`, "Local setup"). Otherwise leave
  him a task.
- `obsidian_api.py active` gives the path of the note he has open, without its
  content. Avoid writing to that note while he works in it.
- The REST API serves one vault per port. `obsidian_api.py status` says
  whether port 27129 serves this vault. "cannot reach" means Obsidian is
  closed, or another vault took the port; the port registry is in
  obsidian-control `references/local-vault-inventory.md`.

## 3. Where to write

| What | Where | How |
| --- | --- | --- |
| Project docs | the repo: `~/Projects/<name>/...` | normal edits; the sync copies them to `Vault/Projects/` within about 20 s. Never edit the vault copy |
| Something only he can do (a click, a password, an approval in an app) | `TaskNotes/Tasks/` | `vault_brain.py task-add ... --context operator` (one task per ask) |
| A decision or question for him | `Hermes/Questions/`, listed on `Home.md` under **Questions for you** and answered from his phone or laptop | `vault_brain.py ask '<question>' --option ... --project <p> --lane <l>`; three or more related questions: one note per topic (obsidian-operator-qa), then `question-set <note> --project <p> --lane <l>` so Home lists it |
| What Hermes verified about a task | that task's body | `vault_brain.py task-note id:<id> '...'` |
| What a session did | `Daily/YYYY-MM-DD.md`, `# Hermes log` | `vault_brain.py log '...' --lane <lane>` |
| Hermes's own vault notes (views, questions, diagrams) | `Hermes/` | obsidian-control formats |
| `Home.md` | his dashboard | version-checked edits only (obsidian-control helper) |
| `Templates/`, `_mdbase/`, `TaskNotes/Views/`, `.smart-env/` | his templates, the TaskNotes schema and views, embeddings | never |
| `.obsidian/` | settings | section 4 |

## 4. Changing settings

Back up the file first, to `~/.hermes/backups/obsidian-vault/<stamp>/`.

When a change loads depends on the file:

| File | Loads |
| --- | --- |
| core settings in `.obsidian/*.json` | when Obsidian starts (checked for `daily-notes.json` and `templates.json`; assume the same for the rest) |
| a plugin's `data.json`, when its `main.js` has `onExternalSettingsChange` (today: TaskNotes, Templater, Excalidraw, Git) | at once: the plugin rereads the file |
| any other plugin's `data.json` (Dataview, Tasks, Homepage, Local REST API, ...) | at the plugin's next load (toggle or restart). While it runs it may save its own settings over your edit: change these while Obsidian is closed, or ask him to change the setting in Obsidian |

`vault_brain.py status` lists every settings file written after Obsidian
started (its own writes in the first 2 minutes are excluded).
- One you wrote is not loaded yet, unless it is marked `(reloads itself)`:
  leave him a restart task.
- After his restart the list is empty.
- One he changed in Obsidian's settings is already live.

Never turn on:
- Omnisearch's HTTP server: it answers any web page, so any site in his
  browser could read the vault;
- the TaskNotes HTTP API or MCP;
- Templater's "Trigger on new file creation": synced docs quote `<% %>`;
- Image Converter's "process all vault images".

Never run `git init` in the vault, and never edit `_mdbase/`.

## 5. Checking what he will see

- **Behavior and views**: a headless Obsidian on a scratch copy of the vault,
  never his window. Recipe: obsidian-control
  `references/render-check.md`; script `render_check.mjs`.
  - `NOTES` with `TEXT_CHARS=3000` returns each note's rendered text.
  - `EVAL` runs one expression in that copy. Examples: read
    `app.internalPlugins.getPluginById("daily-notes").instance.options`, or
    run the command `daily-notes` and see which file opens.
  - **His phone**: `EVAL='app.emulateMobile(true)'` once switches the copy
    to the phone layout (it reloads, and stays so in that copy;
    `app.emulateMobile(false)` undoes it); then render at `"w": 412`. A Bases
    table there shows only the columns that fit (about three), so Home uses
    `list` views. Community plugins reach the phone only when Sync carries
    them, so Home relies on core Bases, not Dataview.
  - Each `NOTE` line has `bases`: every Bases block's result count, error
    and rows or list items as text. A narrow desktop window hides table rows
    (the sidebar takes the width): render at phone size or 1400 wide.
- **Trust text, not pictures.** If you cannot read a screenshot, it proves
  nothing; check the rendered text.
- **Test a check before you rely on it.** Local REST API 5.6.0 has no
  `/periodic/` routes and no Dataview (DQL) query: neither appears in its
  code. Such a request fails whatever the settings are, so it proves nothing
  about them.

## 6. After he restarts Obsidian or answers

- **Restart**:
  1. `vault_brain.py status`: `running since` should show the new start, and
     `settings_written_since_start` should be empty.
  2. `obsidian_api.py status`: the API serves this vault.
  3. Check behavior headlessly if it matters (section 5).
  4. Then close his restart task: `task-note id:<id> '<what you checked>'`
     and `task-set id:<id> --status done`.
- **Answers**: `vault_brain.py questions --lane <lane>` (answered ones
  first) when a lane resumes and before asking him anything. Read each
  answer whole in the note: the `answer` property of a short question, or the
  text under each `**Answer:**` of a longer one. Record it in the lane's docs,
  then `question-close <vault:path or id:<id>> --note '<what you did>'`: he
  sees that line in the note, and Home moves it to **Closed lately**. An
  unclear answer gets a follow-up question, never a guess. Leave his words
  as they are. Preflight prints one `Questions:` line for all lanes.
- **Tasks**: `vault_brain.py tasks --lane <lane> --status all`. `done` means
  he says he did it: verify what you can before building on it.
- **His edits in Obsidian** reach the repos through the sync. A
  `copied vault -> repo` line in `~/.local/state/heartbeat-vault-sync/sync.log`
  marks them. Keep them, and commit them with your change.

## 7. Tools

| Tool | Path | Use |
| --- | --- | --- |
| `vault_brain.py` | Heartbeat `scripts/` | `status`, `search`, `related`, `tasks`, `task-add`, `task-set`, `task-note`, `ask`, `questions`, `question-set`, `question-close`, `log` ([BRAIN.md](./BRAIN.md)); exit 3 = the task or question exists, or the note changed during the edit |
| `obsidian_api.py` | `~/.hermes/skills/note-taking/obsidian-control/scripts/` | REST helper; set `OBSIDIAN_VAULT_PATH=~/Projects/Vault` |
| `vault_sync.py` | Heartbeat `scripts/` | `--status`, `--list`, `--once --dry-run` ([README.md](./README.md)) |
| `render_check.mjs` | obsidian-control `scripts/` | headless render and `EVAL` checks on a scratch copy |

`obsidian_api.py` commands (`--help` lists them all):
- reading: `status`, `read` (prints the version on stderr), `version`, `ls`,
  `where`, `search`, `query`, `tags`, `active`;
- changing a note: `create` (never overwrites), `write --if-match`, `append`
  or `prepend --heading`, `set` (one frontmatter field), `patch`,
  `move-heading`;
- `run`, `open`, `delete` and `move` act in his window or on his files, so
  they need `--yes`;
- exit 3: the note changed since you read it. Read again and redo the edit;
  never force it.

Never print, copy or quote
`.obsidian/plugins/obsidian-local-rest-api/data.json`: it holds the API key.
The helper reads the key itself.

Plugin file formats (TaskNotes, Bases, Kanban, Canvas, Excalidraw, Dataview,
Tasks, Slides): obsidian-control `references/plugin-formats.md`. In Hermes:
`skill_view(name='obsidian-control', file_path='references/plugin-formats.md')`.
Other runtimes: read
`~/.hermes/skills/note-taking/obsidian-control/references/plugin-formats.md`.

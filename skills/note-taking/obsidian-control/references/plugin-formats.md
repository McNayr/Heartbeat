# Plugin file formats

Checked 2026-11-07 against the operator's installed versions. Labels: **code** means the strings or keys below were found in the installed plugin or app code; **docs** means the plugin's documented syntax, not checked in code; **render untested** means never seen rendered, so ask the operator to glance at the first file of each kind.

## Kanban: obsidian-kanban 2.0.51 (code; render untested)

A board is one markdown file:

````markdown
---

kanban-plugin: board

---

## Waiting on operator

- [ ] Confirm the middle lot (note 01)
- [ ] Lease renewal notice @{2026-12-01}

## Hermes drafting

- [ ] ACDEC memorial explicativo (Spanish)

## Done

**Complete**
- [x] CRIM parcel lookup


%% kanban:settings
```
{"kanban-plugin":"board"}
```
%%
````

- Lanes are `## ` headings; cards are `- [ ]` items; indented lines belong to the card above.
- `**Complete**` directly under a lane heading makes it the completion lane.
- Archive (optional): `***`, then `## Archive` after the last lane.
- Card dates `@{YYYY-MM-DD}` (date trigger `@`, default format) are board-only. Use the Tasks form (`📅 YYYY-MM-DD`) when the date must also show in Tasks queries and Day Planner; pick one form per board.
- The settings block is always last; `{"kanban-plugin":"board"}` is the minimum.
- With Tasks enabled, checking a card, or dragging it into or out of the `**Complete**` lane, runs Tasks' `apiV1.executeToggleTaskDoneCommand` (code), so `✅ date` is added or removed and 🔁 recurrence works. Cards in Tasks emoji format get done dates automatically.

## Tasks: obsidian-tasks-plugin 8.6.0 (code: emoji format is the default; no settings file)

```markdown
- [ ] Send lease renewal notice to the lessor 📅 2026-12-01 ⏫
- [ ] Call Finanzas x4032 ⏳ 2026-11-10
- [x] Pull CRIM parcels ✅ 2026-11-06
```

| Field | Emoji |
| --- | --- |
| due, scheduled, start | 📅, ⏳, 🛫 |
| created, done, cancelled | ➕, ✅, ❌ |
| recurrence | 🔁 every week |
| priority, highest to lowest | 🔺 ⏫ 🔼 🔽 ⏬ |
| id, depends on | 🆔 abc123, ⛔ abc123 |

Metadata goes after the description; dates are `YYYY-MM-DD`. Query block (docs):

````markdown
```tasks
not done
path includes Claude sessions/Cove permits 2026-11
sort by due
```
````

The vault registers the Tasks query-default properties (`TQ_short_mode`, `TQ_show_tree`, and so on); set them in a note's frontmatter to style every query in that note.

Tasks 8.6 disables JavaScript in queries by default (render-checked): `group by function …`, `filter by function …` and `sort by function …` show "JavaScript is now disabled in Tasks queries by default". Use built-ins: `group by heading` (board lanes), `sort by tag` (first tag, so the owner when cards start with it), `group by tags` (lists a card once per tag, so multi-tag cards repeat). Tasks queries inside callouts (`> ```tasks`) render fine. Boolean filters need each part in parentheses: `(tags include #owner/x) OR (tags do not include #owner/)`. Also render-checked (Tasks 8.7.0, 2026-12-09): `filename includes TODO`, `path does not include /archive/`, `group by folder`, `sort by path`, `short mode`.

## Dataview 0.5.68 (docs)

````markdown
```dataview
TABLE status, topic
FROM "Claude sessions/Cove permits 2026-11"
WHERE status
SORT file.name ASC
```
````

Inline fields: `Owner:: Municipio`. Avoid `dataviewjs` (JavaScript). Queries cannot run through the REST API (5.6.0 has no DQL content type).

Render-checked with Dataview 0.5.68 on 2026-12-09: `TABLE WITHOUT ID`, `link(file.path, "text")`, `regexreplace(file.folder, "^Projects/([^/]+).*$", "$1")`, `length(filter(file.tasks, (t) => !t.completed))`, `!contains(file.path, "/archive/")`, `dateformat(file.mtime, "yyyy-MM-dd HH:mm")`, `WHERE file.mtime >= date(today) - dur(2 days)`.

## Bases: core plugin, Obsidian 1.15.0 (code: functions and keys present; render untested)

`Questions.base` (YAML), or the same YAML inside a ```` ```base ```` block in a note:

```yaml
filters:
  and:
    - file.inFolder("Claude sessions/Cove permits 2026-11")
    - file.ext == "md"
properties:
  status:
    displayName: Status
views:
  - type: table
    name: Questions
    order:
      - file.name
      - status
      - topic
```

File functions present: `inFolder`, `hasTag`, `hasLink`, `hasProperty`. Views: `table`, `cards`. Other top-level keys: `formulas`, `summaries`; per view: `filters`, `order`, `limit`, `groupBy`. Embed with `![[Questions.base]]`.

## TaskNotes 4.18.2 (settings file and plugin-made views; render untested)

One note per task in the tasks folder (default `TaskNotes/Tasks`, title in the file name). With the default identification method `tag`, a note is a task when its frontmatter tags include `task`; the plugin's views (`TaskNotes/Views/*.base`, made on first start) filter on `file.hasTag("task")`. Read statuses, priorities and property names from `.obsidian/plugins/tasknotes/data.json` (`customStatuses`, `customPriorities`, `fieldMapping`), since operators rename them.

```markdown
---
title: Time the Zoni climb
status: open
priority: normal
contexts:
  - his-call
dateCreated: 2026-11-13T07:59:17-05:00
dateModified: 2026-11-13T07:59:17-05:00
tags:
  - task
---

Body: what to do and why, with [[links]].
```

Defaults: statuses none/open/in-progress/done, priorities none/low/normal/high; `due` and `scheduled` take `YYYY-MM-DD`. Embed a board in a dashboard with `![[TaskNotes/Views/kanban-default.base]]`. Runs on mobile (`isDesktopOnly` false). In a vault with TaskNotes, keep tasks there rather than starting a second Kanban board or Tasks checklist.

## TaskNotes 5.2.0 (code, plus a render check of a filtered view, 2026-12-09)

- Task notes look as in 4.x. With `storeTitleInFilename: true` (the default) the title is the file name, and TaskNotes reads it from there (`mapFromFrontmatter(..., storeTitleInFilename)`): write no `title:` key. With it false, write `title:` and any unique file name.
- 5.x keeps a typed description of task notes in the vault: `mdbase.yaml` at the root and `_mdbase/` (`types/task.md` holds the JSON schema of the frontmatter, `contracts/tasknotes.task/<version>.md` the portable contract, `settings/dev.tasknotes.md` shared settings such as NLP triggers). Read `_mdbase/types/task.md` for the exact fields before writing tasks in an unfamiliar vault. Never edit or delete `_mdbase/`.
- Extra frontmatter keys are allowed (`additionalProperties: true`). Heartbeat adds `hermes_lane: <lane>` to find its own tasks.
- `_mdbase/types/task.md` declares a lifecycle: on create set `id` (a UUID, unique per type), `dateCreated` and `dateModified`; on update set `dateModified`. TaskNotes 5.2.0's own code writes no `id` (no generator in `main.js`), so a tool that creates task notes should write one: Heartbeat writes a `uuid4`, and `vault_brain.py task-set id:<id>` finds the task after a rename. Adding `id` later to an existing task through the REST helper's `set` keeps the rest of the frontmatter as it was (checked 2026-12-09).
- Views are `.base` files with view `type: tasknotesTaskList` (also kanban, calendar and agenda views). A custom view renders inside a note with `![[X.base]]`. Filter by context with `contexts.contains("operator")`: tasks without contexts drop out without errors (render-checked 2026-12-09 by rendered text: with five tasks, one without contexts, an unfiltered view listed 5 and the `operator` view 4). Sort with `- column: due` plus `direction: ASC`; a per-view `limit: 20` works.
- `inlineTaskConvertFolder` defaults to `{{currentNotePath}}`, so converting a checkbox puts the new task note next to the note it came from. In a vault whose folders sync to repos, set it to the tasks folder.
- HTTP API (off by default: `enableAPI`, `apiPort` 8080 in every vault): binds 127.0.0.1 and takes an optional Bearer token `apiAuthToken`. Routes include `/api/tasks`, `/api/tasks/query`, `/api/nlp/create`, `/api/time/*`, `/api/pomodoro/*`, `/api/docs` (OpenAPI), and `/mcp` when `enableMCP` is on. Files are enough for Hermes. Enable it only with a token and a port from the registry.
- The plugin reloads `data.json` when the file changes on disk (`onExternalSettingsChange`), so a settings edit made while Obsidian runs applies at once. Back the file up first.

## Smart Connections 4.7.2 (code and the operator's index, 2026-12-09)

- Local embeddings, computed inside Obsidian. The model is set in `.smart-env/smart_env.json` under `smart_sources.embed_model`: the `transformers` adapter with `TaylorAI/bge-micro-v2` by default. `.smart-env/embedding_models/embedding_models.ajson` gives `dims` (384). Notes under 200 characters are skipped (`min_chars`).
- Storage: `.smart-env/smart_sources/smart_sources.ajson` holds one line per note, `"smart_sources:<path>": {...},`. It is append-only: the last line for a key wins, and `null` deletes. A record's `embedding.default.<mf file>.file_i` indexes a vector in the binary `smart_sources/<mf file>` (float32 little-endian, `dims` floats per vector). Sections: `blocks_data` inside the same record, keyed like `#Heading#Sub`, with `lines` [first, last] and vectors in `smart_blocks/<mf file>`.
- Freshness: `last_import.mtime` (ms) and `last_import.hash`. A note modified after `last_import.mtime` still has its old vector. Re-embedding happens only while Obsidian runs.
- Reading it offline (stdlib, no model): Heartbeat `scripts/vault_brain.py` (`related`, `search --related`). A free-text query needs the same model to embed the query; the vault's vectors cannot be compared with another model's.
- `.smart-env` is a dot-folder: Obsidian Sync skips it, and each device builds its own.

## Canvas: core, JSON Canvas 1.0 (docs; render untested)

`Permit flow.canvas`:

```json
{
  "nodes": [
    {"id": "suri", "type": "text", "text": "**SURI**\nRegistro de Comerciante", "x": 0, "y": 0, "width": 240, "height": 100, "color": "4"},
    {"id": "acdec", "type": "file", "file": "Claude sessions/Cove permits 2026-11/02 ACDEC endoso.md", "x": 320, "y": 0, "width": 360, "height": 240},
    {"id": "grp", "type": "group", "label": "Before opening", "x": -40, "y": -60, "width": 760, "height": 340}
  ],
  "edges": [
    {"id": "e1", "fromNode": "suri", "fromSide": "right", "toNode": "acdec", "toSide": "left", "toEnd": "arrow", "label": "then"}
  ]
}
```

Node types `text`, `file`, `link` (with `url`), `group` (with `label`). Colors `"1"` to `"6"` (red, orange, yellow, green, cyan, purple) or `"#rrggbb"`. Ids must be unique.

## Excalidraw: obsidian-excalidraw-plugin 2.29.1 (code)

- Easiest: write a standard Excalidraw scene (`{"type":"excalidraw","version":2,"source":"hermes","elements":[...],"appState":{...},"files":{}}`, see the `excalidraw` skill) to `Excalidraw/<Name>.excalidraw`. The plugin registers the `excalidraw` extension, so the file opens directly, and its command `convert-excalidraw` converts it to the native format.
- Native files are `.excalidraw.md` (this vault's setting) with frontmatter `excalidraw-plugin: parsed` and sections `# Excalidraw Data`, `## Text Elements`, `## Embedded Files`, `## Drawing` holding a `compressed-json` block (compression on). Let the plugin write those; do not hand-edit them.
- Settings: drawings folder `Excalidraw/`, template `Excalidraw/Template.excalidraw`.

## Charts: obsidian-charts 3.9.0 (docs; render untested)

````markdown
```chart
type: bar
labels: [Permiso Único, ACDEC endoso, Patente provisional]
series:
  - title: Indicative fee (USD)
    data: [260, 100, 25]
beginAtZero: true
```
````

Types: bar, line, pie, doughnut, radar, polarArea. Command `chart-from-table-column` builds a chart from a markdown table (UI).

## Advanced Slides 1.20.0 (code: separators are configurable regexes; docs for the defaults)

Slides split on a line `---` (blank line before and after), vertical slides on `--`, speaker notes after a `note:` line. Preview: command `obsidian-advanced-slides:open-advanced-slides-preview` (UI, on request); export from the preview.

## Day Planner 0.35.1 (settings file; docs for syntax)

Time-blocked tasks in the daily note under the configured heading (`# Day planner`, level 1):

```markdown
# Day planner

- [ ] 09:00 - 09:30 Call Finanzas x4032
- [ ] 10:00 - 10:20 Call ACDEC
```

It also shows Tasks items that carry a `⏳` scheduled date. Daily notes use core-plugin defaults (vault root, `YYYY-MM-DD.md`).

## Others

- Tables (core markdown; docs, render untested): inside a table cell, escape the pipe of a wikilink alias as `[[Note\|alias]]`, or the row splits into an extra cell at the `|`. A plain `[[Note]]` needs no escape. In a Python string literal that is `\\|`.
- Templater 2.26.0: `<% tp.date.now("YYYY-MM-DD") %>` and similar run on insert or file creation. Use them only in template files, on request. Folder templates (code, plus a run in the scratch vault): *Trigger Templater on new file creation* is stored per device in localStorage `templater-local-settings`, not in `data.json`, so only the operator can switch it on (laptop and phone separately). *Template matching mode* `folder` with `folder_templates: [{folder, template}]` then fills **empty** new notes in that folder; a note created with content is left alone. `tp.file.move("Folder/Name")` inside the template renames the new note. Templater 2.27.0 (code, 2026-12-09) keeps `trigger_on_file_creation_mode` (default `none`) in `data.json`, merges a partial `data.json` with its defaults (so `{"templates_folder": "Templates"}` alone is enough), and reloads the file when it changes on disk.
- Homepage 4.6.0 (code): with no `data.json` the defaults apply: `Home.md`, open on startup, open mode "Replace all open notes". A `Home.md` at the vault root is enough; "Homepage: Set to active file" picks a different note.
- PDF++ 0.40.31: page links `[[file.pdf#page=3]]`, only for PDFs inside the vault. Copying project PDFs in is an operator decision (privacy, sync).
- Omnisearch 1.32.0: keep its HTTP server off (`httpApiEnabled`). When on, it listens on `localhost:51361` with `Access-Control-Allow-Origin: *` and no authentication (code, 2026-12-09), so any web page open in a browser could query the vault. Hermes searches with files (Heartbeat `scripts/vault_brain.py search`) or the authenticated REST API. PDF and image indexing need the Text Extractor plugin (not installed).
- Enhancing Export 1.11.4: needs pandoc; command id `obsidian-enhancing-export:obsidian-enhancing-export:export` (the prefix is doubled).
- Admonition 12.0.11: `ad-<type>` code blocks. Write Obsidian's native callouts (`> [!note]`) instead: they render without the plugin, on the phone too.
- Buttons 0.9.13 (docs): ```` ```button ```` blocks (`name`, `type command|link|template`, `action`) run palette commands by their palette name. Take names from `$OBS commands --grep`, and add buttons only on request, since they run commands in the operator's window.
- Core Daily notes: `.obsidian/daily-notes.json` (`folder`, `format` in moment syntax, `template`, `autorun`). Absent means vault root, `YYYY-MM-DD`, no template. Calendar and Day Planner use it. A file written while Obsidian runs was not seen to apply live (2026-12-09), so plan on a restart.
- Homepage 4.6.0 render-checked 2026-12-09: a vault-root `Home.md` is enough, with no `data.json`. The dashboard can embed a TaskNotes `.base`, Dataview tables and Tasks queries.
- obsidian-git 2.44.0 in a vault that is not a git repo does nothing; do not `git init` a synced vault without the operator's decision.
- Claudian (`realclaudian`) 2.3.39: Claude Code, Codex or OpenCode in a side panel with the vault as working directory; no Hermes provider. A vault-root `CLAUDE.md` would brief it: operator decision.
- UI only, nothing for Hermes to write: Table Editor, Highlightr (renders `<mark style="background: #...">`), Emoji Toolbar, URL into selection, Auto Link Title, Natural Language Dates, Iconize, Checklist, Calendar, Periodic Notes (no periods enabled), Image Converter (annotate images in the UI; never "process all").

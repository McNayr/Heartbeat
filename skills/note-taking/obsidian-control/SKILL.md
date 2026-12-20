---
name: obsidian-control
description: "Use when driving Obsidian or its plugins. REST API first."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [obsidian, rest-api, mcp, vault, kanban, tasks, dataview, bases, canvas, excalidraw]
    related_skills: [obsidian, obsidian-operator-qa, excalidraw]
---

# Obsidian Control

The operator keeps Obsidian open and types in the same notes Hermes reads and writes. This skill drives the running app through the **Local REST API with MCP** plugin, so every edit is checked against the version the operator has on screen, and it lists the file formats the installed plugins read. Plain offline file work: the stock `obsidian` skill. Asking the operator questions through notes: `obsidian-operator-qa`.

## When to Use

- Obsidian is, or may be, open on the vault you are about to read or change.
- You need a plugin's file format: Kanban board, Tasks, Dataview, Bases, Canvas, Excalidraw, Charts, Advanced Slides, Day Planner.
- You need Obsidian itself to act: search its index, find notes by frontmatter, rename with link updates, run a plugin command.
- Not for bulk reading of a closed vault: use file tools and the stock `obsidian` skill.

## Helper

```bash
OBS="python $HOME/.hermes/skills/note-taking/obsidian-control/scripts/obsidian_api.py"   # several vaults open: export OBSIDIAN_VAULT_PATH='<vault path>' (a --vault inside $OBS breaks on spaces)
$OBS status    # API up, authenticated, serving this vault
$OBS active    # path of the note the operator is on (content not printed)
```

Stdlib only. It reads the API key, port and CA certificate from `<vault>/.obsidian/plugins/obsidian-local-rest-api/data.json` at run time and never prints the key. Do not print, copy or quote that file yourself.

Any script that makes several vault edits, a publish run or a one-off update alike, imports `scripts/vault_edits.py` instead of re-implementing them: `create` (refuses ID numbers, roster names and local `file:///` links; a narrow `allow=` regex exempts named public document numbers such as `GAO-26-107225`; never overwrites; reads back), `edit` (fresh read, skips the open note, one If-Match write, needle read-back), the transforms `replace_once` (rerun-safe, also for an append written as `replace_once(A, A + B)`), `lane_insert` (pass the lane's whole heading line, `lane_insert('## This week', card)`: it matches that line exactly), `insert_subbullet`, `append_to_line` (adds to the end of a line found by its start, for Home's growing link lines) and `chain`, and `spot_check` (the verification callout under a helper draft's summary).

| Command | Does |
| --- | --- |
| `read PATH [--format json\|map]` | content (version on stderr); `json` adds frontmatter, tags, links, `version`; `map` = heading tree for targets |
| `version PATH` | current version token |
| `create PATH --file F\|- or --text T` | new note; refuses to overwrite (exit 3); creates folders |
| `append\|prepend PATH --heading 'H1::H2' --text T [--if-match V] [--once]` | edit one section; `append` without `--heading` adds a paragraph at the end |
| `set PATH KEY VALUE [--json] [--if-match V]` | frontmatter field, created if missing |
| `append\|prepend ... --create-heading`, `move-heading ... --place first\|last`, `patch PATH JSON\|@file --if-match V`, `open PATH --new-leaf --yes`, global `--insecure` | create a missing heading; where a moved section lands; a raw PATCH instruction; open in a new tab; skip TLS only when the plugin certificate is missing |
| `move-heading PATH --heading 'H1::Q3' --to 'H1::Resolved'` | move a section; text byte-identical, heading level adjusted |
| `write PATH --if-match V` | whole-note write of text built from a read made just before: the way to insert inside a section (under a bullet, into a board lane); never from an older copy; `--force` skips the check (never on co-edited notes) |
| `where KEY VALUE --glob 'Folder/*'`, `query JSONLOGIC` | notes by frontmatter (JsonLogic, extra ops `glob`, `regexp`) |
| `search TEXT` | Obsidian's own text search |
| `ls [DIR]`, `tags`, `plugins` | listings; `plugins` reads config only and works with Obsidian closed |
| `commands --grep X`, `run ID --yes`, `open PATH --yes`, `move SRC DST --yes`, `delete PATH --yes [--permanent]` | change the operator's window or files |
| `mcp-tools [--schema NAME]`, `mcp-call TOOL JSON` | the plugin's 20 MCP tools |

Exit codes: 0 ok, 1 error (404, API down), 2 usage or guard, **3 = HTTP 412** (changed since your version, or the create target exists), **4 = HTTP 409** (`--once` text already present).

## Co-editing rules

1. Start with `status`. If it fails, Obsidian is closed or the plugin is off (a new vault has no community plugins, and `status` reports the Local REST API plugin has no settings; installing it is the operator's step): read with file tools, and write only to notes Hermes created that nobody else edits. Create them with `write_file` after checking the path is free, since it overwrites. To change one later, first confirm its mtime still equals your own write (nobody has saved it since), then replace exact strings and swap the file in with a temp file plus `os.replace` in the same folder; a newer mtime means the operator edited it, so stop. Team notes (a board, standups) take edits from phones through Sync, so get Obsidian running instead: the project's spin-up script, or the launch recipe under Local setup.
   For reading copies of repo docs, keep a guarded sync script in the
   project (example: a project's `tools/vault_sync.py`). It rebuilds each
   copy from the committed doc under a short header naming the commit, and
   keeps the note's 'Your notes' section. It skips any copy with lines the
   repo doc never had, or with ==/%% markup (the owner's marks), and checks
   the mtime again right before writing. Re-run it after each doc commit.
   For copies the operator edits too (two-way), use the pattern of Heartbeat
   `scripts/vault_sync.py`: the hash at the last sync picks the direction,
   both-changed keeps the newer and saves the other as a `.conflict-` note,
   every overwrite or delete is copied to a trash first, mass deletes and
   vanished folders are refused, and repo text with token or ID-number
   patterns is held back. A two-way copy stays byte-identical.
2. Before editing an existing note, run `active`. If it prints that note, or `.obsidian/workspace.json` lists it as open, edit it only when the operator asked for this edit now. One exception covers Hermes' own dashboard notes that the Homepage plugin opens at start: if Hyprland's focused window is not that vault's Obsidian window (`hyprctl activewindow -j`, after the environment export under Local setup), no keystrokes can be waiting to save. If the note still matches Hermes' last write (same size or content), a version-checked `write` is then safe; re-read it a few seconds later (rule 8). Used on 2026-11-13 for the hybrid apoclypse bike vault's Home while Herdr had focus.
3. Edit through the helper with `--if-match <version>` read just before composing the change, never with `write_file`, `patch` or shell redirection on an operator note. Exit 3: re-read and redo once. A second exit 3 means someone is editing (the operator at the desk, or an edit syncing in from a phone): stop and tell the operator.
4. The version token is the plain ETag of a markdown read or of any write (`version`, or `version` inside `read --format json|map`). The `W/"..."` header on a JSON read is not a version and always fails `If-Match`.
5. New notes: `create` (never overwrites). Appends that might be retried: `--once` (exit 4 means the text is already there; treat as done).
6. Operator text is moved, never rewritten: `move-heading` for whole sections, `append` for additions.
7. `open`, `run`, `move` and `delete` need `--yes`, and `--yes` needs an operator request in this conversation: they steal focus, change the layout or touch their files. `move` goes through Obsidian (`fileManager.renameFile`). With *Automatically update internal links* off (the 1.15 default; `alwaysUpdateLinks` absent from `app.json`), moving a note that other notes link to opens an **Update links** dialog in the operator's window (Always update / Just once / …). The move call, and any write to the moved note, then hangs until they answer (seen 2026-11-07). Do not edit the notes the dialog will rewrite before it is answered. To avoid the dialog, rewrite the links to the destination path first (version-checked edits), then move; nothing links to the old path any more, so no dialog should open (reasoned from the 1.15 code, untested). Otherwise warn the operator before moving and run the helper under `timeout 60`. A vague "make sure it looks right" is not a request to open anything: check rendering offscreen (`references/render-check.md`).
8. If-Match sees only what is saved on the desktop: keystrokes still inside Obsidian's save delay and phone edits still syncing are invisible to it. For a note someone is typing in right now, make the smallest edit, then re-read after a few seconds and confirm their text and yours are both there.

## Plugin formats

Exact syntax, versions and how each was verified: `references/plugin-formats.md`. Team board + dashboard + standup notes (layout, card format, done dates, standup loop): `references/team-board-and-standups.md`.

| Plugin | Hermes writes |
| --- | --- |
| Kanban | board note: `kanban-plugin: board` frontmatter, `##` lanes, `- [ ]` cards, `%% kanban:settings` block last |
| Tasks | `- [ ] text 📅 2026-12-01` (emoji format) and ```` ```tasks ```` query blocks |
| Dataview | ```` ```dataview ```` TABLE/LIST blocks, `key:: value` inline fields (not runnable over the API) |
| Bases (core) | `.base` YAML (filters, properties, views) or a ```` ```base ```` block |
| Canvas (core) | `.canvas` JSON Canvas (nodes, edges) |
| Excalidraw | standard scene JSON saved as `.excalidraw` (opens directly) |
| Charts | ```` ```chart ```` YAML block |
| Advanced Slides | slides split by `---` lines, vertical `--`, `note:` speaker notes |
| Day Planner | `- [ ] 09:00 - 09:30 task` under `# Day planner` in the daily note |
| Templater | template files only, on request |
| TaskNotes 5 | one note per task (title = file name), `tags: [task]`; views are `.base` files (`tasknotesTaskList`); schema in `_mdbase/` |
| Smart Connections | nothing; read its index offline (`.smart-env`, Heartbeat `scripts/vault_brain.py related`) |

## Choosing the path

| Need | Path |
| --- | --- |
| Read or grep many notes nobody is editing | file tools (`read_file`, `search_files`) |
| Change a note the operator may touch | helper with `--if-match` |
| Notes by status or field | `where` or `query` |
| Dataview results | not over the API (DQL is HTTP 400): read the files, or write a block for the operator to view |
| Rename or move with link updates | `move --yes` |
| Recall across the Heartbeat vault (Vault), Obsidian open or closed | `vault-brain` skill: `vault_brain.py search` / `related` (files plus Smart Connections' vectors) |
| Heartbeat lanes in Vault: operator tasks, notes on tasks, the daily `# Hermes log`, what may be touched | `vault-brain` skill (`task-add`, `task-set`, `task-note`, `log`, version-checked through this helper while Obsidian runs) and Heartbeat `integrations/obsidian/RUNBOOK.md` |
| Plugin actions (export, archive cards) | `commands --grep`, then `run --yes` on request |
| PDF of a note for the operator | `pandoc NOTE.md -o OUT.pdf -d obsidian-pdf` (LaTeX/xelatex, see Pitfalls), or `python scripts/note_to_pdf.py 'Folder/Note.md' OUT.pdf` (pandoc to HTML, headless Chromium, no LaTeX); both print folded callouts open; write OUT outside the vault, e.g. `~/Downloads` |

## Pitfalls

- POST `/mcp/` with protocol `2026-07-28` dropped the connection (plugin 5.5.2). `2025-06-18` works: initialize, then `notifications/initialized`, then calls with the `Mcp-Session-Id` header. The helper does this.
- Ten wrong API keys per minute from one source give HTTP 429 for a minute. The helper reads the key fresh each run; never guess keys or retry in a loop.
- Two vaults open at once both default to HTTPS port 27124. Only the first vault's plugin binds it; the second vault's server never starts. The helper pointed at the second vault then fails with `CERTIFICATE_VERIFY_FAILED`, because it reaches the first vault's server, whose certificate the second vault's CA did not sign. Confirm with `ss -ltnp | grep ':2712'` (one listener). The fix in the second vault is Settings → Local REST API with MCP → Advanced settings → "Encrypted (HTTPS) server port" → that vault's port from the registry at the end of `references/local-vault-inventory.md` (one port per vault; add new vaults there, since sibling lanes pick ports too). Do it yourself when that vault is closed (`~/.config/obsidian/obsidian.json` shows `open: false` for its path): its plugin is not running, so nothing saves over the file. Back up `data.json` (0600, outside the vault, since it holds the API key and certificate; `~/.hermes/backups/obsidian-local-rest-api/`), change only `port` with a JSON load and dump plus `os.replace`, and say the fix takes effect the next time the vault opens. An open vault works too with plugin 5.5.2: its code (checked 2026-11-13) saves settings on its own only in `onload` (a missing API key or certificate, or a certificate renewal) and otherwise only from its settings tab, and it has no `onExternalSettingsChange`. So edit the file the same way, ask the operator not to touch the plugin's settings until it reloads, then restart Obsidian (Hermes may, when the operator asks: see Local setup) or have them toggle the plugin off and on. Then `$OBS status` with that vault's `OBSIDIAN_VAULT_PATH` must say the API serves it. Re-check this in the code after a plugin update. The helper reads each vault's port from that vault's own `data.json`. The certificate mismatch is what keeps edits out of the wrong vault: never pass `--insecure` to get past it.
- Templater executes `<% %>` and `<%* %>` (JavaScript): never put them in ordinary notes, only in template files the operator asked for. `dataviewjs` blocks also run JavaScript; write DQL blocks instead.
- Image Converter's "process all vault images" rewrites every image in the vault: never run it.
- Plugin settings while Obsidian runs: TaskNotes 5 and Templater 2.27 reload `data.json` when it changes on disk (`onExternalSettingsChange`). Dataview, Tasks and Homepage do not, and may save over an outside edit. Check with `grep -c onExternalSettingsChange <plugin>/main.js` before editing, back the file up, and change only the keys you mean to. Core settings files (`daily-notes.json`, `templates.json`) need an Obsidian restart.
- Never switch on Omnisearch's HTTP server or the TaskNotes API without a token: Omnisearch answers every web page (`Access-Control-Allow-Origin: *`, no auth), so any site open in a browser could read the vault.
- Enhancing Export needs pandoc (Arch package `pandoc-cli`, operator installs with sudo). Its PDF route uses LaTeX with `--pdf-engine=pdflatex`, and pdflatex stops at characters like ↔ ("Unicode character not set up for use with LaTeX"). TeX Live went in on 2026-11-09 (texlive-basic, -latex, -latexrecommended, -latexextra, -fontsrecommended, -xetex, -plaingeneric; Hermes has no sudo, so `pkexec pacman -S --needed ...`, and the operator typed the password into the Omarchy shell's polkit dialog). The fix is the pandoc defaults file `~/.local/share/pandoc/defaults/obsidian-pdf.yaml`: xelatex, Liberation fonts (Noto here lacks → and ↔), and `~/.local/share/pandoc/filters/obsidian-callouts.lua` (callouts become a quote with a bold title, folded ones open; wikilinks become plain text). The operator sets it in Obsidian under Settings > Enhancing Export > Edit Command Template > PDF > Extra arguments = `-d obsidian-pdf`. Never write the plugin's `data.json` while Obsidian runs: the plugin keeps settings in memory and saves over the file after each export. From a terminal: `pandoc NOTE.md -o OUT.pdf -d obsidian-pdf`. Built-in `workspace:export-pdf` needs neither but opens a dialog.
- Core Sync is on: the vault goes to the operator's phone, and it is the operator's backup of everything, so never suggest disabling it or excluding folders. A Relay plugin (`system3-relay`), when installed, also shares chosen folders live with other people. Read its `sharedFolders[].path` list (paths only; the file holds login data) before writing anything personal, and treat those folders as read by the whole team. Never move, share, or delete Shared Folders or other vault folders for Relay: folder work is the operator's. Never write a secret into any vault file: passwords, API keys or tokens (also not into a `CLAUDE.md`, `.mcp.json` or plugin settings Hermes creates); point the owners to a password manager. By default, also keep out EIN/SSN and other ID numbers, bank or account numbers, a private person's home address, and source documents (copy derived artifacts only). The one exception is the operator's own papers when they ask to share them, such as a filled form or a print bundle with their license copy. That is their call; handle it as `paperwork-drafting` describes, and ask before any ID copy goes in. Never share anyone else's.
- Core Sync and Relay overlap. Sync carries the whole vault to the phone, Relay folders included, unless a folder is in Sync's excluded folders. Those exclusions are set in Settings → Sync, and `.obsidian/` holds no Sync settings file, so ask the operator. Relay warns against running a second sync service on a Shared Folder.
  - Before sharing, adding or moving a Relay folder, ask whether it is excluded from Sync.
  - To prove that Relay itself syncs, type on one device and watch the text appear on the other within about a second. A file merely arriving on the phone may have come through Sync.
- Plugin command names in operator instructions: copy them from `$OBS commands --grep <plugin>`, which gives the live palette text and the id for `run` (for example `system3-relay:register-host` → `Relay: Register self-hosted server`). Do not use the plugin's website docs, whose command names drift, or dig through a plugin's minified `main.js`.
- Mobile (manifest `isDesktopOnly`): Kanban, Tasks, Dataview, Templater and Excalidraw run in Obsidian mobile. Local REST API, Enhancing Export, Advanced Slides and Claudian are desktop-only, and `file:///` links are dead on phones. A card checked on a phone gets its done date only if Tasks is enabled there. Plugin settings (such as Templater's folder) reach the phone only if Sync's plugin-settings option is on.
- Checking how a note renders: never `open --yes` for that. Run the offscreen render check (`references/render-check.md`, `scripts/render_check.mjs`).
- Checkboxes feed Tasks, Checklist and Day Planner views across the vault: use `- [ ]` only for real tasks. A one-way mirror script that copies repo docs with checkbox steps (plans, runbooks) rewrites a line-start `- [ ]` to `- ☐` in the copy, or every step lands in the operator's task views. Example: webull-investing `scripts/vault_mirror.py` (`CHECKBOX`). A two-way sync cannot rewrite text, so in such a vault scope task queries by path (`path includes Projects/<name>`) or use a Tasks global filter.
- A note whose text mentions a `sudo ...` command, piped in through a terminal heredoc, trips Hermes' privileged-command approval prompt. Write such text to a file with `write_file` first and pass `--file PATH`.

## Local setup and API details

- Versions and updates: read the running app version from `$OBS status` (`versions.obsidian`), never `pacman -Q`. On a package install, Obsidian updates its own app into `~/.config/obsidian/obsidian-<ver>.asar`, while the package (the "installer") follows the distro. Settings > About's "new installer" link offers an AppImage, but on a package install the system update brings the installer. Do not switch to an AppImage for that notice. For the launch path, flags, AppImage testing, and how to switch for real, see the Install section of `references/local-vault-inventory.md`.
- Which vault: `~/.config/obsidian/obsidian.json` lists every vault (`path`, `ts` = last opened in ms, `open`); the newest `ts` is the one the operator just made.
- Install and launch path, vault inventory, plugin versions, settings that matter (dated snapshot): `references/local-vault-inventory.md`. Refresh with `$OBS plugins` and `$OBS status`.
- Starting Obsidian from Hermes (a project's spin-up step, such as Cove's `scripts/cove_up.py`; only when `status` fails or does not serve the vault): `uwsm-app -t service -- obsidian 'obsidian://open?vault=<URL-encoded vault name>'`. It returns at once, and Obsidian gets the desktop session's environment from systemd. Plain `uwsm-app -- obsidian` blocks until Obsidian exits, and a Hermes or herdr pane may lack `WAYLAND_DISPLAY` and `HYPRLAND_INSTANCE_SIGNATURE`. An Obsidian that is already running takes the same URI and opens or focuses that vault, which steals focus (rule 7), so never send it while `status` says the API serves the vault. Then poll `status` until `api serves this vault: yes`.
- Restarting Obsidian (only when the operator asks: it closes every vault window, rule 7). Find the main process: `pgrep -f /usr/lib/obsidian/app.asar`, skipping the `--type=` helpers. Send it `kill -TERM`; it quits cleanly in about a second, and `obsidian.json` keeps every vault's `open: true`. Relaunch with `uwsm-app -t service -- obsidian` and no URI, so every vault that was open reopens. Poll `ss -ltn` for each vault's port, then run `$OBS status` (and `mcp-tools`) per vault. Verified 2026-11-13 with four vaults: all APIs were up within 14 s, and all windows came back on one workspace, each on its Homepage note. Tell the operator that, since they may keep vaults on separate workspaces. To check windows, run `hyprctl clients -j` after `export $(systemctl --user show-environment | grep -E '^(HYPRLAND_INSTANCE_SIGNATURE|WAYLAND_DISPLAY)=' | xargs)`, because a Hermes pane lacks that environment and plain `hyprctl` prints nothing.
- Endpoints, PATCH instruction fields, search, MCP handshake and tool list: `references/rest-api-and-mcp.md`.

# Render check without the operator's window

Checks how notes look in Obsidian with plugins running (Kanban board view, Tasks and Dataview results, errors). It never touches the operator's running Obsidian or vault: a separate Obsidian runs with no display, on a scratch copy, driven over the Chrome DevTools Protocol by `scripts/render_check.mjs` (Node 22+, which has a global `WebSocket`).

Verified 2026-11-07: package Obsidian 1.14.4 on `electron43`, Kanban 2.0.51, Tasks 8.6.0, Dataview 0.5.68.

## Steps

1. **Scratch vault** `RC="$TMPDIR/render-check"`:
   - Copy only the notes to check, keeping their vault paths, because queries use `path includes`.
   - Copy `.obsidian/plugins/<id>/{manifest.json,main.js,styles.css}` for the plugins they need. Never copy `obsidian-local-rest-api` (its port and key) or any `data.json`.
   - Write a `community-plugins.json` listing those ids.
   - Copy the operator's `core-plugins.json` (an object of plugin id → true/false) with `sync` and `publish` set to false. A note that uses only core markdown (callouts, tables, folded callouts) needs no plugin copies: write `community-plugins.json` as `[]`.
2. **Profile** `$RC/xdg/obsidian/obsidian.json`: `{"vaults": {"<16 hex chars>": {"path": "<scratch vault>", "ts": <epoch ms>, "open": true}}}`.
3. **Launch** with the terminal tool's `background=true` (a foreground `&` is refused):

   ```bash
   exec timeout 600 env -u WAYLAND_DISPLAY -u DISPLAY XDG_CONFIG_HOME="$RC/xdg" CHROME_DESKTOP=obsidian.desktop \
     electron43 /usr/lib/obsidian/app.asar --user-data-dir="$RC/xdg/obsidian" --ozone-platform=headless \
     --remote-debugging-address=127.0.0.1 --remote-debugging-port=9555 --remote-allow-origins='*' > "$RC/electron.log" 2>&1
   ```

   Why each part:
   - No display variables plus headless ozone means it can never show a window. If headless were unsupported, it would fail to start instead.
   - Its own config dir and user-data dir give it its own single-instance lock, so the operator's Obsidian is never contacted.
   - `CHROME_DESKTOP` keeps any protocol-handler registration on `obsidian.desktop`.
   - `timeout 600` ends the instance by itself. Size it for the whole check: a 200 s cap ended one run partway through. Any other way of stopping a running instance is a kill, which needs operator approval.
4. **Run**:

   ```bash
   CDP_PORT=9555 OUT_DIR="$RC/shots" NOTES='[{"path":"<vault path>","name":"board","w":1900,"h":1250}]' node scripts/render_check.mjs
   ```

   It enables the plugins (restricted mode off, scratch only), then opens each note in reading view in one reused tab. Per note it prints:
   - the view type (`kanban` or `markdown`)
   - Kanban lanes with card counts
   - the number of Tasks blocks and sample lines
   - Dataview output
   - any error lines

   It also saves a PNG screenshot to inspect with vision. Size each note with `w`/`h`: wide for boards, tall for dashboards. Vision downscales a tall shot (4200 px tall arrives about 1050 px tall), so its text is unreadable whole: view it once for layout, then pass `region=[0, y0, w, y1]` bands of about 1,200–1,700 px to read the callouts, tables and Sources list.

   The probe reports Kanban lanes, Tasks blocks and Dataview blocks only. For anything else (a `![[X.base]]` Bases or TaskNotes view, callouts, plain text), add `TEXT_CHARS=3000`: the result then carries `text`, the first 3,000 characters of the rendered note, and the view's rows can be checked in it as text. Pass `PLUGINS='[...]'` with every plugin the note needs, TaskNotes included: the default list is Dataview, Tasks and Kanban.

   To check behaviour instead of looks, add `EVAL='<one JavaScript expression>'`; `NOTES` may then be left out (default `[]`). It runs in the scratch instance after the plugins load and prints one line `EVAL: <JSON>`. Wrap awaits in an async IIFE. Examples: a core setting the app actually loaded (`app.internalPlugins.getPluginById("daily-notes").instance.options`), or which file a command opens (`app.commands.executeCommandById("daily-notes")`, then `app.workspace.getActiveFile()?.path`). To test settings before the operator restarts, copy the real `.obsidian/*.json` files (and the template they name) into the scratch vault first. Checked 2026-12-09: with Vault's settings, the daily-notes command opened `Daily/2026-12-09.md` from `Templates/Daily note` and wrote nothing at the vault root.

   **Phone layout**: run once `EVAL='(() => { setTimeout(() => app.emulateMobile(true), 300); return app.isMobile; })()'`. The instance reloads into the phone UI (body class `is-mobile is-phone`) and stays so in this scratch profile; `app.emulateMobile(false)` undoes it. Then render with `"w": 412`. EVAL runs before the per-note viewport is set (the headless window is 200x150 then), so read rendered views through `NOTES`, not EVAL.

   **Bases**: each NOTE line has `bases`, one entry per Bases block: `count` (the toolbar's "N results"), `loading`, `error`, `rows` (table cells joined by ` | `, header first; date cells come from their input values) and `items` (list or cards views). Mind three traps: (1) a desktop layout narrower than about 900 px leaves the note pane a few dozen px wide and tables render only their first header cell, so render at phone size or 1400 wide; (2) on a phone a table shows only the columns that fit (about three), while a `list` view shows every property inline; (3) the first block may be a stale `loading` duplicate: judge by the blocks with a count.
5. **Stop**: the launch's `timeout` ends it. `CLOSE_AT_END=1` makes the script send `Browser.close` sooner (untested). Never kill an instance without the operator's approval.

## Known behaviour

- A fresh profile downloads the current Obsidian asar into the scratch profile on first launch (network).
- The `GLDisplayEGL::Initialize failed` lines in the log are harmless (software rendering).
- Reuse one tab: detaching every leaf leaves no tab group, and `getLeaf` throws "No tab group found".
- Tasks shows `Loading...` until its cache is ready. The script waits up to 15 s per note.
- Obsidian's log timestamps are UTC (`15:09` in the log was 10:09 EST).
- One instance exited by itself (exit 0) about 13 minutes after launch; the cause was not determined. Relaunch rather than debug it.
- Reading view renders lazily: a DOM probe of a long note sees only the part in the viewport. Set the viewport height first (the script's `h`), or rely on the screenshot.
- The `errs` probe also matches the word "error" in ordinary note text ("not treated as errors" was flagged on 2026-11-18): read each hit before calling it a failure.
- A new scratch vault shows the "Do you trust the author of this vault?" dialog in the screenshots. Plugins still load, because the script turns restricted mode off, so judge the page around the dialog.

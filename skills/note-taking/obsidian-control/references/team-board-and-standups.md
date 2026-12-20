# Team board, dashboard and standups

Pattern built 2026-11-07 in the operator's vault for a business partnership. Reuse it whenever a group runs its work from Obsidian.

Labels: **render-checked** = seen rendered in an offscreen Obsidian (`render-check.md`); **code** = checked in the installed plugin code.

## Layout (one folder per team)

| File | Holds |
| --- | --- |
| `Team board.md` | Kanban lanes: Bring to standup, This week, To do, In progress, Waiting on others, Done (`**Complete**`). The only place real tasks live |
| `Team dashboard.md` | Tasks queries: overdue, due in 7 days, Bring to standup, one per person, the group, each topic tag, done in the last 7 days. Also a Dataview LIST of standups |
| `Standup/YYYY-MM-DD Standup.md` (a top-level folder the operator made, one note per meeting) | 1 Done (`done on or after <previous standup date>`, sorted by tag, plus a bullet per person), 2 Working on next (This week + In progress), 3 Bring up / unsure / need help (numbered agenda plus the Bring-to-standup query), 4 Decisions, 5 New action items (plain bullets: what, who, by when), Notes |
| `Templates/Standup template.md` (top level) | Templater folder template for `Standup/`. It renames the new note to `YYYY-MM-DD Standup`, reads the previous standup's date from the folder (the team meets most days, not every day, so Done covers the real gap) and fills in the agenda. Per-device setup, written on the dashboard as a collapsed callout: Template folder location `Templates`; *Trigger Templater on new file creation* on; Template matching mode *Folder templates* → `Standup` → the template. Run-checked in the scratch vault: an empty new note became `2026-11-07 Standup` with `previous: 2026-11-05` |
| `Home/Home.md` (moved there by the operator; Homepage finds it by name) | the operator's overview, opened at startup by the Homepage plugin's defaults: a status callout with links, the operator's tasks (overdue and due-in-7 in callouts, then everything grouped by board lane), next-standup and waiting-on lanes, a permits table, key dates, the last 5 standups. Personal queries: `path includes <team folder>` plus `(tags include #owner/<operator>) OR (tags do not include #owner/)`. Without the path line, untagged checkboxes from the whole vault leak in |
| `Paperwork/<Agency>/` (top level) | forms and drafts the operator works on (operator's choice): a vault copy of a repo draft gets frontmatter `type: draft`, `status: for review` and an info callout. No IDs or account numbers, except the operator's own filled forms when they ask to share them (privacy pitfall in `SKILL.md`) |
| `<Topic>/<Topic>.md` | a topic section (e.g. parts and materials): research, on-hand and where-to-buy tables, plus a query for its tag (`#parts`). A research topic made of several helper notes gets a hub of the same name in that folder: a `> [!summary] Bottom line` callout, a which-note-to-read table, an at-a-glance options table, next steps labelled as Hermes' suggestions, and its own small citation ledger (`grounded-citations`, Delegated Research step 5). Each detail note carries `Related: [[<Topic>]] (hub) · …` under its summary |

Every Tasks query in the team folder starts with `path includes <team folder>`. Standup notes live outside it (`Standup/`), so they never double-count board cards; the older `path does not include Standups` lines are harmless leftovers. Render-checked: the board in Kanban view, 10 dashboard queries, the standup, parts and Home queries, with no errors. Layout moves are best done the way `SKILL.md` rule 7 describes (links first, then move), because a plain move of a linked note stops on Obsidian's Update links dialog.

## Card format

`- [ ] what to do #owner/name #topic 📅 YYYY-MM-DD ⏫`

- Use Tasks emoji dates, not Kanban `@{date}`, so cards also show in Tasks queries, Calendar and Day Planner.
- `#owner/team` marks group decisions; `#owner/hermes` marks drafting and research. Owners Hermes picked are labelled as suggestions until a standup confirms them.
- Priority: 🔺 urgent, ⏫ important, otherwise none.

| New card | Lane |
| --- | --- |
| needs a group decision, or has no owner (`#owner/team`) | Bring to standup |
| due within 7 days | This week |
| someone has started it | In progress |
| blocked on someone outside the team | Waiting on others |
| anything else | To do |

## Done dates (code: Kanban 2.0.51, Tasks 8.6.0)

- Checking a card on the board, or dragging it into or out of `**Complete**`, makes Kanban call `app.plugins.plugins["obsidian-tasks-plugin"].apiV1.executeToggleTaskDoneCommand`. Tasks then adds or removes `✅ YYYY-MM-DD`. A phone does this only if Tasks is enabled there.
- Hermes checks cards by editing text, which bypasses that. Change `- [ ]` to `- [x]` **and** append ` ✅ YYYY-MM-DD`, or the card never shows in `done after` queries.
- `done after D` excludes D itself. Standups use the previous standup's date written out, because relative dates shift each time an old note is opened.
- A card someone dragged into Done on a device without Tasks keeps `- [ ]`, so every Tasks query (Home's My tasks, the dashboard) still lists it as open. When you review a person's list, look under `**Complete**` for unticked cards and tick them (`- [x]`, plus the ✅ date when you know it).

## Hermes' standup loop

1. Before the meeting: build the agenda from the Bring to standup and Waiting on others lanes, then `create` the dated note in plain text shaped like the template, never with `<% %>`: fill in `date`, `previous` (the newest earlier note in the folder) and the `done on or after` date yourself. Templater leaves a note created with content alone. If the note already exists (a partner made it from the template), read it with its version, insert the agenda at its anchor, and `write --if-match`.
2. After the meeting: read the note and turn each new action item into a card (lane table above; no owner → `#owner/team`), skipping any already on the board. Record decisions in the project's `docs/DECISIONS.md` (roles, not names), and check off the agenda cards that were decided, with the ✅ date.
3. Between meetings: a finding that belongs to an existing agenda item goes under it as an indented sub-bullet (`   - Hermes: …`, indented to the item's text: 3 spaces under `N. `, 4 under `NN. `); a new topic becomes the next number. When a Hermes card's work is done, tick it in place with the ✅ date. When the work is an artifact another person's card needs (a letter, an email, talking points), append its link to that card's text, keeping the owner tag and date, rather than adding a second card.

## Editing the board safely

- Start from a fresh `$OBS read` every time, never from an earlier copy: an old copy silently undoes moves made since, such as a partner dragging cards on a phone.
- Insert a card after the lane's last card, **including its indented lines**. In an empty lane, insert directly after the `## Lane` line; in Done, after `**Complete**`. Each anchor must match exactly once, and the `%% kanban:settings` block stays last.
- Write with `write --if-match V`. Exit 3: re-read and redo once. A second exit 3 means someone is moving cards: stop and say so. Afterwards, re-read and confirm your cards and theirs are both there.
- A whole-note write has no `--once`, so check the card text is not already on the board before inserting.
- Several inserts in one note (board or standup): one fresh read with its version, apply the inserts bottom-up so earlier anchors keep their positions, one `write --if-match`, then re-read and check that each inserted line appears exactly once.

## Publishing research notes from helpers

Helpers are briefed from `templates/research-child-brief.md` in `grounded-citations`. They write their drafts to `$TMPDIR/team-staging/<topic>/<Note title>.md`, never into the vault. Hermes publishes a draft only after these checks:

1. Read each draft whole. Re-fetch its 2–3 load-bearing sources and print the passages. Check any identification the draft rests on (a product model, a form revision) against the original evidence. Check the card and standup lines you write for the script the same way, before it runs (`grounded-citations`, Delegated Research step 3).
2. Scan for identifiers:
   - names: a regex built from the git-ignored roster, plus any businesses the team must not name;
   - ID numbers: strip the URLs first (`re.sub(r"https?://\S+", " ", text)`), because digits inside URLs set the number regex off. Public document numbers in the prose (a GAO report such as GAO-26-107225) trip it too: pass a narrow `allow=re.compile(r"GAO-\d{2}-\d{6}")` to `create` or `scan`, never a bare digit pattern;
   - local paths: rewrite `file:///…` sources first (vault notes → `[[Note]]`, repo files → `docs/…`). Readers on other devices can't open them, and `vault_edits.scan` refuses them;
   - private persons in source URLs: court-case and social-post URLs can carry names the roster regex doesn't know. Drop such a source when another cited source carries the claim; if it is the only source, ask the operator.
3. Under the summary callout, add `> [!success] Spot-checked by Hermes (YYYY-MM-DD)`. List what was re-verified and what stays `[TODO: not yet verified]`. `vault_edits.spot_check(text, date, body)` inserts it.
4. Publish with one idempotent script kept next to the drafts (`apply_<topic>.py`), built on `scripts/vault_edits.py`. It:
   - runs `create` for each note; exit 3 means the note exists: skip it if identical, otherwise stop and report;
   - skips any note `active` reports, and the reply says which edit was skipped;
   - links the new notes from their topic hub, their board card and Home's status callout (its link lines keep growing as other lanes append, so add with `append_to_line('> **Drafts ready for the team:**', ' · [[Note|label]]')`, never by matching the line's last item as you once saw it); adds any new deadline to Home's Key dates; and fixes any Home date that a new rule makes impossible;
   - adds `Hermes:` sub-bullets under the matching standup items (the multi-insert rule in Editing the board safely);
   - reads back every write and reruns the scans on what landed.
5. Then the repo: TODO and CHRONOLOGY lines (roles, not names), the name scan on the diff, commit, checkpoint. Strip URLs and Hermes resume ids (`local-<hex>`) from the diff before the ID regex: their digit runs look like account numbers.

## Privacy

Repo docs use roles; first names stay in the vault and in a git-ignored roster. Templater `<% %>` goes only in the Templates folder. Who receives the vault through Sync decides what may go in it, so ask before assuming the partners have it. Eligibility facts about individual partners (age, residency, income, tax status) stay out of shared notes: write the test the program sets and ask each person to check it privately.

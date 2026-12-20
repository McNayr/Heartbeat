---
name: vault-brain
description: "Use when a lane needs recall or operator asks. Vault first."
version: 1.1.0
author: Hermes Agent
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [heartbeat, obsidian, recall, search, smart-connections, tasknotes, daily-notes, operator, memory]
    related_skills: [heartbeat, obsidian-control, obsidian-operator-qa]
---

# Vault Brain

The operator's Obsidian vault Vault (`~/Projects/Vault`) holds every Heartbeat project's docs (a two-way sync with the repos), his own notes, TaskNotes tasks and daily notes. Its Smart Connections plugin keeps embeddings of all of it. Heartbeat's `scripts/vault_brain.py` makes that a lane's memory and its channel to the operator. It is stdlib only and works with Obsidian open or closed. Full guide: Heartbeat `integrations/obsidian/BRAIN.md`. Handling the Obsidian app itself (open or closed, settings, restarts, what may be edited): Heartbeat `integrations/obsidian/RUNBOOK.md`.

## When to Use

- Before researching, debugging or deciding anything another project may already have met: recall first.
- Something only the operator can do (a click in an app, a sudo step) or decide (a choice, an approval).
- Resuming a lane: what did he answer or finish since the last session?
- Closing a lane session: one line in today's daily note.
- Not for changing project docs. Those are the repo files (`~/Projects/<name>/...`); the sync carries edits to the vault within about 20 s.

## Commands

Run from the Heartbeat repo: `cd "$HEARTBEAT_HOME"`. A global `--json`, placed before the command, gives machine output.

| Need | Command |
| --- | --- |
| What the projects know about X | `python3 scripts/vault_brain.py search 'words a doc would use' --related 5` |
| One project only | `... search 'sleep wake' --project SRV07` |
| Docs or sections close in meaning to a doc | `... related ~/Projects/SRV07/docs/POWER_IDLE.md --blocks` |
| Leave the operator a task (an action only he can do) | `... task-add 'Title' --context operator --project SRV07 --lane srv07 --body-file F --if-absent` |
| Ask him a decision or question (his Home, his phone) | `... ask 'Question?' --option 'A' --option 'B' --suggest '1: why' --until 'what waits' --project SRV07 --lane srv07` |
| What he answered | `... questions --lane srv07` (answered first), then read the note |
| After recording his answer | `... question-close id:<id> --note 'what you did with it'` |
| Put a question-set note on his Home | `... question-set 'vault:Hermes/Questions/<Topic>/<NN note>.md' --project P --lane L` |
| What he finished | `... tasks --lane srv07 --status all` |
| Close a task you verified | `... task-set id:<id> --status done` |
| Note on a task what you checked | `... task-note id:<id> 'what you checked'` |
| Log the session | `... log 'one line' --lane srv07` |
| What works right now | `... status` |
| Preview without writing | `task-add ... --dry-run`, `log ... --dry-run` |

Exit codes: 0 ok, 1 error, 2 usage, 3 the task exists or the note changed during the edit.

## Recall

1. Run `search` with the words a doc would contain (symptoms, component names, error text). It takes about 2 s and ranks sections across 1,000+ notes. It prints `path:line › heading` and a snippet, with repo paths for project docs.
2. Read the top hits before using them: a current doc (CURRENT_STATE, the latest SESSION_SAVE, TODO) outranks an old snapshot. Hits marked `(old copy or template)` come from `backups/`, `archive/` or `templates/` folders and already count half.
3. Run `related <best doc> --blocks` for sections in other projects that are close in meaning (Smart Connections vectors). `(changed since embedding)` means the vector predates the latest edit. A new note has no vector until Obsidian runs, so `related` refuses it.
4. Cite what you used by repo path in your docs and chat.

Do not hand-build a search pipeline (BM25, synonym lists, vector fusion). An agent without this tool spent 11 minutes and 18 calls on what `search --related` does in one call.

## Operator questions

A decision, a choice or a fact only he knows is a question on his vault Home, not a task and not a chat-only ask. He set this up to answer from his phone or laptop (2026-12-10).

```bash
python3 scripts/vault_brain.py ask 'Remove the stale walker-restart pacman hook?' \
  --context 'What it is, what Hermes found, what each option costs.' \
  --option 'Remove it (one password prompt)' --option 'Keep it' \
  --suggest '1: nothing uses Walker any more.' --until 'each update prints one harmless error.' \
  --project SRV07 --lane srv07 [--priority high] [--due YYYY-MM-DD]
```

- One note per decision in `Hermes/Questions/`; the title is the question without its `?` (`--title` to shorten). It prints the `id`: record it in the lane's TODO or checkpoint `blockers`.
- Context, options, suggestion: what he needs to answer from a phone without opening anything else. No secrets, IDs or account numbers: the vault syncs to his phone.
- `--priority high` only when work waits on it: Home lists it first with ‼. `--due` only for a real deadline.
- He types an option's number or his own words in the `answer` property. Home moves it to **Answered** by itself.
- On lane resume, and before asking anything: `questions --lane <lane>`. Read each answer whole in the note; record it in the lane's docs; then `question-close id:<id> --note 'what you did'` (status resolved, a dated `> Hermes` line he sees). An unclear answer gets a follow-up question, never a guess. Never edit his answer.
- A question settled elsewhere (he answered in chat or `clarify`, or a later decision made it moot): record his answer and its time in the lane's docs, then `question-close id:<id> --note '<his answer, when, what was done>'`, so Home stops asking it.
- Three or more related questions, or long answers: a topic folder of set notes in the `obsidian-operator-qa` shape, then `question-set <note> --project P --lane L` on each so Home lists them. `questions` counts their `**Answer:**` slots.
- Then one pointer line in chat. `clarify` only for a pick that blocks the turn while he is at the laptop.

## Operator tasks

One TaskNotes task per action only he can do (a click in an app, a password, an approval). Write the body to a scratch file first: `~/.hermes/cache/scratch/ask.md`.

```bash
python3 scripts/vault_brain.py task-add 'Restart Obsidian once to load the daily note settings' \
  --context operator --project SRV07 --lane srv07 --priority normal --due 2026-12-10 \
  --body-file ~/.hermes/cache/scratch/ask.md --if-absent
```

- Title: the action, imperative, under 80 characters. It becomes the file name, so he sees it as written.
- `--context operator` is what Home's **Waiting on you** and his TaskNotes views filter on. Another context name hides the task from his queue.
- `--project <slug>` links the Heartbeat project brief. `--lane <lane>` lets the next session find the task, and its `id` (printed) survives renames.
- Record the printed `id` where the next session looks: the lane's TODO line for the item and the hermes-bag checkpoint (`blockers`). If the lane's `TODO.md` already has a checkbox for the item, add the task's title and id to that line instead of a second checkbox (his Open TODOs view would show both), and tick it once Hermes has verified the task.
- Body: what to do (exact menu path or command), why, and what Hermes checks afterwards. A decision is a question instead (`ask`, above).
- `--due` only for a real deadline. `--priority high` only when work is blocked on it.
- Also mention the ask once in chat; the task is the durable copy.
- Checking back: `tasks --lane <lane> --status all`. `done` means he says he did it: verify what you can (the API answers, the package is gone) before building on it.
- When a later change makes an open task's steps wrong (the service was rebuilt, an account renamed), put the new steps on it in the same turn: `task-note id:<id> '<new steps>'`. He works from the task on his phone, and stale steps send him into a failing sign-in or command.
- Close a task only after you verified the result yourself: `task-note id:<id> 'what you checked'` (a dated `> Hermes` line he sees in the task), then `task-set id:<id> --status done`, and say so in the lane docs.

## Daily log

`log 'what this session did, one line' --lane <lane>` at closeout, next to the hermes-bag checkpoint. It appends `- <lane> (HH:MM): text` under `# Hermes log` in `Daily/YYYY-MM-DD.md`, creating the note from `Templates/Daily note.md` when missing. With the REST API serving, it reads the note through the obsidian-control helper and writes it back only if the version is unchanged, rereading when he typed meanwhile, so it cannot overwrite his edits; `--no-api` forces a guarded file write. `task-set` and `task-note` work the same way. The same line twice is logged once. Keep times out of the start of the line: Day Planner would read them as time blocks.

## Vault map

| Path | Holds | Hermes may write |
| --- | --- | --- |
| `Projects/<name>/` | synced project docs | no: edit the repo file |
| `Home.md` | dashboard (Homepage plugin), core Bases `list` views so it works on his phone: Questions for you, Answered, Closed lately, Tasks for you, briefs, recent changes, daily notes | version-checked, obsidian-control rules; render-check at phone size first |
| `Hermes/Questions/` | one note per question (`ask`), or topic folders of question sets | `ask`, `question-set`, `question-close`; never his answers |
| `Hermes/` | other vault-only Hermes notes: `Operator queue.base`, `Open TODOs.md`, diagrams, decks | yes |
| `TaskNotes/Tasks/` | one note per task | `task-add`, `task-set` |
| `Daily/` | daily notes (`# Day planner`, `# Notes`, `# Hermes log`) | `log` only |
| `Templates/`, `_mdbase/`, `TaskNotes/Views/`, `.smart-env/`, `.obsidian/` | templates, TaskNotes schema and views, embeddings, settings | no (settings: obsidian-control pitfalls) |

Other file types (Kanban board, Canvas, Excalidraw, Advanced Slides deck, Bases view, Dataview or Tasks query) go under `Hermes/<topic>/`, in the formats listed by `skill_view(name='obsidian-control', file_path='references/plugin-formats.md')`. If they belong to a project, put them in its repo docs instead, where the sync carries them.

## Red flags

| Thought | Do instead |
| --- | --- |
| "Turn on Omnisearch's HTTP server for search" | `search`. Omnisearch's server answers any web page (`Access-Control-Allow-Origin: *`, no auth): any site in his browser could read the vault |
| "Enable the TaskNotes API or MCP" | files are enough; it needs a token and a registry port if ever needed |
| "Add a `- [ ]` to the project TODO for him" | `task-add --context operator`: his queue and phone show TaskNotes tasks |
| "Ask the decision in chat; he is right here" | `ask`, then a pointer in chat: he wants every decision on his Home, phone or laptop; chat answers get lost |
| "A decision as a task with an `**Answer:**` line" | `ask`: Home lists questions apart from tasks and tracks answered ones |
| "Dataview or a table view on Home" | core Bases `list` views: the phone may lack community plugins, and phone tables hide columns |
| "Context `his-call` / `me` reads better" | `operator`, the context the queue filters on |
| "Write today's note at the vault root" or a different heading | `log`: `Daily/`, `# Hermes log` |
| "Create a note in `Projects/<name>/` for him" | `Hermes/`; anything in `Projects/` lands in the repo within 20 s |
| "Query Dataview over the REST API" | REST 5.6.0 has no DQL endpoint: `search`, `tasks`, or a query block in a note |
| "Launch Obsidian so vectors refresh" | ask him; launching opens a window on his screen |
| "Ask him to check a reading Hermes can take itself (journal, `nvidia-smi`, a package version)" | take it yourself next session; ask only for what he alone can do (sleep the laptop once, click a setting, approve) |

## Verification

- `python3 scripts/vault_brain_test.py` runs 54 tests on temporary vaults (fake Smart Connections index, TaskNotes settings, daily-note template, fake REST helper, questions).
- `status` reports since when his Obsidian runs (a headless render copy does not count), the settings files written since that start (not loaded yet unless marked `(reloads itself)`; empty after a restart), the REST port, embedded notes and sections, open operator tasks, today's daily note, and whether `Home.md` exists.

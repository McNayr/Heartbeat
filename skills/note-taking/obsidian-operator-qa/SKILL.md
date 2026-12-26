---
name: obsidian-operator-qa
description: "Use when asking or updating operator Qs. Obsidian notes."
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [obsidian, operator, questions, answers, decisions, handoff]
    related_skills: [obsidian-control, obsidian, heartbeat]
---

# Operator Q&A in Obsidian

Questions asked in chat get lost: long answers vanish with a cleared terminal, a context compaction or scrollback. When the operator keeps an Obsidian sessions folder, questions live there as notes and the operator types answers under them.

## When to Use

- Three or more questions for the operator, or any answer that may run long (facts, decisions, call logs).
- The operator is away or on the phone, or says answers got lost or the questions are hard to find.
- He sets a run loose and asks for questions in Obsidian: every question goes to a note, even a single one, the work goes on with Hermes' pick in force, and each status only points at the folder. Alert him in the status, in one line, only for a critical question: one that blocks every path forward, or an irreversible, money or account step.
- Not for a single yes/no: ask in chat or with `clarify`.

Write and edit through `obsidian-control` (`OBS="python $HOME/.hermes/skills/note-taking/obsidian-control/scripts/obsidian_api.py"`), following its co-editing rules.

## Where

- Heartbeat lanes, vault Vault: `Hermes/Questions/`, listed on his `Home.md` under **Questions for you** (core Bases, works on his phone). One decision: `python3 scripts/vault_brain.py ask ...` from the Heartbeat root (skill `vault-brain`) writes a single-question note he answers in its `answer` property. Three or more related questions: a topic folder in the shape below; then, for each `NN` note, `vault_brain.py question-set 'vault:Hermes/Questions/<Topic YYYY-MM>/<NN note>.md' --project <slug> --lane <lane>` (`--priority high --due D` for a deadline) so Home lists it and links the project. `00 Start here` stays off the list. `vault_brain.py questions --lane <lane>` counts the answered slots; `question-close <note> --note '...'` after recording. It sets `status: resolved` and `resolved:`, and appends the `--note` text as a dated `> Hermes` remark at the note's end, so run it after your own edits of that note and ledger the mtime it leaves.
- Other vaults: the vault and folder the operator named, recorded in the project's README/DECISIONS. Example: a project can keep its questions in its own vault and folder, with `Home.md` (the Homepage plugin's default) as the index.
- A project workbook vault (the whole vault is one project): the project repo stays the source of truth. Put read-only copies of its docs in `Reference/`, written by a mirror script that skips edited copies (Hybrid E Bike's `scripts/vault_mirror.py` is the reference). Harvest answers into the repo.
- One subfolder per topic or session: `<Topic> YYYY-MM/`.

## Shape

1. `00 Start here.md`: frontmatter `status`, `created`, `topic`; a table (number, note link, what it decides, status); "Where we are" in 5 to 8 bullets; known deadlines; what Hermes does once answers arrive.
2. One note per topic, `NN <Topic>.md`:

```markdown
---
status: open
created: 2026-11-07
topic: <one line>
---

# NN - <Topic>

<one to three lines: why it matters, file:/// links to sources (spaces as %20)>

## Q1. <question>?

<context needed to answer: what Hermes found, options (a)/(b)/(c), consequences. In a running build, mark the option being built until he answers, or the default a deadline takes, so no question holds the work>

**Answer:**



## Q2. DECISION - <question>?

...

## Resolved

(Hermes moves answered items here.)
```

   A list of Hermes' own calls for his veto, once it outgrows a phone screen (`subagent-driven-development`, Status replies), gets a note of its own, `NN <Topic> - my calls, veto any`: one numbered list, then `## Your changes` with one **Answer:** slot, then `## Resolved`. Keep the numbers stable: a settled call keeps its number with a one-line pointer to what settled it, and a later call is appended with its date. Statuses then point to the note instead of copying the list, and the ledger stays the list's source. Appending a call also bumps the index row's count (`(N so far)`) and adds a dated update bullet to `00 Start here.md`. When the new call changes a figure an earlier call still states, it also ends that earlier call with a one-line pointer (`Call N lowers that figure to Y.`): he may answer the earlier call on its own, and would then rule on a figure no longer built. Make these edits in one script that checks every file's mtime against its ledgered write, and every anchor (exactly once), before it swaps any file, so a refusal leaves no file half-updated. Then ledger each new mtime.

3. Derived artifacts the operator must look at (sketch, chart) go in `<topic folder>/attachments/`, embedded with `![[file.png]]`.
4. Create every file with `$OBS create` (it refuses to overwrite). When the REST API does not answer (Obsidian closed, or its Local REST API plugin turned off while Obsidian runs; turning it back on is his step, so say once that it is off), follow `obsidian-control`'s co-editing rule 1:
   - create a new note with `write_file` after checking the path is free;
   - edit only Hermes-made notes (the index, the Hermes text of a question note), and only after confirming the file's mtime still equals your own last write. `vault_brain.py question-set` rewrites the note it lists, so its run counts as that write. A newer mtime means he, or his phone through Sync, wrote it: stop and read it. Print the mtime to the nanosecond after each write (`stat -c %y`, or `st_mtime_ns` in the write script) and ledger it beside the question. The next edit compares against that line and refuses on any difference: from memory, a sync that landed seconds after your write looks like your own;
   - swap the edited text in with a temp file and `os.replace` in the same folder. A new `## Qn` goes just above `## Resolved`, and an update remark right under its `## Qn` heading line, never around his Answer slots. Do the check, the anchor match (exactly once) and the swap in one small script, so nothing can write between them.
   - When a later ruling changes the option an open question marks as built, or a figure its context quotes, put an update remark under that question's heading. Do it in the same script that adds the ruling's own new question: `> Hermes (update, <date time>): ...`, naming the option now being built. Run that script before any doc, ledger line or status says the note holds the change. A note edit left for a later turn is a pending step: name it in the checkpoint's next step until it runs. Why: a compaction drops a drafted, unrun script, while the docs already send him to a note that still shows the old figure. When an option's own text quotes the old figures ("(a) These prices"), say what answering it now means. Otherwise his answer chooses between options whose "as built" no longer describes the build. Anchor the remark on the `## Qn` heading line itself, never on the last option line, and never after earlier remarks that already sit there: follow this rule, not the note's local habit. Why: anchored there, the remark sits against his Answer slot and he reads it only after the options it changes. A script reused from an earlier remark keeps that remark's anchor, so check the anchor before the run. Stamp the remark's time inside the script and print it, so the ledger copies a visible time. Name what moved a figure by the measured change behind it (the task, or the question whose ruling moved it), never by a mechanism you inferred: he decides from the remark, and an unprobed cause reads to him as a finding.
5. The chat reply is a pointer: folder path, the note list with one line each, how to answer (type under **Answer:**, then flip `status` to `answered` or say "read my answers"). The questions themselves stay out of chat.

Content rules: the vault syncs (at least to the operator's phone), and folders shared through a Relay plugin reach the partners in real time. Write a question about the operator's personal situation only into a folder that is not shared. If an existing answer in a shared folder mentions a partner unfavourably or reveals something personal, tell the operator; never edit it yourself. No secrets of any kind: passwords, API keys or tokens, EIN/SSN or other ID numbers, bank or account numbers, a private person's home address. No source documents either. If an answer contains a secret, tell the operator so they can remove it; never edit it out yourself. `DECISION` marks legal, money or ownership choices Hermes never makes; no `- [ ]` checkboxes for questions (they flood Tasks and Checklist views); real deadlines go in a separate Tasks-format note. Put a literal `<placeholder>` in backticks: Obsidian reads a bare `<word>` as an HTML tag and hides it, so the reading view drops the very text the question is about.

## Harvest

When the operator says "read my answers", notes flip to `answered`, or `vault_brain.py questions --lane <lane>` (Vault) lists answered ones:

1. Candidates: `$OBS where status answered --glob '<folder>/*'`, minus notes that already have a `harvested:` date, plus any note the operator names. When the operator says they answered, also scan every note for open `## Qn` sections (above `## Resolved`) with text after `**Answer:**`: answers often land without a status flip. A note never harvested (no `harvested:` date, its answered sections never moved) can hold answers of any age, and he may call them "the most recent" while they sit in an older note: grep the project's decisions log for a distinctive phrase of each answer, and harvest every one with no hit. Vault files modified after Hermes' last write show what changed since the last harvest: `find '<vault>' -newer <reference file> -type f -not -path '*/.obsidian/*' -not -path '*/.trash/*'`, with the lane checkpoint (`hermes-bag/checkpoints/<lane>.md`) as the reference file when resuming a lane. A newer mtime shows a write, not necessarily an answer: read or grep those notes (Replies sections, ticked cards, dated lines) before asking the operator again. If nothing new turns up, say which notes were already harvested and which Answer slots are still empty.
2. `$OBS active`: an open candidate is harvested only when the operator asked in this conversation ("read my answers" counts); otherwise skip it this round.
3. `$OBS read NOTE --format json` for the content and `version`; `$OBS read NOTE --format map` for exact heading texts. Read every answer whole: a truncated display (a character cut or a line limit) drops facts silently, and anything drafted from them comes out wrong.
4. Record each answer as a fact or decision in the project's source-of-truth docs, citing note and question number. An unclear answer becomes a follow-up question, never a guess. Two channels can answer the same question: the note, and chat or `clarify`.
   - Order the answers by time: the note's file mtime against the chat turn.
   - Follow the later one, and record both with their times.
   - Put a `> Hermes:` remark under the overridden answer. The operator's text stays byte-identical.
   - Ask for a one-line confirmation in the reply. An answer that hands the choice back ("not sure, what's best?") is not unclear: reply under it with Hermes' pick in a `> Hermes:` remark, mark the pick as waiting for the operator's OK in the docs, and gather such picks into one closing approval question (`## Qn. DECISION - Your OK on ...?`, a short summary of what they approve) instead of a new round of questions.
   - Word a pick that touches tuned numbers as its direction, with the figures left to the measuring tool, unless a probe has measured them: a figure he approves unmeasured has to come back for approval when the measurement moves it.
   - When a pick changes before his OK, `$OBS prepend NOTE --heading '<H1>::<that Qn heading>' --text '> Hermes (update, <date>): ...' --once --if-match V`. The update then sits above the picks and the Answer slot, so he reads it before he answers. Keep the original pick text, and record the change in the decisions doc.
   - A not-yet answer ("I'll test it when I'm back") is an answer too. Put a `> Hermes:` remark under it saying it was seen, with whatever he needs to do it (the steps, and what a fresh state hides). Keep the question open and log it: an unacknowledged answer looks unread, and he will ask whether you saw it.
5. Move each answered `## Qn` section under `## Resolved`: `$OBS move-heading NOTE --heading '<H1>::<Qn heading>' --to '<H1>::Resolved' --if-match <version>`, using the version printed by the previous command. The operator's words stay byte-identical.
   With the REST API down, make the moves, the remarks, the frontmatter and the index row in one script under Shape step 4's rules. Check each file's mtime against the reading you harvested from, split the note at its `## ` lines, move each answered section whole, and assert that each original section, with only its trailing newlines stripped, occurs exactly once in the new text. Run it dry to scratch first and read the result. Strip newlines only (`rstrip("\n")`): a bare `rstrip()` also eats a trailing space of his answer. `tempfile.mkstemp` creates mode 0600, so copy the note's mode onto the temp file before `os.replace`, or the swap changes the note's permissions.
6. Follow-ups:
   - A new `## Qn` goes just above `## Resolved`. Append it to the end of the last open question's section (`$OBS append NOTE --heading '<H1>::<last open Qn>' --text '...' --if-match V`). When no question is left open: read, insert before the `## Resolved` line, and `write --if-match`.
   - A remark on an existing question: `$OBS append NOTE --heading '<H1>::<Qn heading>' --text '> Hermes: ...\n' --once --if-match V`.
   - Then `$OBS set NOTE harvested YYYY-MM-DD --if-match V`, plus `set NOTE status open --if-match V` when anything remains, or `status resolved` when nothing does.
   - Index row: read `00 Start here.md`, replace that row's status cell (anchor: the row's `[[NN ...]]` link, which must match once), and `write --if-match`.
7. Workbook vaults (Home, TaskNotes, Daily Reports): the same pass also does these:
   - closes the question's task note: `status: done`, `completedDate:` after `tags`, and a fresh `dateModified:`;
   - replaces Home's "Your turn" line for it;
   - logs the answers in the day's report.

   Make these edits in one script that imports obsidian-control's `scripts/vault_edits.py` (`edit` with `replace_once`). Take every anchor from a read made in this pass, never from memory of an earlier session: the operator may have typed into the very lines you mean to replace.
8. Chat: what was recorded where and what is still open, as pointers. When he asks whether you saw his answers, check before you answer (files newer than your last write, and every open Answer slot). Lead with yes or no and when you read them, give one line per note of what you took so he can catch a misread, name any answer you had not acknowledged and what you did about it, and end with the open items as a pointer to the folder.

## Pitfalls

| Symptom | Fix |
| --- | --- |
| "I can't find the questions" | the list is in chat: move it to notes and reply with the pointer |
| About to ask in chat or `clarify` what an open note already asks | read the note first: answers land there unannounced, with no status flip and no message. Harvest them and ask only what is still empty |
| A `clarify` or chat answer arrives | record it in the decisions doc in the very next call, in the option's own words: context compression can elide the chat copy |
| Exit 3 during harvest | re-read the version; a second exit 3 means someone is editing (the operator, or a phone edit syncing in): stop and say so |
| Urge to tidy an answer's grammar or format | never on your own initiative: move sections, quote if needed |
| The operator asks you to fix their own answer (spelling, capitals) | record the facts from the original first; then make exactly the requested edit with meaning unchanged, version-checked; a word you would have to guess at becomes a question instead; mention that File recovery keeps the original |
| `create` refuses a name | an operator note already has it: pick another name |
| Questions without context | each question carries what Hermes found and the options |

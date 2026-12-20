# Project Lifecycle

Last updated: 2026-11-01

Create, adopt, pause, and retire projects so every one can be resumed cleanly
from any runtime.

## Handoff Pack (Every Active Project)

| File | Owns |
| --- | --- |
| `README.md` | what it is, why it exists, how to enter or run it |
| `CURRENT_STATE.md` | verified present-tense status |
| `SESSION_SAVE.md` (or `RESUME.md`) | exact restart point and next action |
| `TODO.md` | prioritized next actions |
| `CHRONOLOGY.md` | append-only history |
| `RUNBOOKS/` | repeatable procedures (when they exist) |
| `DECISIONS.md`, `LESSONS_LEARNED.md`, `RECURRING_PROBLEMS.md` | reusable project intelligence (when it accrues) |
| `docs/adr/`, `CHANGELOG.md` | major decisions / user-visible releases (when relevant) |

Recommended layout:

```text
project/
  README.md
  docs/
    CURRENT_STATE.md
    SESSION_SAVE.md
    TODO.md
    CHRONOLOGY.md
    DECISIONS.md          # when needed
    LESSONS_LEARNED.md    # when needed
    RECURRING_PROBLEMS.md # when needed
    RUNBOOKS/
```

Root-level placement of the state files is fine for existing projects; the
self-test accepts root, `docs/`, `todo/`, or `chronology/`.

Game-style names are fine if helpful (campaign = project, save file =
`SESSION_SAVE`, quest log = `TODO`, timeline = `CHRONOLOGY`), as long as each
file's purpose stays strict.

## Create A New Project

1. Pick a directory name that will still make sense in six months, under
   `~/Projects/`.
2. Create the handoff pack from [`templates/`](./templates/)
   (`README_TEMPLATE.md`, `CURRENT_STATE_TEMPLATE.md`,
   `SESSION_SAVE_TEMPLATE.md`, `TODO_TEMPLATE.md`, `CHRONOLOGY_TEMPLATE.md`).
3. Add a brief at `projects/<name>.md` from
   `templates/PROJECT_BRIEF_TEMPLATE.md`. Use these headings so the Hermes
   packet can parse it: `## Mission`, `## Current Summary` (or
   `## Current State`), `## Resume From`, `## Next Moves`.
4. Register it in [PROJECTS.md](./PROJECTS.md) (registry entry + priority slot)
   and [MISSION_BOARD.md](./MISSION_BOARD.md).
5. Run `scripts/self_test.sh` — it fails if the brief is unregistered or the
   project home lacks the pack.

Create state and save files on day one; retrofitting is more expensive.

## Adopt An Existing Project

Use when a project predates Heartbeat or has heavy history but scattered
lessons.

1. Read `CURRENT_STATE.md`, `SESSION_SAVE.md`, and the latest chronology window.
2. Identify durable decisions, reusable lessons, repeated failure modes,
   workflow improvements, and missing runbooks.
3. Write them into `DECISIONS.md`, `LESSONS_LEARNED.md`,
   `RECURRING_PROBLEMS.md`, `IMPROVEMENTS.md`, and runbooks.
4. Create the brief and registry entries as for a new project.
5. Record the extraction in `SESSION_LEARNINGS.md` if Heartbeat got smarter.

Done when a fresh session can resume without reconstructing a long chronology.
Having `CURRENT_STATE.md` and `SESSION_SAVE.md` alone does not make a project
aligned if the important lessons still live only in history.

Directories that look project-like but have no brief yet are tracked in
`projects/_backlog.md`.

## Pause A Project Or Workstream

When the user says to scratch, pause, or set aside work, do not delete history:

1. remove it from the active priority order and next-action lists
2. note in the project's `CURRENT_STATE.md` / `SESSION_SAVE.md` that it is
   paused until explicitly reopened, and why
3. move its [MISSION_BOARD.md](./MISSION_BOARD.md) entry under `## Paused`, and
   mark `Status: paused` in its [PROJECTS.md](./PROJECTS.md) entry
4. append the decision to chronology

## Retire A Project

Move its brief to `archive/legacy-briefs/`, remove its registry and mission
board entries, add a final chronology entry in the project, and run the
self-test.

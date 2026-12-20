# Home

## Questions for you

> [!tip]- How to answer
> Tap a question. A short one has an **answer** box at the top: type an option's number, or your own words. A longer note has an **Answer:** line under each question: type below it. Short ones move to *Answered* by themselves; longer notes stay listed until Hermes collects your answers. ‼ marks a pressing one.

```base
filters:
  and:
    - file.inFolder("Hermes/Questions")
    - file.ext == "md"
    - status == "open"
    - answer.isEmpty()
    - not:
        - file.name.startsWith("00 ")
formulas:
  rank: if(priority == "high", 1, if(priority == "low", 3, 2))
  question: if(priority == "high", file.asLink("‼ " + file.basename), file.asLink(file.basename))
views:
  - type: list
    name: Questions for you
    order:
      - formula.question
      - project
      - due
    sort:
      - property: formula.rank
        direction: ASC
      - property: due
        direction: ASC
      - property: file.name
        direction: ASC
```

### Answered: Hermes picks these up next

```base
filters:
  and:
    - file.inFolder("Hermes/Questions")
    - file.ext == "md"
    - or:
        - status == "answered"
        - and:
            - status == "open"
            - "!answer.isEmpty()"
views:
  - type: list
    name: Answered
    order:
      - file.name
      - project
      - answer
```

### Closed lately

```base
filters:
  and:
    - file.inFolder("Hermes/Questions")
    - file.ext == "md"
    - status == "resolved"
views:
  - type: list
    name: Closed lately
    order:
      - file.name
      - project
      - resolved
    sort:
      - property: resolved
        direction: DESC
    limit: 5
```

## Tasks for you

```base
filters:
  and:
    - file.hasTag("task")
    - contexts.contains("operator")
    - status != "done"
formulas:
  rank: if(priority == "high", 1, if(priority == "low", 3, 2))
views:
  - type: list
    name: Tasks for you
    order:
      - file.name
      - projects
      - due
    sort:
      - property: due
        direction: ASC
      - property: formula.rank
        direction: ASC
```

On the laptop: [[Hermes/Operator queue.base|Operator queue]] (with TaskNotes' checkboxes).

## Projects

[[Projects/Heartbeat/MISSION_BOARD|Mission Board]] · [[Projects/Heartbeat/PROJECTS|Project registry]] · [[Hermes/Open TODOs|Open TODOs]]

```base
filters:
  and:
    - file.inFolder("Projects/Heartbeat/projects")
    - file.ext == "md"
views:
  - type: list
    name: Briefs, latest first
    order:
      - file.name
      - file.mtime
    sort:
      - property: file.mtime
        direction: DESC
    limit: 8
```

### Changed in the last two days

```base
filters:
  and:
    - file.inFolder("Projects")
    - file.ext == "md"
    - file.mtime > now() - "2 days"
formulas:
  project: file.folder.split("/")[1]
views:
  - type: list
    name: Changed lately
    order:
      - file.name
      - formula.project
      - file.mtime
    sort:
      - property: file.mtime
        direction: DESC
    limit: 15
```

### Recent daily notes

```base
filters:
  and:
    - file.inFolder("Daily")
    - file.ext == "md"
views:
  - type: list
    name: Daily notes
    order:
      - file.name
    sort:
      - property: file.name
        direction: DESC
    limit: 7
```

> [!todo]- Open TODO items (needs Dataview)
> ```dataview
> TABLE WITHOUT ID link(file.path, regexreplace(file.folder, "^Projects/([^/]+).*$", "$1")) AS "Project", length(filter(file.tasks, (t) => !t.completed)) AS "Open", dateformat(file.mtime, "yyyy-MM-dd") AS "Updated"
> FROM "Projects"
> WHERE startswith(file.name, "TODO") AND !contains(file.path, "/templates/") AND !contains(file.path, "/archive/") AND !contains(file.path, "/backups/") AND length(filter(file.tasks, (t) => !t.completed)) > 0
> SORT length(filter(file.tasks, (t) => !t.completed)) DESC
> ```

> [!info]- How this vault works
> - **Questions for you** lists what Hermes needs you to decide, each linked to its project. Answer in the note; the lane that asked picks your answer up and closes the question with a note of what it did.
> - **Tasks for you** lists things only you can do (TaskNotes, also on your phone). Hermes logs each session's work under **Hermes log** in the daily note.
> - With the vault sync on, `Projects/` holds the docs of every Heartbeat project, synced both ways with the repos: an edit here reaches the repo within about 20 seconds, and the agents' edits arrive here the same way ([[Projects/About this sync|About this sync]]).
> - Omnisearch (ribbon icon) searches every note; the Smart Connections pane lists the notes closest in meaning to the one you are reading.

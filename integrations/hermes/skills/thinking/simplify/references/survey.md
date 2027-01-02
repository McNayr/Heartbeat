# Survey

A read-only map of the target: what it is for, what depends on it, and every
element classified with evidence.

## Done when

- **Purpose** is stated from the target's spec or docs, or derived from callers
  and git history, with sources cited. Say when it was inferred.
- **Dependents** are listed with `file:line` or a config key: callers, imports,
  string references (cron, hooks, systemd, config, workflow files, skill tables,
  dynamic imports, spawned commands), docs, tests, and other repos that call it.
  List every search run, including those that found nothing.
- **Findings** give every element exactly one class:

| Class | Meaning |
|---|---|
| load-bearing | a named dependent or requirement relies on it |
| duplicate | another element, named, does the same job |
| dead | no dependent, with the searches that showed it |
| cruft | stale comments, history prose, unused config, leftover scaffolding |
| over-abstracted | an indirection with one caller or one implementation |
| unknown | the evidence does not settle it |

- **Baseline** is recorded before any change: test and probe commands, pass
  counts, and behaviours no test covers.
- **Interfaces** read from outside are saved one file each in
  `<records>/interfaces/`: CLI `--help`, `--json` shape, tool or API schemas,
  exported names.
- `<records>/survey.md` has non-empty `PURPOSE`, `DEPENDENTS`, `FINDINGS` and
  `BASELINE` headings.
- A survey-only reply gives the record path, the count per class, and each dead,
  duplicate, cruft and over-abstracted finding with its evidence.

## Never

- Edit, create or delete a file in the target, beyond the records.
- Call something dead or duplicate from a single search.
- Call something cruft because it looks old. If nobody can explain it, it is
  unknown, and unknown stays.
- Survey the wrong scope. Ask at most three questions, or state the reading you
  picked: "Picking X over Y because R; redirect if wrong."
- Run a command whose effects you have not checked. Some baselines write files,
  send messages or touch live systems.

## Commands

Run from the target's repo root.

```bash
rg -n --hidden --glob '!.git' --fixed-strings "<symbol or filename>" <every root that could call it>
git log --follow --format='%h %ad %s' --date=short -- <path>   # why each piece arrived
git log -S"<symbol>" --format='%h %ad %s' --date=short         # when callers came and went
<cli> --help > <records>/interfaces/<name>.help.txt
```

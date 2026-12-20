# Syncing Third-Party Skills Into Hermes

Part of the `writing-skills` skill. Use when researching, porting, or re-syncing
skills from another agent ecosystem (obra/superpowers, anthropics/skills, skills.sh,
ClawHub) into `~/.hermes/skills`.

## Finding and judging candidates

- Search every source once per topic (`hermes skills search <topic>`; GitHub code search
  for `SKILL.md` + the domain words; `anthropics/skills`, `obra/superpowers` and their
  authors' adjacent repos). Unauthenticated GitHub API calls are capped at 60/h — use the
  API only for metadata/tree listings and read bodies from `raw.githubusercontent.com`.
- Never install a bare name (`cfo`, `user-research`, `pricing`): it resolves to several
  sources. Use the full identifier from the source repo. ClawHub listings mix mirrors of
  GitHub repos, CLI stubs, paid lead-ins, and skills bound to a foreign data dir — install
  from the source repo, not the mirror.
- Judge by the body, not the title: `hermes skills inspect <id>` (registry previews can
  time out at 60 s — retry once before judging) or curl the raw SKILL.md. Mark as
  **adapt only** anything that reads `../../shared/*`, `${CLAUDE_PLUGIN_ROOT}`, a plugin
  root, a vendor connector, or renders HTML artifacts by default; note skills that expect a
  project context file (e.g. `.agents/<x>.md`) and open with a questionnaire without it —
  create that file per project before first use.
- Licence gates: CC BY-NC-SA → exclude; Apache-2.0 → keep a NOTICE line in
  `references/`; CC-BY-4.0 → keep the attribution line; unknown → paraphrase, never copy.
- Risk gates: anything that sends (email, DM, CRM write, post), scrapes against ToS, or
  needs credentials stays approval-gated in Hermes terms or is adapt-only source material.
- Record every candidate (name, identifier/URL, stars or installs, last update, licence,
  what it does, overlap with installed skills, risk, verdict install/adapt/author/skip, one
  reason) in a research report with a shortlist of exact install commands and an
  author-list for topics with no good skill; the operator approves the shortlist, then
  install with `--category <c>`, `--name` for generic upstream names, the duplicate-name
  check after every install, a ledger row per skill, and pins for the core ones.

## Fetch

- `web_extract` may be blocked on the host; `curl -sL` to
  `https://raw.githubusercontent.com/<owner>/<repo>/main/skills/<name>/SKILL.md` works.
- Supporting files: `https://api.github.com/repos/<owner>/<repo>/contents/skills/<name>`
  (recurse into `dir` entries; `download_url` per file). Record the upstream commit:
  `https://api.github.com/repos/<owner>/<repo>/commits/main` → `sha[:7]`, date.
- Hub-published skills: prefer `hermes skills install <owner>/<repo>/<skill> --category C --yes`
  (resolves via skills.sh; supporting files come along). Hermes' skills-guard can refuse a
  skill outright (high-risk patterns; `--force` does not override) — report, don't work around.

## Three-way merge

Compare upstream vs the installed copy vs the Hermes stock copy
(`~/.hermes/hermes-agent/skills/<category>/<name>/`). The stock copy is often newer than a
local copy and already carries Hermes conventions — start from it, then merge upstream
improvements, then re-apply local-only additions. Archive the previous local copy under
`~/.hermes/skills/.archive/pre-sync-<date>/` first; never delete.

Before overwriting, re-read the live file: another session may have edited it since your
backup (a `write_file` refusal "modified since you last read it" is that signal).

## Adaptation table

| Upstream (Claude Code / superpowers) | Hermes |
|---|---|
| `superpowers:<skill>` | `<skill>` (load with `skill_view`) |
| `your human partner` | `the user` (regex across line breaks: `[Yy]our human\s+partner`) |
| `Task` tool / `Subagent (general-purpose): … prompt:` | `delegate_task(tasks=[{"goal": …, "context": …}])` — no `toolsets`/`model` args in 0.23; child model = `delegation.model` |
| `TodoWrite` | `todo_list(todos=[…], merge=True)` |
| `Skill` tool | `skill_view(name)` |
| per-dispatch model choice | `delegation.model` in config.yaml, or `hermes chat -q "<prompt>" -m <model> -Q` via terminal |
| `.superpowers/<x>` scratch dirs | `.hermes/<x>` (sed every script and doc consistently) |
| native worktree tool (`EnterWorktree`) | `hermes -w` session flag; otherwise the git fallback |
| `dot` digraphs | plain-text flow (Hermes skills render as text) |

## Frontmatter and layout rules that bite

- `description:` ≤ 60 chars, `"Use when <trigger>. <behavior>."`, **quoted** — an unquoted `: `
  breaks YAML, Hermes falls back to a line parser, `platforms:` becomes a string and the skill
  reports "not supported on this platform".
- `name:` equals the directory name; two skills with the same `name:` in the same tier shadow
  each other and neither loads. Check: `find ~/.hermes/skills -name SKILL.md -not -path '*/.archive/*' | xargs grep -h '^name:' | sort | uniq -d`.
- `skill_view` lists only `references/*.md`, `scripts/*.{sh,py,js,ts,rb,bash}`, `templates/`,
  `assets/`. Move upstream top-level `.md` helpers to `references/`, give extensionless
  scripts a `.sh` suffix and patch their `"$here/<script>"` cross-references.
- Keep `metadata.hermes.{tags,related_skills}`; add `upstream:` with the source URL; bump
  `version` and note "synced <date>" in `author:`.

## Verify (the loader skill_view really uses)

```bash
PY=$(ls -d ~/.hermes/tools/python-3.*/bin/python3 | head -1)   # Hermes-managed interpreter
cd ~/.hermes/hermes-agent && "$PY" -I - <<'EOF'
import sys, os, json
sys.path.insert(0, "."); os.environ.setdefault("HERMES_HOME", os.path.expanduser("~/.hermes"))
import hermes_bootstrap            # wires the uv-managed site-packages (ruamel etc.)
from tools.skills_tool import skill_view
r = json.loads(skill_view("<name>")); print(r["success"], r.get("error"), r.get("linked_files"))
EOF
```

Run bundled scripts for real on a throwaway git repo (sample plan, two commits) before
declaring them ported. `hermes skills list 2>&1 | grep -c .` and the dup-name check close
the loop.

## Hub updates

- `hermes skills update` skips skills flagged "local edits" even when no file changed since
  install (hash-scheme drift); back the dir up to `.archive/pre-update-<date>/` and use
  `hermes skills update <name> --force`.
- `hermes skills uninstall <name> --yes` only removes the lock entry's `install_path` if it still
  exists — safe way to clear a lock entry after moving a duplicate to `.archive/`.
- ClawHub slugs can stop resolving ("No skill named … found in any source") while `check` still
  says `update_available`; look for an `official/…` replacement instead of forcing.

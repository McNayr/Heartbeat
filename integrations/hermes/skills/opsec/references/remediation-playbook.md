# Remediation Playbook

Ordered from "do now, no approval" to "approval-gated, irreversible". Work
down the ladder only as far as the findings require. `$SKILL` = this skill's
directory; `IDS=~/.hermes/opsec/identifiers.txt`.

| # | Step | Approval | Fixes |
| --- | --- | --- | --- |
| 1 | Rotate any leaked secret | none — do it first | the credential (not the repo) |
| 2 | Stop future metadata leaks (noreply identity, GitHub e-mail privacy) | none | every commit from now on |
| 3 | Make the repo private | none for a leaking public repo (tell the operator) | exposure, not the content |
| 4 | Sanitize in place | none | rows at `HEAD` / `UNTRACKED` / `TREE` only |
| 5 | Sanitized fresh export (new repo, no history) | operator decision | everything, for repos that may lose history |
| 6 | History rewrite (`git filter-repo --mailmap` / `--replace-text`) + force-push | **explicit approval, same turn** | rows at shas, tags, `<meta-*>` |
| 7 | GitHub retention: support request or delete/recreate | operator action | unreachable objects GitHub still serves |
| 8 | Record an "accept exposure" decision instead of 5–7 | operator decision | nothing — documents the risk |

## 1. Secrets: rotate first, always

A `secret` row means the value existed in a copy you do not control (every
clone, GitHub's cache, CI logs). Revoke and re-issue it before anything else;
no rewrite makes a leaked token safe. Then treat the row like content (§4–§6).

## 2. Stop the metadata leak going forward

No history change, two minutes, no approval:

```bash
# GitHub → Settings → Emails: tick "Keep my email addresses private" AND
# "Block command line pushes that expose my email". Note the address shown:
# <id>+<login>@users.noreply.github.com   (operator UI action — ask, do not assume)
git -C <repo> config user.name  "<login>"
git -C <repo> config user.email "<id>+<login>@users.noreply.github.com"
# optional, every repo on this machine:
git config --global user.name "<login>"; git config --global user.email "<id>+<login>@users.noreply.github.com"
git config --global user.useConfigOnly true     # refuse commits with a guessed identity
git -C <repo> log -1 --format='%an <%ae> | %cn <%ce>'   # verify after the next commit
```

Annotated tags carry a tagger identity too — re-tag with the new identity when
you next release; existing tags are history (§6).

## 3. Make private — the fastest stopgap

For a public repo with findings: `gh repo edit <owner>/<repo> --visibility private`
(recent `gh` versions also require `--accept-visibility-change-consequences`);
with `gh` logged out, ask the operator to flip it in the repo's Settings.
Report it immediately. This stops *new* readers; it does not remove forks,
caches or archive copies. Decide §5–§8 afterwards.

## 4. Sanitize in place (content at HEAD only)

Applies when every row is at `HEAD`, `UNTRACKED` or `TREE` and `history=0`:

```bash
OPSEC_MASK=0 OPSEC_HISTORY=0 OPSEC_IDENTIFIERS_FILE="$IDS" bash "$SKILL/scripts/opsec-scan.sh" <repo>  # local terminal only
# edit each row per redaction-rules.md (placeholders, role names, synthetic fixtures)
OPSEC_IDENTIFIERS_FILE="$IDS" bash "$SKILL/scripts/opsec-scan.sh" <repo>   # must be total=0 (full scan)
git -C <repo> add -A && git -C <repo> commit -m "Sanitize identifiers"      # with the noreply identity (§2)
```

If the full scan still shows rows at shas, the leak is already in history and
this step did not fix it — it only stopped adding to it. Say so explicitly.

## 5. Sanitized fresh export (recommended for private → public)

Keeps nothing of the old history; the only clean way to publish a repo whose
every commit carries identifiers:

```bash
mkdir -p "$TMPDIR/export" && git -C <repo> archive --format=tar HEAD | tar -x -C "$TMPDIR/export"
# sanitize: paths → $HOME-relative or placeholders, identities → placeholders, prune archive/chronology docs
sed -i -E 's#/home/[A-Za-z0-9._-]+#/home/<user>#g' $(rg -l '/home/' "$TMPDIR/export")
OPSEC_IDENTIFIERS_FILE="$IDS" bash "$SKILL/scripts/opsec-scan.sh" --tree "$TMPDIR/export"   # total=0
bash "$SKILL/scripts/opsec-scan.sh" --tree "$TMPDIR/export"                                # total=0
git -C "$TMPDIR/export" init -b main && git -C "$TMPDIR/export" add -A \
  && git -C "$TMPDIR/export" -c user.name="<login>" -c user.email="<id>+<login>@users.noreply.github.com" commit -m "Initial public release"
OPSEC_IDENTIFIERS_FILE="$IDS" bash "$SKILL/scripts/opsec-scan.sh" "$TMPDIR/export"           # total=0, now incl. metadata
# push to a NEW repo; never flip the private original to public
```

## 6. History rewrite — APPROVAL GATE

Present this block to the operator and wait for an explicit "yes" in the same
turn. Consequences to state: every SHA changes; every existing clone, fork and
open PR breaks; signed tags lose their signatures; GitHub keeps the old
objects reachable by SHA until §7; third-party copies are untouched; secrets
still need §1.

```bash
# 0. tool: git filter-repo is NOT installed here. Operator installs it
#    (sudo pacman -S git-filter-repo  |  pipx install git-filter-repo) — never auto-install.
# 1. fresh mirror under $TMPDIR; never rewrite the working clone
cd "$TMPDIR" && git clone --mirror <remote-url> rewrite.git
# 2a. metadata: one mailmap line per old identity (author, committer AND tagger are rewritten)
printf '%s\n' '<login> <<id>+<login>@users.noreply.github.com> <old-personal-email>' > mailmap.txt
# 2b. content: literal==>replacement per line, generated from $IDS at run time,
#     kept under $TMPDIR, never committed anywhere
#     e.g.  /home/<realuser>==>/home/<user>      <customer-code-name>==>demo-lane
git -C rewrite.git filter-repo --mailmap ../mailmap.txt --replace-text ../replacements.txt
# 3. verify before anything leaves the machine
git -C rewrite.git log --all --format='%an <%ae> | %cn <%ce>' | sort -u      # only the noreply identity
for t in $(git -C rewrite.git tag); do git -C rewrite.git cat-file -p "$t" | grep '^tagger' || true; done
OPSEC_IDENTIFIERS_FILE="$IDS" bash "$SKILL/scripts/opsec-scan.sh" rewrite.git  # total=0 (bare repo: history + metadata)
# 4. force-push — second approval point
git -C rewrite.git push --force --all && git -C rewrite.git push --force --tags
# 5. re-clone; discard the old working clone only after the fresh clone scans clean
```

Record the approval, the time, and the before/after summary lines in the
project's decision log.

## 6a. In-place history reset for small repos (no `filter-repo`)

When the tree at `HEAD` is already clean (`head=0`) and only metadata or a
few history-only lines leak, a repo with a handful of commits and no forks
needs no rewrite tool: replace the history with one fresh commit. Same
approval gate as §6 (every SHA changes, clones break).

```bash
# 0. access check first: `gh` may be logged out while git push credentials work
GIT_TERMINAL_PROMPT=0 git -C <repo> push --dry-run origin HEAD:refs/heads/push-probe   # a dry run creates nothing
# 1. private backup of the old history, outside every repo
mkdir -p ~/.hermes/opsec/backups && git -C <repo> bundle create ~/.hermes/opsec/backups/<repo>-pre-scrub-$(date +%Y%m%d).bundle --all && chmod 600 ~/.hermes/opsec/backups/*.bundle
# 2. one clean commit from the current tree, under the noreply identity (§2)
cd <repo> && git checkout -q --orphan scrubbed && git add -A && git commit -m "<name> <version> — public release (history reset for privacy)" && git branch -M scrubbed main
git tag -d <tag>; git tag -a <tag> -m "<name> <version>"        # annotated tags carry a tagger identity: re-create them
OPSEC_IDENTIFIERS_FILE="$IDS" bash "$SKILL/scripts/opsec-scan.sh" "$PWD"   # expect head=0; history rows now come only from the local reflog/backup refs
# 3. push — second approval point
git push --force origin main && git push origin :refs/tags/<tag> && git push origin <tag>
# 4. make the local clone match what was published, then rescan to total=0
git branch -D <any-backup-branch>; git reflog expire --expire=now --all && git gc -q --prune=now
OPSEC_IDENTIFIERS_FILE="$IDS" bash "$SKILL/scripts/opsec-scan.sh" "$PWD"   # total=0 (url rows allowed)
```

The scanner reads `--all --reflog`, so until step 4 it keeps reporting the
old history from local refs — that is the backup, not a failed push. Then do
§7: the old commits are still served by SHA.

## 7. GitHub retention after a rewrite

Force-pushed-away commits stay fetchable by SHA (and visible in cached PR /
commit views) until GitHub garbage-collects them. Two ways to finish:

- small repo, no forks: delete the repository on GitHub and re-create it from
  the rewritten mirror (`git push --mirror`) — simplest and complete;
- otherwise: open a GitHub support request asking to remove cached views and
  unreachable objects for `<owner>/<repo>`, listing the old SHAs.

Prove the remote state without credentials (public repo) and report it:

```bash
curl -s "https://api.github.com/repos/<owner>/<repo>/commits?per_page=20" | python3 -c "import sys,json; cs=json.load(sys.stdin); print(len(cs), [(c['sha'][:7], c['commit']['author']['email'].split('@')[-1]) for c in cs])"   # count + e-mail domains only
curl -s "https://api.github.com/repos/<owner>/<repo>/tags" | python3 -c "import sys,json; print([t['name'] for t in json.load(sys.stdin)])"
curl -s -o /dev/null -w '%{http_code}\n' "https://api.github.com/repos/<owner>/<repo>/commits/<old-sha>"   # 200 = still retained → delete/recreate or support request
```

If `gh` is not authenticated with the `delete_repo` scope, delete/recreate is
an operator UI action: delete the repo, re-create it empty with the same name
and visibility, then `git -C <repo> push -u origin main && git -C <repo> push origin --tags`
from the already-clean clone; re-run the `commits/<old-sha>` probe (expect 404).

Also check: Actions logs, release assets, PR/issue comments quoting the old
content — delete or edit them by hand.

## 8. Accepting the exposure

Legitimate when the value is already public elsewhere, the repo has no
reach, or the cost of §6–§7 exceeds the risk. Write the decision down (what
leaked, why it is accepted, date) in the decision log, still do §2, and
re-scan after any later change. A silent "it's probably fine" is not a decision.

## After any remediation

1. Re-run both scans ([pre-publish-checklist.md](pre-publish-checklist.md) §2–§3) and append the new summary lines to the audit record.
2. Install the opt-in pre-push hook on repos that will be pushed again.
3. Add any identifier that was missed to `$IDS` ([identifiers-file.md](identifiers-file.md)) so the next scan catches it.

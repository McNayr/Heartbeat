# Pre-Publish Checklist

Run this before any `git push`, visibility change, new public repo, slice
promotion, or hand-off that leaves the private workspace. Every step is
read-only except the explicit fixes. `$SKILL` = this skill's directory
(normally `~/.hermes/skills/security/opsec`); `IDS=~/.hermes/opsec/identifiers.txt`.

## 0. Preconditions

- `test -r "$IDS" && stat -c '%a' "$IDS"` → file exists, mode `600`. Missing
  file = the scan is blind to private names; create it first
  ([identifiers-file.md](identifiers-file.md)).
- New project, customer, host or account since the last scan? Add its
  pattern to `$IDS` *before* scanning, or the scan cannot find it.
- Optional, after editing the scanner: `bash "$SKILL/scripts/selftest.sh"` → `PASSED`.

## 1. Identity check (metadata layer)

```bash
git -C <repo> log --all --reflog --format='%an <%ae>%n%cn <%ce>' | sort -u   # authors + committers
git -C <repo> for-each-ref --format='%(refname:short) %(objecttype)' refs/tags  # annotated tags…
git -C <repo> cat-file -p <tag> | grep '^tagger'                             # …carry a tagger identity
git -C <repo> config user.name; git -C <repo> config user.email             # what the NEXT commit will carry
```

Expected: only `<login> <<id>+<login>@users.noreply.github.com>` (or another
deliberately public identity). Anything else is a `history-rewrite-needed`
finding for existing commits and a `git config` fix for future ones
([remediation-playbook.md](remediation-playbook.md) §2, §4).

Date offsets: `git -C <repo> log --all --format='%ai%n%ci' | awk '{print $3}' | sort -u`
should print only `+0000`. A local offset is a location hint: commit with
`TZ=UTC` from now on (amend and rebase too), and rewrite old commits only if
the operator asks.

## 2. Scan with the identifiers file

```bash
OPSEC_IDENTIFIERS_FILE="$IDS" bash "$SKILL/scripts/opsec-scan.sh" <repo>
```

Required: exit 0 and `total=0`. Read the rows, not just the summary — `url`
rows do not fail the scan but must all be public vendor/docs links.

## 3. Scan as a stranger (generic patterns only)

```bash
bash "$SKILL/scripts/opsec-scan.sh" <repo>
```

Required: exit 0 and `total=0`. This is what any third-party scanner sees.
Both runs clean = publishable content and metadata.

## 4. Slices and exports

For files that are not committed yet (a promotion slice, a sanitized export, a
skill directory), scan the files themselves — a repo scan would include the
destination repo's whole history and hide the slice's own result:

```bash
OPSEC_IDENTIFIERS_FILE="$IDS" bash "$SKILL/scripts/opsec-scan.sh" --tree <path> [<path>…]
bash "$SKILL/scripts/opsec-scan.sh" --tree <path> [<path>…]
```

Only then `git add` / commit in the public repo, then re-run step 2 on it.

## 4a. Release artifacts (binaries, packages)

Publish only CI builds (SKILL.md rule 8). Before a draft release goes public,
download the CI artifact, check its checksum, unpack it under `$TMPDIR`, and
scan the unpacked tree in text mode: a recursive `rg` stops reading a file at
its first NUL byte, so a plain scan misses most of a binary.

```bash
grep -v -E '^\s*(#|$)' "$IDS" > "$TMPDIR/ids.re"   # drop comments and blank lines: an empty pattern matches everything
rg -a -i -l -f "$TMPDIR/ids.re" <unpacked>          # expect no output
rg -a -o -N --no-filename '/home/[A-Za-z0-9._-]+' <unpacked> | sort | uniq -c   # a CI build shows only /home/runner
rm -f "$TMPDIR/ids.re"
```

A short or broad identifier can match inside bundled third-party code: look
at the match (`rg -a -i -o -m3 -f "$TMPDIR/ids.re" <file>`) before calling it
a leak, and make that identifier more specific rather than ignoring it. Pack
archives with `tar --owner=0 --group=0 --numeric-owner` so the file list
carries no user names (`tar -tvf` shows `0/0`).

## 5. Decide

| Result | Verdict | Next |
| --- | --- | --- |
| both runs `total=0` | clean | publish; paste both summary lines into the hand-off / decision record |
| rows only at `HEAD` / `UNTRACKED` / `TREE` | sanitize-in-place | [redaction-rules.md](redaction-rules.md), commit with the noreply identity, back to step 2 |
| rows at a sha, `tag=…`, `DANGLING` or `<meta-*>` | history-rewrite-needed | stop; present options from [remediation-playbook.md](remediation-playbook.md) §5–§7; wait for approval |
| any `secret` row | rotate | rotate the credential now, then continue with the row that applies |

## 6. Outside git (the scan cannot see these)

- Repo visibility: `gh repo view <owner>/<repo> --json visibility,isFork,forkCount,stargazerCount`.
- GitHub account: Settings → Emails → "Keep my email addresses private" and
  "Block command line pushes that expose my email" (operator UI action).
- Actions logs, release assets, issues / PR comments, wiki, GitHub Pages.
- Third-party copies of anything already public (search caches, archive
  services, code-search mirrors) — a rewrite does not reach them.
- Ignored directories, local-only state DBs, the Hermes session store — not
  scanned on purpose; make sure nothing from them is being promoted.
- Entropy-based secret detection: `gitleaks` / `trufflehog` are not installed
  here; the regex set covers known token formats only.

## 7. Afterwards

- Repeatedly pushed repo → install the opt-in hook:
  `cp "$SKILL/templates/pre-push" <repo>/.git/hooks/pre-push && chmod +x <repo>/.git/hooks/pre-push`.
- Record the summary lines (masked, `repo=` already shows `~`) in the project's
  decision/chronology record; append remediation re-scans to the audit record.
- Hand-off / report text: identifiers by category only ("the VPS alias", "a
  customer code name"), never the value; `OPSEC_MASK=0` output never leaves
  the local terminal.

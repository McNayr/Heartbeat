---
name: opsec
description: "Use before publishing or pushing. Scan, redact, verify."
version: 0.2.0
author: Heartbeat private workspace (distilled from the 2026-11-06 opsec audit)
license: private
metadata:
  hermes:
    tags: [opsec, security, privacy, git, publishing, redaction, secrets, pii]
    related_skills: [heartbeat, verification-before-completion, github]
---

# OpSec: Publish Without Leaking

## Overview

A repository can have perfectly clean tracked files and still tell the world
**who** wrote it (commit and tag author name + personal e-mail) and **where**
(`/home/<user>` paths, hostnames, private project and customer code names).
Git keeps all of it forever — history, reflog, stash, annotated tags — long
after the line is gone at HEAD.

**Core principle:** nothing leaves the machine until a read-only scan of all
three layers — content at HEAD, full history, commit/tag metadata — returns
`total=0` twice: once with the private identifiers file, once without (what a
stranger's scanner sees).

Scanning is read-only and cheap. Redaction is a deliberate edit. Rewriting
history is approval-gated. Keep the three apart.

## When To Use

- Before `git push` to any remote, before flipping a repo public, before
  creating a public repo from private work, before publishing a release
  asset or package.
- Before promoting a slice into the public Pulse repo: scan the slice with
  `--tree` **before** `git add`/commit, not after.
- Before sharing a handoff, transcript, log excerpt or report outside the
  private workspace.
- After a new project, customer, host or account appears: extend the
  identifiers file first ([references/identifiers-file.md](references/identifiers-file.md)).

## Quick Reference

Scanner: `scripts/opsec-scan.sh` — read-only, only `mktemp` under `$TMPDIR`,
needs `git` + `rg`. `$SKILL` below is this skill's directory (`skill_dir` in
`skill_view`), normally `~/.hermes/skills/security/opsec`.

| Situation | Command |
| --- | --- |
| Full repo: tree, untracked, history, reflog/stash, metadata, tags, dangling blobs | `OPSEC_IDENTIFIERS_FILE=~/.hermes/opsec/identifiers.txt bash "$SKILL/scripts/opsec-scan.sh" <repo>` |
| Slice / directory / export not yet committed | `OPSEC_IDENTIFIERS_FILE=~/.hermes/opsec/identifiers.txt bash "$SKILL/scripts/opsec-scan.sh" --tree <path> [<path>…]` |
| What a stranger sees (generic patterns only) | same command without `OPSEC_IDENTIFIERS_FILE` |
| Quick working-tree + metadata check | prefix `OPSEC_HISTORY=0` |
| Raw matches (local terminal only, never in a shared transcript) | prefix `OPSEC_MASK=0` |
| Benign strings for one repo | `OPSEC_ALLOWLIST_FILE=<file>` (one substring per line) |
| Prove the scanner still works | `bash "$SKILL/scripts/selftest.sh"` |
| Scan this skill's own files (its self-test plants fake fixtures listed in `.opsec-allowlist`) | `OPSEC_ALLOWLIST_FILE="$SKILL/.opsec-allowlist" OPSEC_IDENTIFIERS_FILE=~/.hermes/opsec/identifiers.txt bash "$SKILL/scripts/opsec-scan.sh" --tree "$SKILL"` |
| Block leaking pushes (opt-in, per repo) | `cp "$SKILL/templates/pre-push" <repo>/.git/hooks/pre-push && chmod +x <repo>/.git/hooks/pre-push` |

Output rows are `<file>:<commit>:<category>:<masked-match>`; the last line is
`OPSEC-SCAN SUMMARY repo=… total=N secret=N pii=N sysid=N private=N url=N head=N history=N untracked=N`.
Exit 1 on any secret/pii/sysid/private row; `url` rows are informational.
`<meta-author>`, `<meta-message>`, `<meta-tag>` rows are metadata leaks.
`head=0` with `history>0` means sanitizing the working tree cannot fix it.

## Verdict → Action

| Scan result | Verdict | Do |
| --- | --- | --- |
| `total=0` in both runs | clean | push / publish; keep the summary lines as evidence |
| rows only at `HEAD`, `UNTRACKED`, `TREE` | sanitize-in-place | redact per [references/redaction-rules.md](references/redaction-rules.md), commit, rescan |
| rows in history or any `<meta-*>` row | history-rewrite-needed | STOP at the approval gate: [references/remediation-playbook.md](references/remediation-playbook.md) |
| any `secret` row | rotate | revoke/rotate first; then the row above that applies |
| already public and leaking | make-private | fastest stopgap, then decide rewrite vs. accept |

## Rules

1. Commit as a pseudonymous identity: `<id>+<login>@users.noreply.github.com`
   via repo-local `git config user.name` / `user.email` (`<id>` from
   `gh api user --jq .id`), and commit with `TZ=UTC git commit …`: author and
   committer dates carry the local UTC offset, a location hint; amend and
   rebase re-stamp the committer date, so they need `TZ=UTC` too. GitHub "Keep
   my email addresses private" and "Block command line pushes that expose my
   email" are operator UI actions — ask for them, never assume they are on.
2. Write placeholders, never the real thing: `/home/<user>`, role names
   (`laptop`, `vps`) instead of hostnames, `<matrix-id>`, `example.com`,
   `demo-lane`. Fixtures, lane examples, checkpoints, commit messages and
   handoffs count as content.
3. Never copy a line of `~/.hermes/opsec/identifiers.txt` into a repo, skill,
   report or chat. Name the category, not the value.
4. False positives go into the allowlist, never into a weakened pattern.
5. History rewrites and force-pushes require explicit operator approval in the
   current turn, run on a fresh clone, and a clean rescan before the push.
6. Report masked rows and counts; the unmasked view stays in the local terminal.
7. Publish private work as a new repo with its own history: `git init` in a
   fresh folder, copy in only the files meant for the public, rewrite local
   paths and names, scan with `--tree`, then commit. Pushing the private repo,
   or any branch of it, publishes every private commit behind it.
8. Binaries and packages for the public come from CI, never from a local
   build: compilers and bundlers record absolute build paths (the login name)
   in dependency manifests, debug/`.pdb` paths and panic strings. Scan the
   unpacked artifact before publishing it (checklist §4a).
9. Run the push as its own command, after the scans and the local commit.
   `git push`, `gh repo create --push`, `gh release create` and
   `gh workflow run` can raise an approval prompt that the operator answers in
   the terminal, not in chat. An unanswered prompt comes back as a denial that
   bars any retry until the operator replies, and a bundled command loses its
   local steps with it. After a denial, say exactly what did not run and wait.

## Red Flags — Stop And Rescan

| Thought | Reality |
| --- | --- |
| "Tracked content is clean, the push is safe" | Author and tagger identities are pushed too; `head=0` says nothing about `<meta-author>`. |
| "It's private, placeholders can wait" | Today's fixture name is next year's history rewrite; every commit is permanent. |
| "I'll fix it in the next commit" | HEAD fixes leave the line in every earlier commit, the reflog and GitHub's object cache. |
| "It's only a code name / lane example" | Code names map the portfolio and the customers; they are identifiers. |
| "Hook is slow, `--no-verify` just this once" | `OPSEC_HISTORY=0 git push` is the quick path; bypasses are recorded, not silent. |
| "A rewrite is just one command" | It breaks every clone, changes every SHA, and still needs GitHub support or delete/recreate. Approval first. |
| "`--tree` said total=0, the slice is clean" | A binary file in a `--tree` folder (a `__pycache__/*.pyc`, an image) gets past the scanner's NUL check, which current rg refuses (`rg -e '\x00'` exits 2; fixed 2026-11-25: `emit_file` now skips binaries with `LC_ALL=C grep -qI .`), and then rg reads the whole stream as binary and reports nothing. Every count drops to 0, url too. Name text files, or remove `__pycache__` first, and expect url>0 when the files hold links. |

## References

- [references/pre-publish-checklist.md](references/pre-publish-checklist.md) — the gate, step by step: identities and date offsets, both scans, release artifacts (§4a), what the scan cannot see.
- [references/redaction-rules.md](references/redaction-rules.md) — replacements, where identifiers hide, the allowlist.
- [references/remediation-playbook.md](references/remediation-playbook.md) — sanitize-in-place, in-place history reset for small repos (§6a), mailmap/filter-repo plan (approval gate), GitHub retention proof, privacy settings, secret rotation.
- [references/identifiers-file.md](references/identifiers-file.md) — maintaining the private pattern list.

Canonical source: the private Heartbeat workspace, `integrations/hermes/skills/opsec/`;
install or verify the installed copy with `integrations/hermes/install_opsec_skill.sh [--check]`.

# The Identifiers File

`~/.hermes/opsec/identifiers.txt` is the only place the raw list of private
names lives. The scanner reads it; nothing else should. It turns the generic
scan ("does this look like an e-mail / path / token?") into a targeted one
("does this mention *my* machines, projects, customers, accounts?").

## Location and permissions

```bash
mkdir -p ~/.hermes/opsec && touch ~/.hermes/opsec/identifiers.txt
chmod 700 ~/.hermes/opsec && chmod 600 ~/.hermes/opsec/identifiers.txt
ls -la ~/.hermes/opsec/      # -rw------- identifiers.txt
```

- Outside every repository, every skill directory, every synced folder.
  `~/.hermes/opsec/` is not under any git work tree; keep it that way.
- Never copy a line into a repo, a skill, a report, a chat message or a
  commit message. The scanner masks matches for exactly this reason; the
  file is the one unmasked artifact.
- One copy per machine that scans (laptop, VPS). Move it over an encrypted
  channel; do not put it in a shared drive or paste it into a terminal that is
  being recorded.
- The scanner refuses to run when `OPSEC_IDENTIFIERS_FILE` points at an
  unreadable path (exit 2); the pre-push hook fails closed for the same reason.

## Format

One extended regular expression per line, matched case-insensitively
(`rg -i`) against every line of content, history and metadata. `#` starts a
comment; blank lines are ignored.

```
# --- host / network ---          (categories only — real values go in your file)
\bmy-laptop-name\b
\bvps-alias\b
192\.168\.42\.
# --- identity ---
first\.last@
Firstname Lastname
# --- projects / customers ---
\bcode-name\b
Code Name Two Words
```

Guidance:

- Escape dots (`example\.com`) and use `\b` around short tokens so `ai-x` does
  not match inside `main-x`.
- Add every spelling you have used: `code-name`, `code_name`, `Code Name`.
- Keep lines literal and specific; a broad word (`matrix`, `console`) floods
  the scan with noise and gets ignored.
- Do not add the public GitHub login: it is inherent in every public repo
  URL. Add it only if a specific repo must not be linkable to that login.

## Categories to cover

| Category | Source (read-only) |
| --- | --- |
| login name and home path (`/home/<realuser>`) | `whoami`, `echo $HOME` |
| workstation, VPS and cluster hostnames | `hostname`, `/etc/hosts` |
| SSH aliases | `grep '^Host ' ~/.ssh/config` (aliases only) |
| LAN subnets, WAN IPs, VPN ranges | `ip -4 addr`, hosting panel |
| private domains and every subdomain in use | DNS zone, reverse-proxy config |
| Matrix / chat account IDs and homeserver | gateway config (host fields only) |
| real name, personal e-mail addresses, personal handles, mail domains | `git config --global user.email` (the thing the scan must catch) |
| business, customer and partner names | the project registry and briefs |
| every private project code name, incl. variants | project registry, folder names under the projects root |
| the private workspace name and its path | the workspace root |
| account names used in CLI examples | existing docs (`--user …` examples) |
| hosting provider / cluster node names | infrastructure docs |

## Extending after something new appears

The moment a new project, customer, host, domain or account is registered —
the same turn, before any scan:

```bash
printf '%s\n' '\bnew-code-name\b' >> ~/.hermes/opsec/identifiers.txt
# prove the line works on a throwaway fixture under $TMPDIR (never /tmp)
mkdir -p "$TMPDIR/opsec-probe" && printf 'mentions new-code-name here\n' > "$TMPDIR/opsec-probe/p.md"
OPSEC_IDENTIFIERS_FILE=~/.hermes/opsec/identifiers.txt bash "$SKILL/scripts/opsec-scan.sh" --tree "$TMPDIR/opsec-probe"   # expect one private row, exit 1
rm -rf "$TMPDIR/opsec-probe"
# then re-scan every repo that might already mention it
for r in <repo1> <repo2>; do OPSEC_IDENTIFIERS_FILE=~/.hermes/opsec/identifiers.txt bash "$SKILL/scripts/opsec-scan.sh" "$r" | tail -1; done
```

Registering the project and adding its identifier are one action; a registry
entry without an identifiers line is the gap the next leak comes through.

## Maintenance

- Review when a project is archived or a host retired: keep the line —
  old names in old history still identify you.
- `wc -l ~/.hermes/opsec/identifiers.txt` in the hand-off is fine; the
  content never is.
- Keep a backup only in encrypted private storage, never in a repo.
- Scratch copies (for example under `$TMPDIR/opsec/`) expire; the
  `~/.hermes/opsec/` copy is canonical.

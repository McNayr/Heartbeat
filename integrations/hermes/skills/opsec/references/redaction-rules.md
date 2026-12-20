# Redaction Rules

What to write instead of the real thing, where identifiers hide, and the
allowlist of known false positives. Rule of thumb: a reader of the public copy
must learn nothing about *who* you are, *which machines* you own, *which
domains* you run, or *which private projects and customers* exist.

## Replacements

| Real thing | Write instead | Why |
| --- | --- | --- |
| `/home/<realuser>/…`, `/Users/<realuser>/…`, `C:\Users\<realuser>\…` | `/home/<user>/…`, `~/…`, `$HOME/…`, `<workspace>/…` | the path leaks the login name and the machine layout |
| workstation / VPS / cluster hostnames | role names: `laptop`, `vps`, `node-1` | hostnames are stable keys to your infrastructure |
| SSH `Host` aliases | `<ssh-alias>` or the role name | an alias is a hostname by another name |
| private domain and subdomains | `example.com`, `chat.example.com` | RFC 2606 names are never real |
| Matrix user ID / room ID | `<matrix-id>`, `@operator:example.test`, `!room:example.test` | reveals account + homeserver + domain at once |
| account / handle used in CLI examples (`--user <account>`) | `<account>`, `operator` | combines with the domain into a full identity |
| personal name, personal e-mail | `<operator>`, `operator@example.com`; in git metadata the noreply identity | breaks pseudonymity of the public handle |
| private project, customer, partner, venture code names | `demo-lane`, `<project>`, `<customer>` | code names map the portfolio and the client list |
| private workspace name and its path | `<workspace>`, `$WORKSPACE_ROOT` | names the private system the public code derives from |
| IPv4 / IPv6 / CIDR | `192.0.2.10`, `203.0.113.0/24`, `2001:db8::1` | documentation ranges, never routable |
| MAC, serial, SSID | `<mac>`, `<serial>`, `<ssid>` | device fingerprints |
| session IDs, DB keys, log excerpts | synthesize: `20260101_000000_abcdef`; tiny invented records | real logs carry paths, IDs, timings |
| tokens / passwords in fixtures | `secret-token`, `changeme`, `<token>` — never a realistic-format value | realistic fakes trip scanners and look like leaks |
| phone numbers | `+1 555 0100` | fictional range |

Prose style: say "the VPS", "a customer", "the local-AI project"; the role
carries the meaning the name carried.

## Where identifiers hide

Audit experience, most frequent first:

1. **Commit and tag metadata** — author, committer, tagger name + e-mail in
   every commit and annotated tag. Content checks never see it.
2. **Fixtures and tests** — a real lane/customer name used as "an example",
   `tests/test_*.py` strings, sample checkpoints.
3. **Lane examples and handoffs** — checkpoints, `SESSION_SAVE`, `TODO`,
   chronology, archived state docs quoting real paths, Matrix IDs, log lines.
4. **CLI usage examples** — `--user <account>`, `--workspace /home/<user>/…`.
5. **Commit messages** — the path or lane you were working on.
6. **History-only files** — deleted at HEAD, present in every older commit.
7. **Config paths** — `~/.hermes/.env`, private repo/module names mentioned in
   passing ("see the <private-repo> adapter").

## Allowlist (known safe tokens)

Built into `scripts/opsec-scan.sh` (case-insensitive substrings of the match):
`example.com|org|net|test|invalid`, `localhost`, `127.0.0.1`, `0.0.0.0`,
`255.255.255.255`, `::1`, `yourname`, `your-name`, `<user>`, `<username>`,
`<host>`, `<domain>`, `$home`, `${home}`, `~/`, `secret-token`, `claude.local`,
`changeme`, `placeholder`, `redacted`, `xxxx`, `users.noreply.github.com`,
`noreply@github.com`.

Seen in audited repos and safe (add per repo via `OPSEC_ALLOWLIST_FILE` when
they are reported):

| Token | Why it is safe |
| --- | --- |
| `@<account>:example.test`, `@operator:example.test` | placeholder Matrix IDs |
| `https://github.com/YOURNAME/<repo>.git` | placeholder clone URL |
| `https://github.com/<login>/<repo>` | inherent to a public repo under that login |
| `<user>`, `<ID>`, `<id>+<login>@users.noreply.github.com` | placeholders / documented identity format |
| `MATRIX_ACCESS_TOKEN=secret-token` | fixture value, not a credential |
| `claude.local` | `CLAUDE.local.md` convention, not a host |
| `MATRIX_AUTO_THREAD`, `MATRIX_ENCRYPTION` | variable *names* |
| `access_token": access_token` | dict-key / variable idiom in code, no value |
| `tokens`, `token budget`, `token usage` | LLM-usage prose |
| scanner regex strings inside a `self_test.sh` | the test greps for the words `password\|secret\|token` |
| public vendor / documentation URLs | `url` rows are informational; check they point at public hosts |

## Handling a false positive

1. Confirm it carries no value: a key name, an idiom, a placeholder, a public URL.
2. Prefer rewriting the line so it stops looking like a leak (`token_value =
   token_value` → `value = payload`); otherwise add the exact matched text to
   the repo's allowlist file, e.g. `.opsec-allowlist` containing
   `access_token": access_token`, and scan with `OPSEC_ALLOWLIST_FILE=.opsec-allowlist`.
3. Never loosen or delete a scanner pattern to silence one repo; patterns are
   shared by every scan.
4. An allowlist entry is a substring of the *match*, matched case-insensitively
   — make it as specific as the idiom (`": access_token`, not `token`).

## Redacting a report or handoff

- Masked scanner rows (`abc***(12)`) are safe to paste; raw rows are not.
- Replace every identifier with its category in prose; keep counts and file
  paths relative to the repo root.
- `repo=` in the summary line already shows `$HOME` as `~`.

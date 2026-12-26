# Obsidian vault sync (Vault)

Two-way sync between the Markdown in each Heartbeat project folder and the
operator's Obsidian vault `~/Projects/Vault`. The
project docs reach Obsidian Sync (end-to-end encrypted: his phone and his
backup), and edits made in Obsidian come back to the repos.

## What syncs

- Pairs: `~/Projects/<name>` <-> `Vault/Projects/<name>`, for CODEX
  Heartbeat and every `- Home:` line in [`PROJECTS.md`](../../PROJECTS.md). A
  project added to the registry joins on the next pass; one removed stops
  syncing, and its vault copy stays.
- Only `*.md`, plus the extra suffixes a project gets in `project_suffixes`
  (McNayr Knowledge: `.base` views, canvases, images and PDFs, so its
  originals open in Obsidian). Skipped: dot-folders (`.git`, `.venv`,
  `.obsidian`), the folder names in `skip_dir_names` (`node_modules`,
  `__pycache__`, build trees), a project's `skip_paths` (McNayr Knowledge:
  `50 Imports`, the paid vault copies, and `60 Projects`, the collected
  copies), nested git checkouts, symlinks, and files over 5 MB (the Sync
  Standard limit). Anything else made in the vault (notes outside a project
  folder, and file types a project does not list) stays in the vault.
- Nothing moves: every tool keeps using `~/Projects/...`, and git
  stays the history.

## How a pass decides

The content hash recorded at the last sync decides, file by file:

| Repo copy | Vault copy | Result |
| --- | --- | --- |
| changed | unchanged | copied to the vault (or deleted there) |
| unchanged | changed | copied to the repo (or deleted there) |
| edited | deleted | the edit wins and is restored in the vault |
| deleted | edited | the edit wins and is restored in the repo |
| changed | changed | the newer one wins; the other is saved beside it as `<name>.conflict-<time>-<side>.md` on both sides |

## Safety

- Every file a pass overwrites or deletes is first copied to
  `~/.local/state/heartbeat-vault-sync/trash/<date>/<time>/<repo|vault>/<project>/<path>`
  (kept 30 days).
- A project is refused when a pass would delete more than `max_deletes` (25)
  files on one side, or when its vault or repo folder vanished after earlier
  syncs. Lift the limit once, after checking: `scripts/vault_sync.py --once
  --project '<name>' --allow-deletes '<name>'`.
- Files written in the last 3 seconds, and targets that change during a pass,
  wait for the next pass. Writes are atomic (temp file plus rename) and never
  go through a symlink.
- Repo files that match a token format or an SSN-like number are held back
  from the vault and listed by `--status`; a reviewed false positive goes into
  `allow_held` in [`vault_sync.json`](./vault_sync.json).
- A lost state file cannot delete anything: without a recorded hash every
  difference is treated as new or as a conflict.

## Operating

- Service: `systemctl --user status heartbeat-vault-sync` runs
  `scripts/vault_sync.py --watch 20` (one pass over 32 projects takes about
  0.13 s and 24 MB). Unit source:
  [`heartbeat-vault-sync.service`](./heartbeat-vault-sync.service); install by
  copying it to `~/.config/systemd/user/`, then `systemctl --user
  daemon-reload` and `systemctl --user enable --now heartbeat-vault-sync`.
- Status: `scripts/vault_sync.py --status` (exit 1 when stale or failing).
- Log: `~/.local/state/heartbeat-vault-sync/sync.log` and `journalctl --user -u
  heartbeat-vault-sync`.
- Preview or one project: `scripts/vault_sync.py --once --dry-run [--project NAME]`.
- Counts per project: `scripts/vault_sync.py --list`.
- Tests: `python3 scripts/vault_sync_test.py -v` (13 cases, temporary folders).
- Phone edits reach the repos only while the desktop Obsidian app is open on
  the vault (Obsidian Sync brings them into the vault) and the service runs.

## For lanes

- An uncommitted doc change that no lane made may be the operator's Obsidian
  edit. Keep it. When the lane next commits that file, the edit goes in too;
  otherwise leave it.
- A `*.conflict-<time>-<side>.md` file beside a doc means both copies changed
  within one pass. Merge by hand, then delete the conflict file; the deletion
  syncs.
- Renaming or moving a doc in the repo moves it in the vault (delete plus new),
  and the other way round.
- Never write secrets into docs. A held-back file stays out of the vault until
  it is fixed or allowed.
- The docs hold many `- [ ]` steps. In the vault's Tasks queries, scope by path
  (`path includes Projects/SRV07`) or set a Tasks global filter, or every plan
  step shows up as a task.
- Keep Templater's "Trigger on new file creation" off for this vault (or limit
  it to folders outside `Projects/`): a few docs quote `<% %>` syntax, and that
  trigger would run it when the sync creates the file.

## Remove

Stop the service first, or deletions in the vault will reach the repos:
`systemctl --user disable --now heartbeat-vault-sync`, then delete
`~/.config/systemd/user/heartbeat-vault-sync.service`. The vault copies can
stay; `~/.local/state/heartbeat-vault-sync/` holds the state, log and trash.

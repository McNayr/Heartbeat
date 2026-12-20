# Reset or wipe a self-hosted service

Use when the operator asks to wipe a service's data (accounts, history, keys)
and rebuild it. Worked example: MeridianTechnicalNOC
`planning/MATRIX_WIPE_AND_REBUILD_2026-12-13.md`, with
`scripts/matrix_backup_remote.sh`, `scripts/matrix_wipe_remote.sh`,
`scripts/matrix_rebuild_hermes.py` and `scripts/matrix_switch_hermes.sh`
(Synapse on Postgres, with the Hermes gateway as a client).

## 1. Recheck before agreeing

- Probe the symptom he named, read-only:
  - the certificate's dates, chain and protocol (`openssl s_client -showcerts`);
  - the `http://` redirect;
  - the app's discovery and login endpoints;
  - his client sessions in the app database, for every account he might have
    used: his phone can be signed in to another account than the one you
    expect, and a check of one account then reports it missing.
- Tell him what a wipe does not touch. It resets the app's data only: TLS,
  DNS and routing live in the reverse proxy, and a client-side problem (an
  unverified device, no key backup) comes back unless he fixes it on the
  client after the rebuild.
- Offer the choice in one `clarify`, with the smallest fix first and
  recommended: the minimal fix, the wipe, a client-only fix. His pick stands.
  In the next call, record it in the project docs, in his option's words and
  with the recorded time.

## 2. Back up every side

Server: back up into `<stack>/backups/<UTC>-before-wipe/` (root, `umask 077`,
mode 700):

- `docker exec <db> pg_dump -U <user> -d <db> -Fc > <dir>/app.dump`
- `tar -C /var/lib/docker/volumes/<volume>/_data -czf <dir>/data.tar.gz .`
  (config, signing keys, media)
- The compose file, the env file and the proxy's config. `cp -a` keeps each
  source's mode, so `chmod 600` every copy that can hold a secret (the env
  file, a compose file with inline values).
- `rollback.sh` and a README: what this is, how to undo it, when to delete it.
- Verify the dump:
  `listing=$(docker exec -i <db> pg_restore -l < <dir>/app.dump)`, then
  `grep -q 'TABLE DATA public <core table> ' <<<"$listing"`. Capture the
  listing first: under pipefail, `pg_restore -l | grep -q` fails on a match
  (`bash-scripting`).

Clients: back up every machine whose files the rebuild changes:

- the env and config files, scheduled jobs and local stores, into a mode-700
  folder;
- a live SQLite store, copied with the online backup API, not `cp`. Python's
  `sqlite3` `src.backup(dst)` stays consistent while the app writes, while a
  `cp` of the main file misses pages still in the `-wal` file. Check the copy
  with `pragma integrity_check`.

## 3. Wipe reversibly

Write one script and run it with
`ssh <host> 'bash -s' -- <backup dir> < wipe.sh`:

1. Refuse to run without the verified backup, and refuse a second run (the
   renamed database already exists).
2. Stop only the app container (`docker stop <app>`); the database keeps
   running.
3. Keep the old data under a new name, then create an empty database. Run
   both from the maintenance database
   (`docker exec <db> psql -U <user> -d postgres -c '...'`): Postgres refuses
   to rename a database that has open connections, your own session
   included, which is also why the app stops first.
   `ALTER DATABASE <db> RENAME TO <db>_pre_wipe_<date>;`
   `CREATE DATABASE <db> WITH OWNER <user> ENCODING 'UTF8' LC_COLLATE 'C' LC_CTYPE 'C' TEMPLATE template0;`
   Use the collation the app requires (Synapse needs C). Rollback is a
   rename back.
4. Move the data directories (media, uploads) into the backup, and recreate
   them empty with the app's owner (`install -d -o <uid> -g <gid> -m 755`).
5. Change now the settings that are cheap only on an empty server (Matrix:
   encryption on by default, federation off). Edit the config with a script,
   then parse it back and assert the new values before starting.
6. Keep the identity that outlives the data: the server name and its signing
   key.
7. `docker start <app>` and wait on its healthcheck. Then probe from outside:
   the endpoints that should answer, and the ones the new settings should now
   refuse.

## 4. Rebuild accounts and clients

- Machine accounts: generate their passwords into a private mode-600 env
  file, and pass each one on stdin
  (`docker exec -i <app> <register tool> --password-file /dev/stdin`). Keep
  no admin token after setup.
- His account: he types the password at the tool's own prompt, inside a
  script he runs (`ssh -t <host> "docker exec -it <app> <register tool> ..."`).
  Retry when the confirmation is mistyped.
- A client the agent may not restart (Hermes's own gateway): finish every
  other step first. Then hand him one wrapper script for the stop, the
  switch, the start and the checks, with the logic in a helper you can test
  (`hermes-agent`, gateway lifecycle).
- On the client side, repoint every stored reference to a replaced id (a
  room, a channel): config lists, env keys, scheduled jobs (`hermes-agent`,
  Cron Jobs).

## 5. Close out

- Record the backup paths, the undo commands, what waits on him and his
  choices. They go in the project's chronology, TODO and current state, and
  in `planning/<SERVICE>_WIPE_AND_REBUILD_<date>.md`.
- Retention: the backups and the renamed database hold the data the wipe was
  meant to remove. Put a delete date (about a week out) in TODO, with the
  exact commands.

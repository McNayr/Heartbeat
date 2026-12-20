---
name: self-hosted-services
description: Use when self-hosting a Docker service. Pin, smoke, gate.
version: 0.2.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [self-hosting, docker, compose, tailscale, systemd, secrets]
    related_skills: [heartbeat]
---

# Self-Hosted Services

## When to Use

The operator asks to set up, run, update, move, or wipe and rebuild a
self-hosted service from an upstream template, repo, or published image with
Docker Compose (SRV07, a home node, or a VPS).

Related material in other skills:

- Inside a Heartbeat project, the project layout and gates come from the
  heartbeat skill's "Self-Hosted Service Projects" recipe:
  `skill_view(name='heartbeat', file_path='references/situational-playbooks.md')`.
- VPS edge routing (Pangolin/Traefik, DNS records, a Docker manager):
  [references/public-edge-route.md](references/public-edge-route.md).
- Worked example: `~/Projects/relay` (`server/compose.yaml`,
  `scripts/relay.sh` with `selftest`, `server/systemd/`).

## Standing Rules

- Logins, admin consoles, registrations, invites, and payments are operator
  steps, and Hermes never signs in for the operator. Shrink each to one click
  or one paste:
  - Prefer a join that needs no secret (a login link opened on their desktop
    with `xdg-open`; `references/tailscale-service-node.md`) over asking them
    to create and paste a key.
  - Put non-secret values they must enter on the clipboard
    (`printf %s "$v" | timeout 10 wl-copy`).
  - When a secret is unavoidable, Hermes creates the git-ignored env file
    (mode 600) from a tracked `.example`, and the operator enters the secret
    at a hidden prompt. Helper output reports it as set/unset only.
  - A machine secret nobody types (a token shared by the service and its
    clients): generate it on the host that runs the service
    (`umask 077; printf 'KEY=%s\n' "$(openssl rand -hex 32)" > .env`), never
    print it, and copy it to a client machine only into a mode-600 file with
    stdout redirected (`(umask 077; ssh <host> 'cat <dir>/.env' > <file>)`).
- A choice that matters only at the operator's own step (the name of his
  account, which device to enroll) is asked inside that step: the script he
  runs prompts for it, with a default taken from his conventions. An
  unanswered `clarify` then blocks nothing, and the answer lands where it is
  used.
- Private by default: host ports bind to `127.0.0.1`; clients reach the
  service over the tailnet or an existing VPN. Anything wider (0.0.0.0 or LAN
  ports, port forwards, public DNS, reverse proxies, Tailscale Funnel) is a
  separate approval.
- An approved public route for machine clients (TV or phone agents, Matrix
  clients, scripts) can't sit behind the SSO gate (Pangolin/Authentik),
  because those clients can't complete a browser login. Give it a direct
  edge route, and authenticate in the service itself with a bearer token
  kept in the git-ignored env file.
- Read-only checks never start anything. On a socket-activated Docker host
  (`docker.service` disabled, `docker.socket` enabled), any docker CLI call,
  even `docker ps`, starts the daemon and with it every container that has a
  restart policy. Status helpers and health checks therefore test
  `systemctl is-active docker.service` first and skip Docker queries while it
  is inactive.
- Pin the image by digest (`repo:tag@sha256:...`); an update is a runbook step
  with a backup first.
- The upstream template is a guide, not truth: the published image's
  entrypoint and the server's own config validation decide, because template
  docs lag releases.
- Report which bar you reached: running (healthy, restart count 0, exposure
  checked) or works (a real client round-trip).

## Procedure

1. Read upstream in scratch: `git clone --depth 1 <template>
   "$TMPDIR/<name>-probe"`, then the README, the example config, and the guide
   matching the chosen host, storage, and network. For behavior the docs leave
   open, read the server source without cloning:
   `gh api 'repos/<o>/<r>/git/trees/HEAD?recursive=1' --jq '.tree[].path' | grep -i <term>`,
   then `gh api repos/<o>/<r>/contents/<path> --jq .content | base64 -d`.
   Static docs pages read fast with stdlib `urllib` plus a tag strip in
   `execute_code`; keep the `href`s for the next hop.
2. Check the host: `docker info`, `docker compose version`, `docker` group
   membership, free disk, `ss -ltn` for the ports, the private-network client
   (`tailscale status`), and `systemctl is-enabled docker.service
   docker.socket`. Socket-activated Docker does not start at boot, so a
   restart policy alone leaves the service down after a reboot (step 8).
   On a shared host such as the VPS, also read memory headroom (`free -m`),
   the existing networks and stacks, and the newest stack's layout, edge
   route, and backup naming, and copy those conventions rather than
   inventing new ones. For an approved public route, run
   `dig +short <random-label>.<domain>`: an empty answer means there is no
   wildcard record, so the service needs its own DNS record, a separate
   change with a zone backup first.
3. Settle host, storage, network, and approval to install now with the
   operator in one `clarify` call; record the answers as the design approval.
4. Pull and inspect:
   `docker image inspect <img> | python3 -c 'import json,sys; c=json.load(sys.stdin)[0]["Config"]; print({k: c.get(k) for k in ("User","WorkingDir","Entrypoint","Cmd","Env","ExposedPorts","Healthcheck")})'`
   (Go `--format` templates abort on keys the image lacks). Then
   `docker run --rm --entrypoint sh <img> -c 'cat <entrypoint>; for t in curl wget tar bash; do command -v $t; done; <binary> --help'`:
   the published entrypoint can honor env vars the repo's main branch does
   not, and missing curl/wget decides the healthcheck.
5. Smoke-test in a throwaway container with its own name, its own localhost
   port, a throwaway named volume, and the tracked config mounted read-only:
   config validate/show (prove env overrides), the health endpoint, and
   requests without a token rejected (401; a bogus token may get 403).
   Probe auth with a well-formed request: the endpoint's content type and a
   minimal body, such as `-H 'Content-Type: application/json' -d '{}'`. A
   bodyless POST can fail validation (415/400) before the auth layer runs,
   which proves nothing about auth. Then `docker rm -f` and
   `docker volume rm`. For an image built from a local Dockerfile, also run
   the project's tests inside it before `up`:
   `docker run --rm --network none -v <src>:/w:ro -w /w <image> <test command>`.
   That proves the image's runtime version and dependencies; `--network none`
   keeps the tests off the network while loopback still works.
6. Deploy (layout below): `docker compose up -d --wait`, then
   `docker inspect -f '{{.State.Status}} restarts={{.RestartCount}}' <c>` and
   `docker logs <c>`. A crash loop surfaces in `up --wait` only as
   "unhealthy". When the server demands a value the template calls optional
   (such as its public URL before the private network exists), start with a
   localhost placeholder that a helper command replaces later.
   After any rebuild, compare `docker inspect <c> --format '{{.Image}}'` with
   the built image's ID, and recreate the container when they differ. A
   rebuild can change the ID even with identical code (pinning the base
   digest does), and a running container keeps its old image.
   The Hermes terminal refuses `docker compose up` (even `-d`) as a
   "long-lived server/watch process"; to apply changed compose config, recreate
   WITHOUT it -- `docker compose create --no-build <svc>` then
   `docker start <container>` -- or run the `up --wait` under
   `terminal(background=true)` to keep readiness waiting. `failed to bind host
   port ...: address already in use` is a runtime clash, not a build failure
   (the image built): find the owner with `ss -ltnp | grep ':<port>'` then
   `ps -p <pid> -o args=` before acting, and if it is a service you keep (on
   this host `:8787` is the Heartbeat Console), remap THIS service's host side
   (`"${PORT:-<new>}:<container-port>"`, container port unchanged -- an embedded
   same-origin UI makes a host remap transparent) with a compose backup first.
   Read an unknown project dir from the container labels: `docker inspect <c>
   --format '{{index .Config.Labels "com.docker.compose.project.working_dir"}}'`.
7. Exposure: `ss -ltn | grep ':<port>\b'` lists `127.0.0.1` only. For an
   approved public route, follow `references/public-edge-route.md`: the DNS
   record, the proxy entry, the certificate, the auth probe, a regression
   check of the existing hosts with rollback, and a long-lived connection
   soak.
8. Autostart on socket-activated hosts: install
   `templates/compose-up.user.service` with the commands in its header and
   record the undo. Enabling `docker.service` system-wide is a separate
   approval.
9. Hand the operator a numbered runbook for the account steps, with the
   expected output of each.
   - When a step waits on the operator (a login click), start the waiting
     helper with `terminal(background=true, notify=true)`, so it finishes
     the rest by itself: join, URL, restart, HTTPS check.
   - Spend the wait on docs and commits instead of polling.
   - When the completion arrives, re-verify independently before reporting
     the next operator step: `status`, health over the private network, and
     the auth probe from step 5.

## Layout

- `server/compose.yaml` from `templates/compose.yaml`: pinned image,
  `env_file: ./auth.env`, named volumes with an explicit `name:` (a
  root-in-container bind mount leaves root-owned files in the project tree), a
  `127.0.0.1` port only, and a healthcheck with `start_interval` so
  `up --wait` returns fast. The template's bash `/dev/tcp` check works in
  images without curl or wget.
- Tracked server config holds no secrets; secrets and private URLs come from
  the env file.
- `server/auth.env.example` -> `server/auth.env` (git-ignored, mode 600).
  Compose refuses to start when an `env_file` is missing, so the helper's
  `up` creates it from the example.
- `scripts/<svc>.sh`: `status` (read-only: health, restart count, digest
  matches the pin, private-network state, data size), `connect [--open]
  [--key]` for the first private-network join (a login link by default, or
  an auth key at a hidden prompt with `--key`), `login`, `set-key`
  (`references/tailscale-service-node.md`), `up`, `stop`,
  `restart`, `logs`, `backup` (stop -> tar the volume from a throwaway
  container -> `chown` the archive to the host uid -> start), and `selftest`
  on synthetic fixtures that also plants a fake secret and asserts `status`
  never prints it.
- `.gitignore`: the env file, `backups/`, `captures/`, logs. Before the first
  commit, run `git check-ignore -v server/auth.env`. Before every commit,
  scan the staged diff and the tracked tree for secrets and private names:
  `git grep -nE '[a-z0-9-]+\.ts\.net|tskey-auth-[A-Za-z0-9]{6,}|login\.tailscale\.com/a/[A-Za-z0-9]+' | grep -v '<tailnet>'`.
  That covers the tailnet name, auth keys, and login links; docs write
  `<tailnet>` instead, and `scripts/<svc>.sh url` prints the real address.

## Private Network

Per-service Tailscale nodes (login-link or auth-key join, auth once,
userspace networking, `tailscale serve` HTTPS, persisted state, URL taken
from the node, key expiry, sharing with outsiders):
`references/tailscale-service-node.md`.

## Updates

Back up, `docker pull <repo>:<tag>`, read the new digest with
`docker image inspect <repo>:<tag> --format '{{index .RepoDigests 0}}'`, pin
it, `up`, then check `status` and the logs for data-migration notices. Keep
the old digest in the commit message for rollback.

## Reset or wipe

When the operator wants a service wiped and started fresh, follow
`references/reset-and-wipe.md`. Always:

- Recheck his symptom read-only first and offer the smallest fix beside the
  wipe; his pick stands.
- Back up the server and every client side before any change.
- Rename the database instead of dropping it, so rollback is a rename back.
- Put a delete date on the backups: they hold exactly what the wipe was
  meant to remove.

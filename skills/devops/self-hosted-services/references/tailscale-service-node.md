# Tailscale Service Nodes

Give a self-hosted service its own tailnet node instead of serving it from
the host's node. Node sharing with people outside the tailnet then exposes
only that service; sharing the host would also expose every other listener on
it, such as containers bound to 0.0.0.0. The node identity lives in a volume,
so the service can move hosts and keep its URL.

## Recipe (images that bundle tailscaled)

First check the image entrypoint for `TAILSCALE_*` handling:
`docker run --rm --entrypoint sh <img> -c 'cat <entrypoint>'`.

- Check the tailnet from the host first; no console is needed. `tailscale
  status --json` -> `CurrentTailnet.MagicDNSEnabled`, plus the top-level
  `CertDomains`, which is non-empty when HTTPS certificates are on. `Self`
  has no `CertDomains` field, so checking there reads as "off".
- Userspace networking (`tailscaled --tun=userspace-networking`): no
  `/dev/net/tun` and no `NET_ADMIN`.
- Persist `/var/lib/tailscale` in a named volume. Without it every restart
  re-registers the node, and duplicates appear as `<name>-1`. Judge "this
  node has logged in" by `tailscaled.state` alone: tailscaled also leaves
  `tailscaled.log*` files in the state dir after a login that never
  finished.
- `tailscale serve --bg localhost:<port>` publishes
  `https://<node>.<tailnet>.ts.net` on 443 with a real certificate. The
  first HTTPS request waits for certificate issuance, and the node name then
  appears in public Certificate Transparency logs (the content does not).

## First join: login link (default)

Use this when the operator is at a desktop browser. No secret is created,
stored, or typed anywhere.

1. In a throwaway container that shares the state volume, start tailscaled
   with `--state=<vol>/login/tailscaled.state`. Run `tailscale up
   --hostname=<name> --timeout=<N>s` without `--auth-key`. It prints
   `https://login.tailscale.com/a/<id>`, sometimes twice; take the last
   match from `docker logs`.
2. Open the link on the operator's desktop with `xdg-open`: their default
   browser is the one signed in to Tailscale. The Connect click adds a device
   to their tailnet, so it is theirs. Never sign in from the agent's browser.
3. On success, stop tailscaled, move the staged `tailscaled.state` into the
   volume root, and delete the stage. On timeout, delete the stage. The
   service container keeps serving locally meanwhile and never boots on
   half-made state.
4. `docker wait` the login container for its exit code. Then recreate the
   service container with `up --force-recreate` (nothing in its config
   changed, so a plain `up` keeps the old container) so that it starts on
   the saved state.

A dry run proves the plumbing without adding a device: with a throwaway
volume and a 15 s timeout, it must print a link, time out, and leave no
`tailscaled.state`. Worked example: `~/Projects/relay`
(`server/boot.sh --login`, `scripts/relay.sh connect --open`).

## First join: auth key (headless)

- Admin console -> Settings -> Keys -> Generate auth key, with Reusable off,
  Ephemeral off, and Pre-approved on.
- The operator enters the key at a hidden prompt (`read -rsp`) of a helper
  subcommand (`set-key`). It checks the `tskey-auth-` prefix, writes the env
  file with mode 600, and hands the value to the writer through the
  environment, not argv (argv shows up in `ps`).

## Auth once

If the entrypoint runs `tailscale up --auth-key` on every start, wrap it.
Tailscale tries a given key even when the node is logged in, and a spent or
expired key then logs the node out ("invalid key: API key does not exist").
Persisted state does not help. The wrapper:

1. starts tailscaled;
2. reads `BackendState` from `tailscale status --json` (sed works where the
   image has no jq or python);
3. passes the key only on `NeedsLogin`, and otherwise runs `tailscale up
   --hostname=<name> --timeout=120s` without it, so a lost login fails fast
   instead of waiting on an interactive URL;
4. runs `serve --bg`, unsets the key variable, and execs the image's own
   entrypoint.

Test the first-login path with a fake key and a throwaway state volume: it
must exit with "invalid key" within seconds. A restart on saved state must
log that the node is already logged in and reconnects without the key.

## After the join

- Take the URL from the node, not by hand: `docker exec <c> tailscale status
  --json` -> `.Self.DNSName` minus the trailing dot (it is `<name>-1` when
  the name was taken). Servers that check token audience need exactly this
  URL; the helper writes it into the env file and recreates the container.
- Key expiry: the node belongs to the operator's user (it is not tagged), so
  its key expires, after 180 days by default. The host's `tailscale status
  --json` shows the date on the node's Peer entry (`KeyExpiry`, `Expired`).
  Ask the operator to disable it: admin -> Machines -> the node -> Disable
  key expiry.
- Clients on the same host reach the MagicDNS name only while the host itself
  is logged into the tailnet (`tailscale status`).
- Outsiders: share the node from the admin console; they join with their own
  Tailscale account. With custom ACLs, allow the clients to reach the node on
  443. Invites are operator actions.

## Status Checks

- `docker exec <c> tailscale status --json`: `BackendState` is `Running` and
  `.Self.Online` is true.
- `docker exec <c> tailscale serve status` names the proxied
  `localhost:<port>`.
- From a tailnet client: `curl -sS -o /dev/null -w '%{http_code}
  tls=%{ssl_verify_result}' https://<node>.<tailnet>.ts.net/<health-path>`
  should give 200 with tls 0. Add the well-formed auth probe from the
  skill's smoke-test step.
- `tailscale ping <node>` from the host shows the path (direct or DERP).
- Host-side checks ride the Docker bridge, so they can pass while the node
  is offline to the tailnet. `curl` of the ts.net URL and `tailscale ping`
  from the host both go straight to the container's bridge address, and
  they succeeded while the coordination server listed the node offline
  (container health: "Unable to connect to the Tailscale coordination
  server"; log: "map response long-poll timed out"). Gate "reachable for
  others" on `.Self.Online` from inside the container, or test from a remote
  peer. Seen once, after the host's network changed (wired link down, Wi-Fi
  up). The node recovered on its own within about 20 minutes. A container
  stop and start reconnects within about 10 s; that was seen only after the
  node had already recovered, so it is not yet proven to clear the stall.
- Key expiry disabled shows as no `KeyExpiry` field, both in the container's
  `.Self` and on the host's Peer entry.
- A disk-level backup (tar of the data volume) needs the server stopped for
  consistency. Run it at a quiet hour, and put the stop and start inside the
  helper so that the container always comes back.
- Expected noise in userspace mode: "TPM: error opening /dev/tpmrm0",
  "tstun: error initializing tun dev stats polling", and a "warming-up"
  health line while it starts.

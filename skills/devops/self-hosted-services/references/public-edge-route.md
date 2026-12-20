# Public Edge Route For A Self-Hosted Service

Use when an approved service needs its own public hostname behind an
existing reverse proxy (Traefik, Caddy, nginx), typically for machine clients
that can't pass an SSO gate. Every step names its check. Stop and roll back
at the first failed check.

## Order

1. Baseline before any change. Record the HTTP status of every host the proxy
   serves, plus one path-specific route, as one string:
   `for h in <hosts>; do printf '%s=%s ' $h "$(curl -s -o /dev/null -w '%{http_code}' --max-time 12 https://$h.<domain>/)"; done`.
   Keep it for the comparison in step 5.
2. DNS: add one new record.
   - Read the zone first, and stop if the name exists.
   - Take the target address from an existing record that already points at
     the host, not from memory.
   - If the provider offers validation, validate first. Write without
     overwrite: some DNS APIs replace every record with
     that name and type by default: validate first, then write with the
     API's overwrite option set to false explicitly.
   - Read the record back, then resolve it locally (`getent hosts <host>`).
   - Read the API token inside the script and never echo it.
3. Service: start it on the proxy's network under an alias, with no host
   ports. Check its health from the proxy's side
   (`docker exec <proxy> wget -qO- -T 5 http://<alias>:<port>/healthz`)
   before anything routes to it.
4. Proxy entry:
   - Back up the config file as `<file>.bak-<name>-<UTC>`.
   - Insert with a script that writes only when each anchor occurs exactly
     once, the new names are absent, the result parses, and the parsed config
     minus the new entries equals the parsed original. That catches
     indentation slips that would silently re-parent another service's
     routes.
   - Write in place (`open(path, 'r+')`, write, truncate), so a watcher on
     the file's inode still fires.
   - Mirror an existing route's shape: an http-to-https redirect router plus
     a TLS router with the cert resolver, with access logs off for a private
     service.
   - Abuse limit: a `rateLimit` middleware (keyed per client IP by default)
     referenced only by the service's TLS router. Add it with the same
     scripted insert and parsed-equality check, under its own backup, so it
     can be removed alone.
5. Verify, then compare:
   - Health over HTTPS, polled, because the first certificate can take about
     10 s.
   - Issuer and expiry:
     `echo | openssl s_client -connect <host>:443 -servername <host> 2>/dev/null | openssl x509 -noout -issuer -enddate`.
   - The auth probe: a wrong token gets 401. For a WebSocket endpoint, send
     the upgrade with `curl --http1.1` plus the `Connection: Upgrade`,
     `Upgrade: websocket`, `Sec-WebSocket-Version: 13`, and
     `Sec-WebSocket-Key` headers. HTTP/2 drops the upgrade.
   - The http-to-https redirect, and the proxy's error log since the change.
   - Re-run the step 1 loop. On any difference, re-check once (one flaky host
     is not a regression), then restore the backup at once and report.
6. Long-lived connections (WebSocket, SSE, long-poll): soak at least 6
   minutes through the public route with real clients, and count reconnects;
   each client should keep one connection. Proxies can cut upgraded
   connections on read or idle timeouts that a short test never reaches.
   Keep the soak as a tracked script in the project (such as
   `deploy/soak.py`, named in the runbook's check step) and re-run it after
   every redeploy; a scratch copy goes stale. Its fixtures must pass the
   server's current input validation: a soak that fails at session start
   while the service log shows malformed-message closes has stale
   fixtures, not a broken route.
7. Record each change with its undo in the project's and the host's
   chronology: delete the DNS record, restore the proxy backup,
   `docker compose down`, and remove the image and the directory.

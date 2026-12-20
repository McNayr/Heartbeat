---
name: ssh-remote-access
description: Use when SSH/RDP/VPN access fails. Network, then auth.
version: 0.2.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [ssh, rdp, remote-access, zerotier, tailscale, vpn, keys, vps, cloud-gpu, troubleshooting]
    related_skills: [local-system-resources]
---

# Remote Access: Reachability, then SSH Keys

## When to Use

When SSH, RDP or VNC to a remote box (VPS, rented cloud GPU, a PC on a
ZeroTier or Tailscale network) fails or needs setting up, or this host must
join an overlay network first. Especially before driving the box from an
automation shell, or before handing someone steps to run on the far end.

## Core rules

- Work the layers in order (Reachability below): a key or password fix is moot
  while the port is filtered, and a port fix is moot while the node is not
  authorized on the overlay.
- After a one-off task on someone else's overlay network, offer to leave it
  and ask whether its service should stay enabled at boot: membership exposes
  this laptop to that network, and that network's shares to this laptop.

## SSH: keys before passphrases

Before touching ssh-agent, passphrases, or key decryption, VERIFY the box
actually authorizes a key you hold. A perfectly unlocked key still fails if its
public half isn't in the box's `authorized_keys`; chasing the passphrase first
wastes the most time.

## Reachability (any protocol)

0. Know the target. When the user names only a person or a network, scan for
   hosts (`references/overlay-networks.md`, "Find the target"), list each by
   what the scan proves (IP, PC name, node ID), and ask which one is the
   target. Never assign roles (whose PC, which is the boss's laptop) from
   hostnames or a shared public IP: a guessed role goes into the reply and the
   docs, and has to be retracted there when it is wrong.
1. Overlay up and authorized: `zerotier-cli listnetworks` reads `OK` with an
   assigned IP (`ACCESS_DENIED`: the network's admin has not approved this
   node yet); `tailscale status` for Tailscale. ZeroTier setup on this host:
   `references/overlay-networks.md`.
2. Host alive: `ping -c 4 <ip>`. On ZeroTier, the member's `zerotier-cli
   peers` line also shows latency and whether the link is `DIRECT` or `RELAY`.
3. Port state, no root needed: `nmap -n -Pn -sT -p <ports> <ip>` (or
   `nc -zv -w 3 <ip> <port>`: refused = closed, timeout = filtered).
   - `open`: the path is fine; go to the service and auth layer (SSH: the key
     procedure below).
   - `closed`: the host answers, but nothing listens on that port.
   - `filtered`: a firewall drops it. If other ports on the same host answer
     (RPC and SMB, 135/139/445, on Windows), the network is proven fine and
     the fix is on the target: hand it to someone at that machine, then
     re-probe.
4. Windows as the Remote Desktop target (edition, the Remote Desktop setting,
   a firewall rule scoped to the overlay subnet, the re-probe):
   `references/overlay-networks.md`.

## SSH key procedure

1. Connect and read the REAL failure (verbose, non-interactive):
   `ssh -v -o BatchMode=yes -o StrictHostKeyChecking=accept-new -i <key> <user>@<host> true 2>&1 | grep -Ei 'Offering|Server accepts key|Permission denied|Authentications that can continue'`
   - `Server accepts key` after the offer → the box authorizes this pubkey; auth
     will succeed once you can sign (may just need the passphrase/agent). This is
     the authoritative signal: if it appears, the pubkey IS authorized even when a
     `Permission denied` line follows it.
   - `Server accepts key` AND THEN `Permission denied (publickey,…)` under
     `BatchMode=yes` → authorized but ssh could not SIGN: the private key is
     passphrase-encrypted and no agent holds it. A signing problem, not an
     authorization one — go straight to step 5; do not touch `authorized_keys`.
     Confirm with `ssh-keygen -y -f <key> </dev/null` (errors = encrypted) and
     `ssh-add -l` (no agent / no identities).
   - `Permission denied` with NO preceding `Server accepts key` → the pubkey is
     NOT in that user's `authorized_keys`.
   - `BatchMode=yes` stops it hanging on a password/passphrase prompt in automation.

2. If rejected, probe WHICH username (if any) authorizes the key before anything
   else — cloud images use different default users (root, ubuntu, debian, admin,
   ec2-user, cloud):
   `for u in root ubuntu debian admin ec2-user cloud; do echo "== $u =="; ssh -v -o BatchMode=yes -i <key> $u@<host> true 2>&1 | grep -E 'Server accepts key|Permission denied'; done`
   - None accept → the key isn't on the box at all. Stop; install one out-of-band
     (step 4).

3. Identify which local private key pairs with a known public key:
   - Fingerprint (works even on an encrypted key — the fingerprint is the public
     part): `ssh-keygen -lf <privkey>`
   - Derive the pubkey from a privkey: `ssh-keygen -y -f <privkey> </dev/null` —
     if this ERRORS asking for a passphrase, the key is passphrase-encrypted
     (a useful signal by itself).
   - Equal fingerprints between a local private key and the target public key =
     that's the pair.

4. Install a key out-of-band when the provider didn't. Cloud GPU/VPS deploys
   frequently DO NOT inject the SSH key you selected at create time. Use the
   provider's BROWSER CONSOLE (web terminal — logs into the box without SSH) to
   append a key you control:
   `mkdir -p ~/.ssh && chmod 700 ~/.ssh && echo '<pubkey-you-hold-the-private-half-of>' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys`
   - Install a PASSPHRASE-LESS key you control, so automation uses it with no agent.
   - It MUST run in the in-browser console (inside the box), not on your laptop —
     pasting it into a local shell only edits your own machine and changes nothing
     on the box.

5. If a key IS authorized but passphrase-encrypted and you drive SSH from a
   non-interactive shell (can't type the passphrase): have the human load it into
   a dedicated agent at a known socket, then point SSH at that socket.
   - Start the agent: `ssh-agent -a /abs/path/agent.sock`
   - Human adds it interactively: `SSH_AUTH_SOCK=/abs/path/agent.sock ssh-add <key>`
     (types passphrase once; verify with `SSH_AUTH_SOCK=... ssh-add -l`)
   - Use it: `SSH_AUTH_SOCK=/abs/path/agent.sock ssh <user>@<host>`
   - Kill the agent when done so the unlocked key doesn't linger.

## Pitfalls

- `ssh-keygen` with a RELATIVE filename saves the key in the current directory;
  if that's a git repo, the private key is one `git add .` from leaking. Move it
  to `~/.ssh` (`chmod 600` private, `644` public) and `git rm --cached` any copy
  that was staged.
- Never paste a private key or its passphrase into chat — it can persist in
  history, notifications, or backups. Put the file on disk and reference it by
  path, or load it into an agent (same rule as API keys).
- A provider panel that DISPLAYS an SSH key doesn't prove the box has it. Confirm
  with the acceptance probe (step 1); injection silently fails on many GPU and
  specialty images.

# Overlay networks: joining one, and reaching a member

Depth for SKILL.md's Reachability steps. SRV07's Tailscale specifics (a stuck
control connection, which package to run) are in the heartbeat skill's
`references/srv07-local-patterns.md`.

## ZeroTier on this host (Arch/Omarchy)

- The client is the `zerotier-one` package (extra): a daemon plus
  `zerotier-cli`. ZeroTier ships no Linux GUI, and `zerotier-one-full`
  conflicts with `zerotier-one` instead of adding one, so one package is
  enough.
- Arch installs services disabled. After an install nothing runs and no `zt*`
  interface exists, which is what "I can't see my ZeroTier" usually means:
  check `systemctl is-enabled zerotier-one` and `systemctl is-active
  zerotier-one`.
- Setup is one operator sudo step (his password goes in a floating terminal,
  never in chat: heartbeat `srv07-local-patterns.md`, "Handing the operator a
  sudo step"). One logged script does all of it:
  1. enable and start the `zerotier-one` unit (undo: disable and stop it);
  2. copy the daemon's root-only token file
     (`/var/lib/zerotier-one/authtoken.secret`) to `~/.zeroTierOneAuthToken`,
     owned by the user with mode 600, so every later `zerotier-cli` call runs
     without sudo;
  3. `zerotier-cli join <16-hex network id>`.

  Worked example: `~/Projects/SRV07/scripts/srv07-zerotier-join`
  (prompts for the network ID, logs to `logs/zerotier/<ts>-join.log`).
- A private network reads `ACCESS_DENIED` in `zerotier-cli listnetworks`
  until its admin approves the node in the controller (my.zerotier.com).
  Give them the node ID from `zerotier-cli info`, then poll `listnetworks`.
  Joined, the network's line ends `OK PRIVATE zt<xxxx> <ip>/<prefix>`, and
  `ip route` has the subnet on that interface.
- Done with the network: `zerotier-cli leave <network id>`; disabling the unit
  stops the daemon starting at boot.

## Find the target

- Sweep the subnet with ping from a small script (`ping -c1 -W1` per address,
  run concurrently), then read `ip neigh show dev <zt interface>`: a PC that
  drops ping still answers ARP, so it shows there as REACHABLE or STALE.
  Unprivileged `nmap -sn` probes only TCP 80 and 443, so it reports a Windows
  PC whose firewall drops those as down; port scans take `-Pn` for the same
  reason.
- Windows PCs answer a NetBIOS node-status query on UDP 137 with their PC name
  and workgroup (a plain UDP socket, no root needed).
- Then list the hosts as found and ask which is the target (SKILL.md, step 0).

## Windows as the Remote Desktop target

`filtered` on 3389 while 135/139/445 answer means the overlay works and
Windows is not letting Remote Desktop in. Any of the checks below can be the
cause, and only someone at that PC can make them: in person, or through a
remote-support app already running there. Hand over the list, then re-probe
from here.

1. Edition: Settings > System > About. Home cannot host Remote Desktop; use a
   remote-support app instead (RunDesk, Chrome Remote Desktop).
2. Settings > System > Remote Desktop: on. Set sleep to never while the PC has
   to stay reachable.
3. A firewall rule scoped to the overlay subnet, never the whole internet
   (admin PowerShell):
   `New-NetFirewallRule -DisplayName "Remote Desktop over ZeroTier" -Direction Inbound -Protocol TCP -LocalPort 3389 -RemoteAddress <subnet>/<prefix> -Action Allow`
4. Connect to the PC's overlay IP and sign in with the Windows account's
   password: Remote Desktop does not take a Windows Hello PIN.

Re-probe: `nmap -n -Pn -sT -p 3389 --script rdp-ntlm-info <ip>` reads `open`
and prints the PC's name once Remote Desktop listens.

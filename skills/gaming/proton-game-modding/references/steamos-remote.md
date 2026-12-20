# SteamOS over SSH: setup, updates and maintenance

Use when setting up or maintaining a Steam Deck remotely: OpenSSH on the LAN
for first access, Tailscale SSH after that. Tested Deck scripts live in
`~/Projects/juniper/scripts/adhoc/` (`deck_*.sh`). They belong
to the Juniper lane: run them from there, never edit them for another Deck.

## First access

1. The owner, at the Deck in Desktop Mode, opens Konsole and runs
   `sudo systemctl start sshd`. SteamOS ships without a password for `deck`
   and sudo cannot work until one exists, so if none was ever set he runs
   `passwd` first. Start sshd, do not enable it: OpenSSH is off again after
   the next restart, and Tailscale SSH covers remote access from then on.
2. Find the Deck: `avahi-resolve -4 -n steamdeck.local` (every Deck is named
   `steamdeck`), then `timeout 3 bash -c '</dev/tcp/<ip>/22' && echo open`.
   A Deck that is asleep or in Game Mode may not answer; ask for Desktop
   Mode.
3. Give each device its own passphrase-less key. The agent's shell cannot
   answer a passphrase prompt, and the laptop's main key may have one
   (`ssh-keygen -y -P '' -f ~/.ssh/id_ed25519 >/dev/null` fails when it
   does). A per-device key is also revoked with a one-line edit of that
   Deck's `~/.ssh/authorized_keys`.
   ```bash
   K=~/.ssh/id_<device>
   ssh-keygen -q -t ed25519 -N '' -C '<laptop>-><device>' -f "$K"
   SSHPASS="$DECK_PW" sshpass -e ssh-copy-id -i "$K.pub" -o PubkeyAuthentication=no -o StrictHostKeyChecking=accept-new deck@<ip>
   S="ssh -i $K -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=10 deck@<ip>"
   $S 'hostname; whoami'    # key-only login works
   ```
4. The owner's sudo password, when he hands it over and asks the agent to
   do the setup: set it once, `export DECK_PW='<value>'` in its own terminal
   call (exports persist between calls), and use only the variable after
   that. Feed it through the environment or stdin, which keeps it off the
   process lists on both machines: `SSHPASS="$DECK_PW" sshpass -e ...` and
   `printf '%s\n' "$DECK_PW" | $S 'sudo -S -p "" <cmd>'`. A command that
   reads the password from stdin cannot also read a script from it. Never
   write the password into files, docs, checkpoints or logs; `unset DECK_PW`
   when done, and remind the owner to change it with `passwd`.
5. Run local scripts on the Deck without copying them:
   `$S 'bash -s' < <script>`. Write their output into the current project,
   never into the repo of the lane whose scripts you borrow: a new file there
   shows up in that lane's `git status` and commits.

## Tailscale that survives SteamOS updates

1. Install with Tailscale's Deck script:
   `$S 'git clone -q --depth 1 https://github.com/tailscale-dev/deck-tailscale ~/deck-tailscale'`,
   then `printf '%s\n' "$DECK_PW" | $S 'cd ~/deck-tailscale && sudo -S -p "" bash tailscale.sh'`.
   It puts static binaries in `/opt/tailscale` (an offload bind mount, see
   below), the `tailscaled` unit under `/etc/systemd/system`, and lists its
   `/etc` files in `/etc/atomic-update.conf.d/tailscale.conf` so OS updates
   keep them. Check `systemctl is-enabled tailscaled`,
   `systemctl is-active tailscaled` and `/opt/tailscale/tailscale version`.
   Over SSH, call the binary by its full path.
2. Log in:
   `printf '%s\n' "$DECK_PW" | $S 'timeout 20 sudo -S -p "" /opt/tailscale/tailscale up --operator=deck --ssh --hostname=<owner>-deck'`.
   `up` waits until the login is approved, so `timeout` returns the login
   URL it printed; give that URL to the owner. `--operator=deck` lets `deck`
   run `tailscale` without sudo, and `--ssh` turns on Tailscale SSH where
   the tailnet policy allows it. Give every Deck its own `--hostname`: all
   Decks are `steamdeck`, and a second one joins as `steamdeck-1`.
3. After the owner approves, `$S '/opt/tailscale/tailscale status'` lists
   the tailnet; still `Logged out.` means rerun step 2 for a fresh URL. Ask
   the owner to approve the device in the admin console if the tailnet
   requires it, and to disable key expiry for it, or it drops off when the
   key expires (180 days by default).

## Setting up a Deck for modded play

Order; verify each step before the next.

1. Inventory: `$S 'bash -s' < deck_inventory.sh > <current project>/<device>-inventory-<stamp>.txt`
   (SteamOS build, free space, libraries, Proton, existing mods).
2. Back up saves and Proton settings: `deck_backup.sh` (on the Deck, under
   `~/vortex-setup/backups/<stamp>`).
3. protontricks as a user Flatpak, which needs no root and so works over
   SSH: `flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo`,
   then `flatpak install --user -y --noninteractive flathub com.github.Matoking.protontricks`.
4. Prefix: `deck_prefix_setup.sh` (loader DLL overrides, `d3dcompiler_47`).
   It does not install `vcrun2022`, because Jim's prefix already had it. Check
   the runtime version: copy `pfx/drive_c/windows/system32/msvcp140.dll` to
   the laptop and run `strings -el <file> | grep -A1 -x FileVersion`. Below
   14.40, CET 1.38 and RED4ext 1.31 crash inside `MSVCP140.dll` at startup
   (a 2020-era prefix had 14.28). Fix:
   `flatpak run com.github.Matoking.protontricks <appid> -q --force vcrun2022`,
   with `DISPLAY`, `WAYLAND_DISPLAY` and `XAUTHORITY` exported from
   `systemctl --user show-environment`. Without `XAUTHORITY`, Wine has no
   display (`nodrv_CreateWindow`); `vc_redist.x86.exe` then returns 130,
   and winetricks aborts before the 64-bit runtime.
5. Vortex from the public release, then .NET 9 with `deck_dotnet_runtime.sh`:
   `vortex-native-linux.md`, "Prebuilt packages for other Linux users".
6. The patched game extension, copied before Vortex first starts:
   `vortex-native-linux.md`, "Windows-centric game extensions".
7. Collection archives: rsync them (`--include` each archive extension,
   `--exclude='*'`) into a staging folder on the Deck, not the Vortex
   downloads folder, then check every file against the source:
   ```bash
   (cd <src> && find . -maxdepth 1 -type f \( -iname '*.zip' -o -iname '*.7z' -o -iname '*.rar' \) -printf '%f\0' | xargs -0 md5sum) > "$TMPDIR/archives.md5"
   $S 'cd <staging> && md5sum -c --quiet && echo all match' < "$TMPDIR/archives.md5"; rm -f "$TMPDIR/archives.md5"
   ```
   Several GB over Wi-Fi takes minutes: run the copy as a tracked background
   job (SKILL.md, "Working with the user live") and carry on meanwhile.
8. Start Vortex in the Deck's desktop session with `deck_vortex_start.sh`.
   `vortex.log` should show the `Vortex Version` line, 0 `[ERROR]` lines and
   `found game`.
9. The owner opens the Tailscale login link (any device), then at the Deck
   clicks "Log in" in Vortex (Nexus) and Manages the game.
10. Import the archives with `deck_import_downloads.sh`, install the
    collection, deploy, and compare `vortex.deployment.json` with the
    reference machine (`vortex-native-linux.md`, "Collections on a free
    Nexus account"). Then the owner test-launches from Steam.

## Privileged updates need the desktop session

- polkit counts an SSH login as "any" session, not the active local one, so it
  refuses:
  - `atomupd-manager check` and `update`, which `steamos-update` wraps, with
    "User is not allowed to execute this method";
  - system Flatpak updates, with "Flatpak system operation Deploy not allowed
    for user".
- Run them as the desktop user's own job instead, no sudo password needed:
  `XDG_RUNTIME_DIR=/run/user/$(id -u) systemd-run --user --wait --pipe --collect --quiet -- <cmd>`.
  polkit maps processes of the user manager to the user's display session.
  While that session is active at the Deck (Desktop or Game Mode), these
  actions need no password, just as when Discover or Steam runs them.
  - `atomupd-manager check` prints "No update available" or the update.
    `steamos-update check` exits 0 (an update is available; it prints the
    build ID), 7 (no update) or 1 (failure, AccessDenied included).
  - `flatpak update --system -y --noninteractive`.
- Reads need no privileges. List pending app updates with
  `flatpak remote-ls --system --updates --columns=application,version,download-size`
  (there is no `installation` column).

## What else to check

- BIOS: compare `/sys/class/dmi/id/bios_version` with the images in
  `/usr/share/jupiter_bios/` (F7A is the LCD model). SteamOS flashes a newer
  bundled image at boot.
- Steam client: it updates itself. The mtimes of
  `~/.local/share/Steam/package/steam_client_steamdeck_stable_*.installed` and
  `~/.local/share/Steam/logs/bootstrap_log.txt` show the last update.
- Games: `steamapps/appmanifest_<appid>.acf` gives `buildid`, `StateFlags`
  (4 means up to date) and `TargetBuildID`. For a modded co-op game, compare
  the build across machines before letting either update.
- What survives updates: `/opt`, `/usr/local`, `/var/lib/flatpak`, `/var/log`
  and the other offload paths are bind mounts from `/home/.steamos/offload/`
  (`findmnt /opt`), so anything installed there survives restarts and OS
  updates; `/etc` files survive an OS update when a file under
  `/etc/atomic-update.conf.d/` lists them. The Tailscale install above uses
  both.
- Leave the restart to someone at the Deck.

## When the modded launch fails on a Deck

- Check processes over SSH with a bracket pattern:
  `pgrep -f '[C]yberpunk2077\.exe'`. A plain `pgrep -f Cyberpunk2077` inside
  `ssh host '...'` matches the remote shell's own command line and reports
  a game that is not running.
- Long inline commands with nested quoting can trip the terminal tool's
  parser block. Put remote diagnostics in a script under `$TMPDIR` and run
  `ssh host 'bash -s' < script`.
- Symptoms of a broken loader runtime (fix: `vcrun2022`, step 4 above):
  - a redscript "Compilation error" box blaming many mods and suggesting
    ArchiveXL, Codeware and TweakXL, which are installed;
    `module 'Codeware' has no members` in `r6/logs/redscript_rCURRENT.log`;
  - 0-byte `red4ext/logs/red4ext-*.log`, although `config.ini` has
    `flush_on = "info"`;
  - no CET log at all.
- One-shot Proton log: put `user_settings = {"PROTON_LOG": "1"}` in
  `<Proton dir>/user_settings.py`, launch, delete the file about 15 s later,
  and read `~/steam-<appid>.log`. `+loaddll` shows each process's DLLs as
  native or builtin. The `+seh` backtrace names the faulting module, for
  example `MSVCP140.dll + 0x12EB0` called from `cyber_engine_tweaks.asi`.
  Delete the log afterwards.
- Launch flow on a Deck: `steam://rungameid/1091500` (sent through
  `systemd-run --user`) opens CD Projekt's REDlauncher. It waits for its
  own Play button, which the owner clicks. The game then runs as
  `Cyberpunk2077.exe -runningOnSteamDeck`, in two processes.
- Steam Cloud conflicts: `console_log.txt` shows `LaunchApp waiting for
  user response to SynchronizingCloud "cloudconflict"`, and `cloud_log.txt`
  lists the `Sync conflict` files. The choice is the owner's. Back up both
  machines' saves first; the machine with the newer progress is usually
  "cloud" (`KeepRemote`).
- Steam keeps dropping (`ConnectionDisconnected('I/O Operation Failed')`,
  `LogonFailure No Connection`) while another machine on the same network
  stays connected: check the Deck's Wi-Fi with `iw dev wlan0 link`, then run
  `steamosctl set-wifi-power-management-state disabled` (no sudo; the same
  switch as Developer > Wi-Fi power management).
- Tailscale's health check on SteamOS warns that "systemd-resolved and
  NetworkManager are wired together incorrectly". Use
  `/opt/tailscale/tailscale set --accept-dns=false` (no sudo with
  `--operator=deck`). Other devices still reach the Deck by name. The default
  tailnet SSH policy is "check", so `ssh deck@<name>` first prints a
  login URL for the owner.

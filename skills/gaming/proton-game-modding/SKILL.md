---
name: proton-game-modding
description: Use when modding/playing Proton games, Decks. Check loaders.
version: 1.3.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [gaming, proton, steam, vortex, mods, wine, ntfs]
    related_skills: [local-system-resources, systematic-debugging, omarchy]
---

# Modding Steam/Proton Games On Linux

## When to Use

The user wants mods working for a Windows game run through Steam
Proton: mod manager setup (Vortex), "can't manage the game", deployment or
install errors, mod loaders not starting, in-game mod menus not responding,
clicks landing off-target, freezes or GPU crashes while playing, aim
swinging while streaming to a Deck through Remote Play.
Also setting up or maintaining a Steam Deck over SSH: first access,
Tailscale, Vortex and a mod collection (`references/steamos-remote.md`).

Reference implementation: `~/Projects/steam` (Cyberpunk 2077,
native Vortex built from source). Reuse its tested scripts (`scripts/`,
`tests/run.sh`) instead of rewriting them. `scripts/steam-status.sh` is the
read-only health check (0 FAIL = setup intact); `docs/RUNBOOKS/operate.md`
is the user-facing runbook.

## Gates

- No sudo for the agent on this laptop: root steps (packages, fstab,
  mounts) go in an operator-run script with a `--check` mode, and the user
  runs it. On a remote device whose owner hands over its sudo password and
  asks the agent to do the setup (a Deck), the agent runs the root steps
  itself, feeding the password as `references/steamos-remote.md` says.
- Back up before changing user state, and keep the backups: saves before a
  prefix move, `pfx/user.reg` before registry edits, Vortex `state.v2`
  before CLI `--set`, a mod's config file before writing it, the game's
  settings file before changing graphics options.
- Start or stop the game, Steam or Vortex only while the user is present;
  restart Vortex only when no `<staging>/*.installing` folder exists and
  its log is idle.
- Write game-side files (prefix registry, loader and mod configs, the game's
  settings) only while the game is closed: Wine, the game or a loader can
  rewrite them on exit. Guard each write with the reaper `pgrep` from
  Pitfalls and abort if it matches; when the user is about to quit, poll for
  the exit in the same call (bounded, ~5 min) and write right after.
- Prefer fixes the agent applies and verifies (prefix registry, config
  files, tested scripts) over UI steps for the user. When a click is
  unavoidable, give the exact click path.
- Through the `vortex` MCP server, remove or purge mods only after naming
  them and getting the user's yes (the tools refuse without
  `confirm=true`), and leave installer option screens (FOMOD) to him.

## Procedure

1. Baseline, read-only: library path and filesystem (`findmnt -T <lib>`;
   ntfs3 options such as `windows_names`), Proton version, prefix
   (`steamapps/compatdata/<appid>/pfx`), and errors from Steam
   `logs/console_log.txt`, `journalctl --user -b | grep 'wine: failed to start'`
   and `journalctl -k -b | grep ntfs3`.
2. NTFS library: check compression first (`getfattr -n system.ntfs_attrib`,
   bit 0x800, or `steam/scripts/ntfs-uncompress.py --check <dir>`). ntfs3
   refuses the writable private mmaps Wine uses to load `.exe`/`.dll` from
   compressed files (kernel `mmap(write) compressed not supported`, Steam
   `c0000017`) and cannot clear the flag on a non-empty file, so rewrite
   through verified copies after clearing folder flags
   (`ntfs-uncompress.py --apply`, game closed). Keep the Proton prefix off
   NTFS (`move-compatdata-off-ntfs.sh`, saves backed up first).
3. Proxy-DLL mod loaders (`winmm.dll`, `version.dll`, `dxgi.dll`, ...) need
   native-first DLL overrides. Set them in the prefix registry with the game
   closed: that applies to every launch and can be verified, while Steam
   launch options depend on the user pasting them and appear only once
   Steam saves `localconfig.vdf`.
   ```bash
   PFX=~/.local/share/Steam/steamapps/compatdata/<appid>/pfx
   cp -a "$PFX/user.reg" "$PFX/user.reg.steam-backup-$(date +%Y%m%d-%H%M%S)"
   DISPLAY=:0 WAYLAND_DISPLAY=wayland-1 protontricks -c 'for d in winmm version; do "$WINE" reg add "HKCU\\Software\\Wine\\DllOverrides" /v "$d" /t REG_SZ /d native,builtin /f || exit 1; done; "$WINESERVER" -w' <appid>
   ```
   Confirm `"winmm"="native,builtin"` under `[Software\\Wine\\DllOverrides]`
   in `user.reg`. Other prefix components: `protontricks <appid> -q --force
   <verb>` (winetricks needs `cabextract` on PATH).
4. Mod manager: native Vortex rules in `references/vortex-native-linux.md`.
   To change mods for the user (update, install, enable, deploy, remove),
   drive Vortex through the `vortex` MCP server
   (`~/Projects/vortex-mcp`) instead of handing over click
   paths; first install, limits and tests are in that reference, "Agent
   control".
5. Verify with files, not the UI: deployed files have link count 2
   (`stat -c %h`), loader logs carry the launch time, script-compiler logs
   have 0 errors. Follow installs with `scripts/vortex-log-timeline.py`.
6. In-game loop: the user launches and reports, often with a screenshot.
   Omarchy saves those to `~/Pictures/Screenshots/` (newest via `ls -t`; the
   name ends with the window class, e.g. `-steam-app-<appid>.png`); open it
   with `vision_analyze`. Read it plus every loader log written since the
   launch, fix the first cause, and give one next step. Game specifics:
   `references/cyberpunk-2077.md`; off-target clicks, which GPU, freezes and
   GPU faults: `references/display-input-gpu.md`.

## Working with the user live

- While the user clicks (retry, download, launch), poll for the outcome in
  the same turn, bounded to ~5 min (`vortex-log-timeline.py --follow 280`),
  instead of ending the turn to wait. Keep each foreground call under
  ~400 s: the terminal tool stops at 420 s whatever `timeout` says, and
  the output is lost. `tee` progress to a `$TMPDIR` file so a timeout still
  leaves evidence. For a longer job (a multi-GB copy to a Deck), pass
  `timeout` above 600 instead: the terminal runs it as a tracked background
  process. Carry on with other steps, then collect its output with the
  deferred `process_manage` tool (`action: wait`, the returned `session_id`).
- When a fix lands between attempts, compare timestamps: an error the user
  still sees may predate the fix. Say so and ask for one retry.
- Learn what the user downloaded from Vortex's log and downloads folder;
  Nexus pages often show automated browsers a Cloudflare check. The
  newest folder in the staging dir (`ls -lt <staging> | head`) is the mod
  he installed last and `vortex.deployment.msgpack`'s mtime the last
  deploy, cheaper than the whole `vortex_list_mods` (~16 KB).
- An update installs into the mod's existing staging folder, and the
  folder keeps the name of the first-installed version: after one update,
  the `RedFunctions 32312 0.14.1 ...` folder held 0.22.2. Take installed
  versions from `vortex_get_mod` or the log's `start mod install` line,
  not from folder names. `vortex-log-timeline.py` prints those folder
  names with UTC times and no date, so a same-day update reads like an
  old install: convert the times to local time and take versions from the
  RED4ext log.
- Before a system update or restart, with the user present:
  - Check that no `<staging>/*.installing` folder exists and that
    `vortex.log` is idle.
  - Check that Vortex is still running before stopping it: the user may
    have closed it already (the log then ends with `clean application
    end`). Stop it with SIGTERM.
  - Back up `state.v2` while Vortex is closed.
  - Close Steam with `DISPLAY=:0 steam -shutdown`; it exits in seconds.
  - An empty `steamapps/downloading/<appid>` folder is a leftover, not a
    download. `logs/content_log.txt` shows whether Steam's last activity
    was a game update or a shader-cache update (`Shader update`).

## While the user is away

- Asked to report later (a loader release, a mod update): schedule a
  script-only Hermes cron job (`no_agent`, a wrapper in
  `~/.hermes/scripts/`, the user's timezone, a `repeat`
  count, delivered to his Matrix room) whose script prints only when
  something changed. It spends no model usage, and its first run always
  reports. Confirm the job exists (`cronjob_manage` list, or
  `hermes cron list`). Tested example: `references/cyberpunk-2077.md`,
  "Waiting for loader support after a patch".
- Build and test against a sandbox (a second Vortex in scratch XDG dirs,
  `references/vortex-native-linux.md`), not his running Vortex or game.
  Leave restarts and installs into his setup for when he is back, with the
  exact steps in the reply and the lane docs.

## Pitfalls

- A loader that never started looks like its dependents failing: script
  errors that demand frameworks which are installed mean the loader hosting
  them did not load. Check the DLL override and loader logs before
  reinstalling mods.
- `pgrep -f` also matches the agent's own shell (`local-system-resources`);
  the anchored patterns that work here: `'[r]eaper SteamLaunch AppId=<appid>'`
  (game running) and `'linux-unpacke[d]/vortex$'` (Vortex main process).
- Start GUI apps from the agent shell as `local-system-resources` describes
  (`uwsm app -t service -- <cmd>`).
- A GE-Proton tarball unpacked into `compatibilitytools.d` never updates:
  no package owns it, so `omarchy-update` (repo, AUR, hooks) skips it, and
  each release has a new folder name, so games set to it stay on that
  release. Keep one fixed-name folder current instead:
  `steam/scripts/ge-proton-update.py`, run from an Omarchy post-update hook,
  installs "GE-Proton Latest" and keeps "GE-Proton Previous". It skips
  releases GE's notes mark "do not use" (he adds that after release, as on
  11-15 and 11-18), waits 48 h, and checks the SHA-512. Steam lists a new
  tool only after a restart.
- Changing Steam's default compatibility tool for one game moves every
  game without a per-game entry onto it. Check `CompatToolMapping` in
  `config/config.vdf` (`"0"` is the default, other keys are appids) and
  the Proton path in `logs/console_log.txt`'s `Game process added` line
  before trusting a doc's "runs on Proton X"; set the new tool per game
  instead (Properties > Compatibility).
- To date a per-game tool that disappeared, grep `logs/compat_log*.txt`
  for `Unmapping AppID <appid>`. If `logs/cloud_log*.txt` logs "pending
  platform change" for that appid in the same second, someone changed
  the game's Compatibility setting in Steam. Routine unmaps follow
  `CCacheOffSteamPlayStateJob` instead.

## Files

- `references/vortex-native-linux.md`: build, CLI settings, staging and
  hardlinks, Windows-centric extensions, backslash archives, collections,
  restart, agent control through the `vortex` MCP server.
- `references/cyberpunk-2077.md`: loaders, failure signatures, waiting for
  loader support after a patch, CET overlay key, graphics settings file.
- `references/display-input-gpu.md`: which GPU renders and which drives the
  screen, off-target clicks under fractional scaling (`run-unscaled.py`),
  Steam launch-option wrappers, Remote Play lag (logs, firewall, Wi-Fi),
  camera snaps with a key held (Proton 10+), freezes and NVIDIA Xid faults.
- `references/steamos-remote.md`: a Steam Deck over SSH: first access (a
  per-device key, the owner's sudo password), Tailscale that survives
  updates, the Deck setup order, updates without the password.
- `scripts/vortex-log-timeline.py`: install/failure/deploy timeline from
  `vortex.log` (`--since`, `--follow`, `--until-staged`).
- `scripts/steam-app-config.py`: with Steam closed, set one game's launch
  options or force its Proton (`show`, `launch-options`, `compat-tool`;
  backup, one-value edit, re-parse; `--self-test`). Dry run by default.
- `scripts/nexus-changelog.py`: changelogs of the Nexus files newer than
  the installed version (public v2 GraphQL, no key), read-only.
- `scripts/vortex-conflicts.py`: files two staged mods both provide, which
  copy is deployed, and mods that deploy nothing, read-only.
- `scripts/red4ext-hash-check.py`: after a Cyberpunk patch, which RED4ext
  plugins still ask for address hashes the game no longer has (a hint,
  read-only).

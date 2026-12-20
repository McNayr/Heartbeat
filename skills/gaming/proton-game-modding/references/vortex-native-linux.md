# Native Vortex On Linux

Tested setup: `~/Projects/steam`. Build or update with
`scripts/vortex-build.sh <tag>` (pnpm via mise, version stamp, package,
asar check against `dist/linux-unpacked`, reinstalls the 7-Zip wrapper).
`scripts/vortex` maps nxm:// links to `--download`;
`scripts/install-vortex-desktop.sh` registers `com.nexusmods.vortex.desktop`
(the ID Vortex's own nxm handling expects) as the nxm handler.
State: `~/.config/Vortex/` (`vortex.log`, `state.v2/` LevelDB, `plugins/`
for downloaded game extensions).

## Settings from the CLI

- Close Vortex first (the CLI opens the same LevelDB) and back up
  `state.v2`: `cp -a ~/.config/Vortex/state.v2 ~/.config/Vortex/state.v2.bak-$(date +%Y%m%d-%H%M%S)`.
- Always pass `--user-data ~/.config/Vortex`: without it the CLI opens
  `~/.config/vortex` (lowercase) and fails "Failed to open LevelDB".
- Read: `DISPLAY=:0 WAYLAND_DISPLAY=wayland-1 <vortex> --user-data ~/.config/Vortex --get settings.mods --get settings.gameMode.discovered.<gameId>`.
- Write (values are JSON): `--set 'settings.mods.installPath.<gameId>="<dir>"' --set 'settings.mods.activator.<gameId>="hardlink_activator"' --set 'settings.downloads.path="<dir>"'`;
  it prints `changed`; read back with `--get`.

## Deployment

- "No deployment method available": hardlink deployment needs the staging
  folder on the game's filesystem (it compares `stat().dev`), and the
  default staging is under `~/.config/Vortex`. Put staging and downloads on
  the game's drive (`<drive>/Vortex/{game}`, `<drive>/Vortex/downloads`),
  move existing downloads with `mv -n`, set both via the CLI, restart, and
  prove it with a test hardlink between the two folders (`stat -c %h` = 2).
- Deployed files are hardlinks (link count 2). `vortex.deployment.json` in
  the game folder lists each `relPath`; group by first path component to
  spot files placed outside the game's mod folders.

## Managing a game

- Game support shipped as a stub downloads the real extension on first
  Manage, but Manage from the "Games detected" tile checks the store first
  and fails ("<gameId> was not found in the game store steam"). Install the
  extension from Extensions > Browse Extensions, let Vortex restart, then
  Manage from any tile.

## Windows-centric game extensions

- Extensions written for Windows build relative paths with backslash
  literals or Node's `path/win32`. On Linux each becomes one file name, so
  installers misdetect mods ("Too many files in ASI Mod!", "<X> installer
  failed to generate any instructions!", "Reverting to Fallback"), folder
  creation fails (ntfs3 `windows_names` returns EINVAL, which Node's
  recursive mkdir reports as ENOENT), and absolute paths come out as
  `\\run\\media\\...`.
- Fix inside the extension: replace the bundle's `require("path")` and
  `require("path/win32")` imports with a POSIX path that treats a backslash
  as a separator. Tested script: `steam/scripts/patch-cp2077-extension.py
  --check|--apply|--revert` (keeps `index.js.steam-orig`; matches the
  `info.json` name "Cyberpunk2077"; adapt the match for another game).
  Restart Vortex after applying, and re-apply after every extension update
  (it lands in a new `plugins/` folder). Vortex core already converts
  backslashes in install instructions (`toPosixSeparators`), so only the
  extension needs it.
- Another machine: copy the patched extension's whole `plugins/<folder>`
  there before its Vortex first starts (`rsync --protect-args`: the folder
  name has spaces), so it never runs unpatched. There, run the patch
  script's `--check` and look for the extension's startup lines in
  `vortex.log`.
- Mods the fallback installed before the fix are usually placed correctly
  when their archive mirrors the game root; check the deployment manifest
  before reinstalling them.

## Archives with Windows-style entry names

- Some archives store folders inside entry names
  (`archive\\pc\\mod\\x.archive`). 7-Zip on Linux keeps the backslashes in
  one file name; ntfs3 with `windows_names` refuses it ("Cannot open output
  file : errno=22 : Invalid argument").
- Fix: `steam/scripts/install-7z-wrapper.sh --apply` puts
  `scripts/7zzs-wrapper.py` in front of the bundled `7z-bin/linux/7zzs`
  (real binary kept as `7zzs.real`). Normal archives pass straight through;
  backslash entries are excluded from the main extraction and written to
  real folders with `7zzs x -so -spd`. Takes effect without restarting
  Vortex; a rebuild restores the plain binary (`vortex-build.sh` reapplies).

## .NET 9 runtime (startup check)

- Native Vortex 2.10.x runs a fatal startup test, `dotnet-installed`. It
  executes `resources/app.asar.unpacked/assets/dotnetprobe 9`, a .NET 9
  apphost. Anything other than exit 0 shows "Check failed: Vortex requires
  .NET Desktop Runtime 9 to be installed to run FOMOD mod installers", and
  the only button is "Quit Vortex". A user who clicks it looks like Vortex
  closed by itself, with no error in `vortex.log`.
- A host without .NET (SteamOS ships none) needs the runtime. Without root,
  install it in the home folder with Microsoft's script:
  `dotnet-install.sh --channel 9.0 --runtime dotnet --install-dir ~/.dotnet`.
  Then export `DOTNET_ROOT=~/.dotnet` (and add it to `PATH`) in the Vortex
  launcher, because the apphost looks only at `DOTNET_ROOT` and
  `/usr/share/dotnet`. Verify with `DOTNET_ROOT=~/.dotnet <probe> 9; echo $?`.
  Tested script: `juniper/scripts/adhoc/deck_dotnet_runtime.sh`.
- `/proc/<pid>/environ` of any Electron process reads empty: Chromium reuses
  that memory for process titles. Check the launcher, not `/proc`.

## A build copied to another machine

- `resources/app.asar.unpacked/node_modules/@nexusmods/fomod-installer-native/build/Release/modinstaller.node`
  needs `ModInstaller.Native.so`, which sits next to it. electron-builder
  leaves the module's RUNPATH at the absolute build-tree path (upstream
  Nexus-Mods/Vortex#23565), so on any other machine, or once the build tree
  is gone, Vortex logs "Failed to load native FOMOD module ...
  ModInstaller.Native.so: cannot open shared object file". It then installs
  FOMOD archives as-is, every option folder included (inert junk in the game
  root), and the mod does nothing.
- Fix the build: `steam/scripts/vortex-relocate.py --apply <dist>/linux-unpacked`
  sets the RUNPATH to `$ORIGIN` with patchelf (`uv tool install patchelf`),
  keeps the original as `.steam-orig` (`--revert`), and refuses when a needed
  library is not next to the module. `vortex-build.sh` runs it after each
  build; SRV07's build is fixed since 2026-11-13. For an old copy, re-copy
  from the fixed build, or set
  `LD_LIBRARY_PATH=<build>/resources/app.asar.unpacked/node_modules/@nexusmods/fomod-installer-native`
  in its launcher.
- Check with `ldd .../modinstaller.node | grep ModInstaller` (`not found`
  means broken). Restart Vortex, then reinstall the affected mods.
- A build also names its build tree in metadata (`file:///<build>/...` in
  the asar's dependency manifest, the `.pdb` path in `dotnetprobe`).
  Harmless at runtime, but it publishes the builder's user name: packages
  for other people come from CI (next section).

## Prebuilt packages for other Linux users

- The user's public repo `McNayr/vortex-linux` builds them in GitHub
  Actions from an upstream tag (`build` workflow; dispatch inputs `tag` and
  `build`) and leaves a draft release, published only after the draft is
  checked on a real machine. Check its Releases for the wanted Vortex
  version before building from source for someone.
- Install a release on another machine, no root (tested on SteamOS: it
  starts with 0 `[ERROR]` lines and finds the Steam games): stop if
  `~/Applications/Vortex` already exists; download the asset and its
  `.sha256`; `sha256sum -c`; `tar -xf` into `~/Applications` and rename
  `vortex-<ver>-linux-x64` to `Vortex`;
  `ln -sfn ~/Applications/Vortex/vortex.sh ~/.local/bin/vortex`; run
  `~/Applications/Vortex/install-desktop.sh`; then .NET 9 (".NET 9 runtime"
  above).
- Its `scripts/package.sh` applies both Linux fixes (the 7-Zip wrapper, the
  `$ORIGIN` RUNPATH) to a staged copy and writes `BUILD-INFO.txt` with the
  glibc floor (`scripts/elf-report.py`). `package/vortex.sh` (nxm links,
  `DOTNET_ROOT=~/.dotnet`) and `package/install-desktop.sh` (menu entry,
  nxm handler; `--check`, `--remove`) ship inside the archive.
- Users get `docs/SETUP.md` (.NET 9, Steam/Proton, NTFS drives,
  troubleshooting) and `docs/AGENT_PROMPT.md`, a paste-in prompt that lets
  an AI coding agent walk them through it without running sudo itself.
- CI build facts: Node from `package.json` `engines.node` (at v2.10.1
  `.node-version` still says 22 while `engines.node` pins 24.22.1), pnpm
  from `packageManager`; the steps match `steam/scripts/vortex-build.sh`
  (frozen install, version stamp with `pnpm -F @vortex/main version`,
  `nx run @vortex/main:package:nosign`, `verify-packaged-asar.mjs --asar
  dist/linux-unpacked/resources/app.asar`).
- CI pitfalls:
  - `actions/setup-node` resolves `node-version-file` relative to the
    checkout even when the path is absolute, so pass the version in as a
    step output.
  - electron-builder hardlinks instead of copying when `CI` is set. It then
    fails with `EEXIST ... link ... winapi-bindings` where two unpack rules
    place one file. Set `USE_HARD_LINKS=false` (local builds copy anyway).
- glibc floor: 2.38 at v2.10.1. It comes from the prebuilt
  `fomod-installer-native/ModInstaller.Native.so` in the npm package, not
  from the ubuntu-22.04 runner (2.35). `elf-report.py --json` names the file
  that sets each floor.
- Release flow:
  1. Run the `build` workflow, which leaves a draft `<tag>-linux.<build>`.
  2. Run `steam/scripts/check-vortex-linux-release.sh TAG --launch`. It
     downloads the real assets, then checks:
     - checksum, leak scan, RUNPATH and the 7-Zip wrapper
     - after moving the folder: `ldd`, and loading `modinstaller.node` with
       Node (it is N-API)
     - the isolated start
  3. `gh release edit TAG --draft=false --latest`.
  Commits go out as `270734254+McNayr@users.noreply.github.com` with
  `TZ=UTC`. Scan the staged files with `steam/config/vortex-linux-denylist.txt`
  first (expected generic hits: `/home/*`, `/home/<you>`, `Codex CLI`).
- A second Vortex beside the user's: the single-instance lock lives in
  Electron's userData. Point `XDG_CONFIG_HOME`, `XDG_DATA_HOME` and
  `XDG_CACHE_HOME` at a scratch folder, and the copy gets its own settings,
  lock and nxm registration, leaving the user's untouched. Do not use
  `VORTEX_E2E=1`: it skips the lock but would share `~/.config/Vortex`.
  The FOMOD module loads lazily, at install time, so a startup log says
  nothing about it.
- Hyprland 0.56 with a Lua config reads `hyprctl dispatch` as Lua:
  `hyprctl dispatch 'hl.dsp.exec_cmd("[workspace special:x silent] cmd")'`.
  Later windows of that app can still follow the user's window rules.

## Collections on a free Nexus account

- A free account must click "Slow download" on the Nexus site for every mod.
  If another machine already installed the same collection revision, reuse
  its archives instead:
  - Check the archives against `mods[].source.md5` in the revision's
    `collection.json`.
  - Copy them to the target and verify with md5.
  - Add them to `<Vortex>/downloads/<game>/` while Vortex runs. Vortex watches
    that folder, registers each new archive and hashes it ("file hash
    calculated"). The collection install then matches mods by MD5 and
    downloads none of them.
  - Add each file with a single rename or hardlink. A slow copy straight into
    the folder gets registered with a partial size.
  - Tested script: `juniper/scripts/adhoc/deck_import_downloads.sh`.
- Compare two machines' installs with each game folder's
  `vortex.deployment.json`, listing `files[].relPath`
  (`juniper/scripts/adhoc/vortex_deployed_files.py`).

## Behaviors that look like bugs

- After a failed install Vortex deletes the downloaded archive: check
  `<downloads>/<gameId>/` before asking for a retry, which re-downloads.
- A collection installs pinned, often older, versions next to newer copies
  the user already has, and holds deployment until the whole collection
  finishes: one failing mod blocks every deployment.
- Restart: `kill -TERM $(pgrep -f -- 'linux-unpacke[d]/vortex$')` (main
  process only), wait until no `linux-unpacke[d]/vortex` process remains,
  relaunch with `uwsm app -t service -- ~/Projects/steam/scripts/vortex`,
  then check the log for `found game` and the extension's startup lines.

- The "N mod updates available" notification stays up after those
  updates are installed. Before reporting pending updates, check each
  mod's `update` field in `vortex_list_mods` (`current` means nothing
  to do).

## Agent control: the vortex MCP server

Vortex has no external API; `~/Projects/vortex-mcp` adds one.

- `extension/vortex-mcp-bridge/` is a Vortex extension that serves JSON
  RPC (`GET /health`, `POST /rpc {"method","params"}`) on
  `<userData>/vortex-mcp.sock`: mode 0600, no network port. It drives
  Vortex's own events (`deploy-mods`, `start-install-download`,
  `import-downloads`, `start-download-url`, the Nexus update path,
  `closeDialog`), so installs and downloads run Vortex's logic with its
  existing Nexus login.
- `src/vortex_mcp/` is the Python stdio MCP server on top, registered in
  Hermes as `vortex` (tools `mcp__vortex__vortex_*`). Its CLI,
  `vortex-mcp-call <method> '<json params>'`, talks to the bridge
  directly. `vortex_status`, `vortex_log` and `vortex_launch` work with
  Vortex closed; the rest need the bridge.
- When extending the bridge, never read `state.confidential`, and report
  Nexus only as logged-in/Premium flags: tool output lands in the model's
  context and in logs.

Using it:

- Installed in the user's Vortex on 2026-12-09 21:37. Extensions load only
  at startup, so reinstalling or updating the bridge means a restart, with
  the user present. From the repo: `scripts/install-extension.sh --apply`,
  then `VORTEX_LAUNCHER=~/Projects/steam/scripts/vortex
  .venv/bin/python scripts/restart-vortex.py --backup --staging
  /run/media/<user>/<drive>/Vortex/cyberpunk2077`. The script refuses
  during an install or while Vortex's log is busy, stops Vortex with
  SIGTERM, backs up `state.v2` while it is stopped, relaunches and waits
  for the bridge (8 s here). Then the read-only pass:
  `scripts/live-check.py --watch <names> --check-updates`. Uninstall with
  `install-extension.sh --remove` or the Extensions page, then restart.
- Updates follow Vortex's Nexus metadata: a mod needs `source: nexus` and
  a `newestFileId`, so run the update check first. Premium downloads
  directly. On a free account Vortex opens each mod's Nexus files page
  instead (read in source, not yet exercised): the user clicks "Slow
  download", the nxm link brings the file back, and the agent installs,
  enables and deploys it. Check the account type with `vortex_status`
  before promising hands-off updates; the operator's is free (2026-12-09).
- Never automate the Nexus site's download click (Slow download, nxm link
  generation), and keep the agent's browser off nexusmods.com. The Nexus
  Terms of Service (updated 2026-05-12) ban bots and automated tools on the
  site (section 11). Section 10 lets Nexus suspend accounts that download
  far beyond normal usage; under its older wording Nexus banned an account
  in 2018 for suspected download automation. The terms also cover Vortex
  and the API. Driving Vortex's own functions (update check, installs) at a
  person's pace stays within what Vortex does by itself; that is a judgment,
  not a ruling from Nexus.
- The no-click route for mods with official GitHub releases (RED4ext, CET,
  ArchiveXL, TweakXL, Codeware):
  1. Take the release asset URL and its `digest` (sha256) from the GitHub
     API.
  2. Download the asset and check the digest.
  3. Add it with `vortex_import_archive`, disable the older copy, and
     deploy.
  Vortex may list the result as a separate local mod, without Nexus update
  alerts; `steam/scripts/mod-loader-watch.py` follows these mods on GitHub.
  Nexus can lag GitHub by a day or more: CET 1.39.0 was on GitHub on
  2026-12-10 but not on Nexus that evening.
- Unattended Vortex checks (cron): call the bridge from a script that
  makes one fixed read-only call, rather than giving an agent job the
  vortex MCP tools, which also hold deploy, remove and purge. The protocol
  is plain HTTP over the Unix socket: `POST /rpc` with
  `{"method": "checkUpdates", "params": {}}` replies `{"ok": true,
  "result": {"checked", "updates": [mod rows with version, newestVersion,
  nexusModId]}}`. A missing socket or refused connection means Vortex is
  closed: report it and never open Vortex. Stdlib `http.client` over
  `AF_UNIX` is enough (`steam/scripts/mod-loader-watch.py`); a 43-mod
  check took about 10 s with GitHub included.
  Prefer `vortex_import_archive` over `vortex_download` for http(s) links:
  the bridge starts that install only when the download finishes within its
  30 s wait.
- The operator prefers to update through Nexus in Vortex, even when GitHub
  has the release first (2026-12-10). Offer the GitHub route only if he
  asks, and use `vortex_check_updates` to tell him when Nexus has a file.
- To explain Vortex's warnings "Some mods are redundant" and "There are
  unresolved file conflicts", read, without writing anything:
  - `<game>/vortex.deployment.json`: each entry in `files` gives a
    `relPath` and the `source` mod folder.
  - Each mod's folder in the staging folder.
  A redundant mod is an enabled mod with no file in the manifest. Conflicts
  are the files that more than one enabled mod's folder holds. A common
  cause is two enabled copies of the same mod at the same version.
  Confirm versions with `vortex_list_mods`, never from the id: the id
  keeps the first-installed version.
- Fixing duplicate copies, worked on 2026-12-10:
  1. Check the game is not running. Hash every file in both copies to
     prove they are byte-identical, and snapshot the deployment manifest
     as relPath -> source.
  2. Disable the copy that deploys nothing, then deploy.
  3. Diff the manifest against the snapshot; it should be identical.
     The warnings clear, and the stale `check-mods-version-complete`
     notice can be dismissed.
  4. Removal frees space but needs the user's yes (name the mods and
     sizes); the downloads stay.
  Before removing a copy a collection installed, read its
  `<staging>/collection_*/collection.json`. With `updatePolicy: exact`,
  Vortex requires the pinned md5 and file id (`testModReference.ts`), so
  a copy updated since matches neither way and removing it changes
  nothing for the collection.
- A mod's id names the version first installed: Vortex keeps the id when
  an update replaces the mod. Read versions from `version`
  (`vortex_list_mods`), and match archives to mods with
  `vortex_list_downloads` (`installedModId`).
- `vortex_remove_mods` and `vortex_purge` refuse without `confirm=true`
  (SKILL.md, Gates).
- A long install or deploy can outrun Hermes' default 120 s per MCP call.
  `hermes config set mcp_servers.vortex.timeout 900` raises it (set on
  SRV07 2026-12-09; back up `config.yaml` first). The agent's file tools
  refuse `config.yaml`, but the `hermes config` and `hermes mcp` commands
  work. `hermes mcp add` asks "Enable all N tools? [Y/n/select]" and
  cancels without an answer, so pipe `printf 'Y\n'` into it. Open sessions
  pick up a new server without a restart, as deferred tools
  (`mcp__vortex__vortex_status` and so on: `tool_search`, then
  `tool_call`).

Testing without touching the user's Vortex:

- `node --test extension/test/`, then `.venv/bin/python -m unittest
  discover -s tests` (the server against a fake bridge socket).
- `scripts/sandbox-e2e.py` starts a second Vortex in scratch XDG dirs (the
  "second Vortex" bullet under Prebuilt packages) with a fake game modelled
  on `vendor/Vortex/packages/e2e`'s fixture. It imports, installs,
  enables, deploys, disables and removes a test mod through the bridge and
  MCP, then checks that the host nxm handler and the user's Vortex PID are
  unchanged.
- The sandbox may deploy by symlink rather than hardlink, so deploy checks
  accept either. Resolve the staging folder with Vortex's
  `installPathForGame` selector (fallback `settings.mods.installPath`):
  reading the setting directly came back wrong or empty in a fresh profile.

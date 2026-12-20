# Display, Input And GPU For Proton Games

SRV07: Omarchy Hyprland (Lua config; live changes with `hyprctl eval`),
internal panel `eDP-1` 1920x1080@144 at scale 1.5 with
`xwayland:force_zero_scaling` on. The panel offers only 144 Hz and 60 Hz.
Its EDID range-limits descriptor (tag 0xFD in
`/sys/class/drm/card*-eDP-1/edid`) reads 48-144 Hz, and i915 reports
`vrr_capable = 1` for it (`modetest -M i915 -c`, the value line under
`vrr_capable`). Hyprland VRR is on for fullscreen apps since 2026-11-13
(`misc:vrr = 2` in `~/.config/hypr/looknfeel.lua`, not `monitors.lua`,
which the scale wrapper rewrites); the `vrr` field in
`hyprctl monitors -j` reads true only while a fullscreen app is focused. The Intel iGPU drives the panel; games
render on the RTX 3060 Laptop GPU (6 GB VRAM). Export
`HYPRLAND_INSTANCE_SIGNATURE` before any `hyprctl` call
(`local-system-resources`).

## Which GPU

- Rendering: `nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv`
  lists the game's process and the VRAM it holds.
- Display: connected connectors and their driver:
  `for c in /sys/class/drm/card*-*; do [ "$(cat "$c/status")" = connected ] && echo "$(basename "$c") $(basename "$(readlink -f "$c/../device/driver")")"; done`.
  `eDP-1` on the Intel driver while `nvidia-smi` lists the game is normal
  hybrid graphics, not a misconfiguration.

## Clicks land away from the cursor

1. Check the scaling: `hyprctl monitors` (`scale:`), `hyprctl getoption
   xwayland:force_zero_scaling`, and the prefix DPI (`grep LogPixels
   pfx/*.reg`; 96 DPI = `dword:00000060` means Wine adds no scaling of its
   own).
2. A fractional monitor scale under XWayland is the likely cause. Tool: the
   Steam launch option
   `~/Projects/steam/scripts/run-unscaled.py %command%`. It
   switches every scaled monitor to 1 with
   `hyprctl eval 'hl.monitor({ output = "<name>", mode = "<WxH@Hz>", position = "auto", scale = 1 })'`,
   starts the game, and restores the saved mode, position and scale when the
   game exits or Steam stops it. `--status` prints the scales; `--restore`
   repairs after a hard crash (the next run also reuses the saved scales).
   Live check with the game closed (flips the screen for two seconds):
   `run-unscaled.py sh -c 'hyprctl monitors | grep scale; sleep 2'`.
   The switch and restore are tested, and the user confirmed on 2026-11-09
   that with the wrapper, clicks land under the cursor (Cyberpunk 2077,
   `eDP-1` at scale 1.5).

## Steam launch-option wrappers

- Steam runs the launch-option prefix on the host with its own environment:
  `PATH` starts with `ubuntu12_32/steam-runtime` folders, and it can carry
  `LD_LIBRARY_PATH`/`LD_PRELOAD` (runtime libraries, the overlay). Pin the
  interpreter (`#!/usr/bin/python3`, not `env python3`), drop the `LD_*`
  variables only for host tools the wrapper calls (the game keeps them),
  start the game even when the wrapper's own step fails, and forward
  SIGTERM/SIGINT/SIGHUP to the game so cleanup still runs.
- Test in Steam's exact environment before handing the user the line:
  `mapfile -d '' E < /proc/$(pgrep -o -x steam)/environ; env -i "${E[@]}" /bin/sh -c '<wrapper> --status'`.
- A launch option only works once the user pastes it (Steam owns
  `localconfig.vdf`); when a prefix-side fix exists, prefer it (SKILL.md
  step 3).

## Aim swings while streaming to a Deck (Remote Play)

When the user plays through Steam Remote Play (this laptop hosts, a Deck
is the client), "the aim goes all over the place" is stream lag until
shown otherwise. Read the host's Steam logs before touching game
settings, input options or mods:

- `logs/streaming_log.txt`: `Streaming started to <client>` marks each
  stream; the capture line names the encoder
  (`Game Vulkan NV12 + NVENC H264`).
- `logs/console_log.txt`: during a stream, every 5 s,
  `SteamNetworkingSockets connection: Connected <LAN@ip | SDR->pop->pop> Ping: <n>ms`.
  `SDR->` is Valve's relay network. A playable stream reads tens of ms.
- `logs/remote_connections.txt`: `connected via indirect connection`
  means the client never reached the host directly; count them with
  `grep -c`.
- The client's controller is forwarded as a HID device
  (`CLIENT: Sending HID device 28de/1205 ...`) and mapped on the host by
  the host's Steam Input config for the game
  (`Loaded Config for Local Selection Path for App ID <appid>`), so
  per-game layouts for streamed play live on the host.

Causes found on SRV07 (2026-11-16: pings 154-1817 ms, 169 of 169
connections indirect):

- Omarchy's ufw: default input DROP, so the client cannot connect
  directly, and Steam detours through relays over the home internet line.
  Fix: `steam/scripts/remote-play-firewall.sh`, LAN-only rules for
  UDP 27031-27036 and TCP 27036-27037 (`--check` without sudo; the
  operator applies or `--revert`s). `/etc/ufw/user.rules` is
  world-readable, and its `### tuple ###` lines show the rules without
  root. ufw refuses even `--dry-run` without root; its own rule class
  shows the exact lines: `/usr/bin/python3 -c "import builtins; builtins._=lambda s:s; from ufw.common import UFWRule; print(UFWRule('allow','udp',dport='27031:27036',src='<lan-subnet>').format_rule())"`.
- A weak shared 2.4 GHz link (`iw dev wlan0 link`: freq, signal,
  tx bitrate) under a 15 Mbit/s stream with 75 Mbit/s bursts: Ethernet
  for the host, or on the client Remote Play > Advanced Client Options
  (Video Fast, a bandwidth limit, 1280x800 on a Deck).
- Verify with the client's Display performance information and the same
  three logs.

`Steam needs to be restarted with -pipewire` in `streaming_log.txt`
means the desktop (non-game) stream cannot capture under Wayland; game
capture still works.

## Camera snaps when the mouse moves with a key held (Proton 10+)

- Proton 10 and later (GE builds included) can make the camera jerk or snap whenever the mouse moves while a key is held (upstream: ValveSoftware/Proton issue 4450, Cyberpunk). Likely cause: raw-input device rescans made frequent by Wine commit 4ae893e2 (2024-05); Valve's fix is wine commit a8aac02c5 (2026-11-06), in Proton Experimental from 11.0-20261105c. A GE build has it only if its release notes say Valve bleeding-edge of 2026-11-06 or later (GE-Proton11-12 does not). Fix: run the game on a Proton that has it, set per game (`scripts/steam-app-config.py compat-tool`, Steam closed). Proton 9.0-4 also works but downgrades the prefix (wipe bullet below).
- Diff the last good session against the bad one before chasing fixes: Steam `logs/console_log.txt` "Game process added" lines name every launch's Proton path, `/var/log/pacman.log` dates compositor, kernel and driver upgrades, and mod file mtimes date mod changes. On SRV07 (2026-11-18) only the Proton tool differed.
- `PROTON_DISABLE_HIDRAW=1` only changes devices whose `/dev/hidraw*` node the user can open (udev `uaccess` rules cover Valve, Sony and Nintendo controllers, FIDO keys and a few more). Check `ls -l /dev/hidraw*` and the rules first: with no readable node it does nothing. Wine's Wayland driver (`PROTON_ENABLE_WAYLAND=1`) did not help the issue's reporter, who also hit it on X11.
- Hyprland 0.56.x has a separate XWayland regression: after a mouse-button press the game can lose its pointer capture, so the camera snaps or spins on right-click aim. The scroll wheel triggers it too, because it reaches X11 games as buttons 4/5. Upstream: discussions #15565 and #15693 (the latter on the dwindle layout); fixed by PR #15795, in v0.57.0 and later. An input reset that re-enumerates the mouse clears it for a while, so a player who resets input often in game on 0.56 has probably hit this. Date the version against the sessions with `/var/log/pacman.log`; `pacman -Q hyprland` shows only today's version.
- Moving a modded prefix to an older Proton major version wipes the native runtime: the new Proton logs "Removing newer prefix" and deletes every file in `compatdata/<appid>/tracked_files`, including the `msvcp140*`, `vcruntime140*` and `d3dcompiler_47` DLLs that protontricks replaced. Back up the prefix first and rerun protontricks after the first launch. Two tools with the same `CURRENT_PREFIX_VERSION` (grep it in each tool's `proton` script; Experimental 20261112 and GE-Proton11-12 both write `11.0-100`) switch without an upgrade or a wipe.
- Establish which session a complaint is about before diagnosing (Steam `console_log.txt` "Game process added/removed", `streaming_log.txt`): a stream and a local session on the same day have different causes; when two sessions fit the complaint, ask.

## Host input watchdogs and held game keys

- A host stuck-key watchdog that resets the keyboard after N seconds of auto-repeat fires on keys a game holds (W while driving). The reset releases the key, so the player has to press it again. Read the watchdog's journal for resets during play before blaming the game.
- Only the last key pressed auto-repeats (PS/2 typematic, atkbd `softrepeat=0`), so a held W stops repeating as soon as A or D is tapped. Count a key as stuck only while its repeats keep arriving.
- Pause such watchdogs while Steam runs a game. Steam starts every game under `<Steam>/steamrt64/reaper SteamLaunch AppId=<id> --` (format string in `ubuntu12_32/steamclient.so`; the launch lines in `logs/console_log.txt` show it), so look for `SteamLaunch` plus `AppId=` in `/proc/*/cmdline`.
- Keep automatic resets on the built-in devices: a 2.4 GHz mouse receiver that also exposes a keyboard interface gets re-enumerated by a "USB keyboard" reset, and the mouse drops. SRV07's watchdog, with a game pause since 2026-12-17: `~/Projects/SRV07/scripts/srv07-input-watchdog`.

## Freezes and GPU faults

- `journalctl -k --since <launch> | grep -E 'NVRM|Xid'` lines naming the
  game's pid mean the NVIDIA driver faulted on the game's GPU work; the game
  can then hang until force-closed. Read this before mod crash logs: from
  inside the game, a GPU fault looks like any other freeze.
- `Xid 109 ... CTX SWITCH TIMEOUT` = the GPU hung. Under Proton DX12
  (vkd3d-proton) on the NVIDIA 615 series this is an open driver bug (four
  NVIDIA bug ids, Oct 2026; 615.78.08 lists no fix), hit mostly with ray or
  path tracing and often while a save loads. Many vkd3d games report it, so
  don't blame mods or VRAM first. Map Xid times against when ray tracing was
  on (settings-file mtime and values), check that no save was written after
  the hang (`ls -t` of the save folder), and turn ray tracing off. If it
  still hangs: `VKD3D_CONFIG=descriptor_heap` before the launch options (one
  report; the option is in Proton Experimental 11.0-20261027b's vkd3d), then
  a newer driver via `omarchy-update` (operator). Check what Arch ships at
  `https://archlinux.org/packages/extra/x86_64/<pkg>/json/`; never `-Sy`.
  Search the web for `"Xid 109" <game> vkd3d`. `web_extract` has no backend
  here: fetch with `curl` plus a browser User-Agent.
- `NV_ERR_NO_MEMORY ... system_mem.c` a few seconds after a game starts
  appeared on good launches too (SRV07, 2026-11-09): not a crash cause.
- On a hang, read `nvidia-smi` VRAM while the game still holds it. At
  5.7/6 GB, ray tracing off plus Medium textures is the cheap first step,
  but the Xid pattern above is the stronger evidence.
- Result (SRV07, 2026-11-09): with ray tracing off, the save that hung at
  load loaded and ran with no Xid. VRAM was 3.9/6 GB and the game used
  6.7 GB of the 15 GB RAM. When the user says Hermes is hogging RAM, total
  each leaf cgroup's `memory.stat` anon plus `memory.swap.current` and
  name the real consumers: the game, the gateway, Herdr's `hc-hold-*`
  panes, Hermes browsers (each one's owner: `local-system-resources`).

## Stutter that builds up over a session

A game that starts smooth and stutters more the longer it runs on a
laptop is heat until shown otherwise. Read the counters (totals since
boot) right after the session, before blaming mods, RAM or shaders:

- GPU: `nvidia-smi -q -d PERFORMANCE`, section "Clocks Event Reasons
  Counters" (microseconds): `SW Thermal Slowdown`, `HW Thermal Slowdown`
  (hardware emergency throttle, hard stutter), `SW Power Capping`.
  They are only meaningful in a boot with no system sleep. After a wake
  they restart and then advance with the clock: on SRV07 on 2026-11-13,
  both SW counters equalled the 43 min since the 06:48 wake while the
  live "Clocks Event Reasons" flags read Not Active and the GPU idled at
  P8. List the wakes with `journalctl -k -b | grep 'PM: suspend exit'`,
  and measure GPU throttling from a fresh boot. The CPU's
  `package_throttle_total_time_ms` stays honest across sleep.
- CPU: `/sys/devices/system/cpu/cpu0/thermal_throttle/package_throttle_total_time_ms`
  (`core_throttle_total_time_ms` per core).
- Idle check: temperatures a few minutes after the game, with a 2-3 s
  `top -b -n 2` sample to confirm nothing is running. SRV07 idled at
  76 C and spiked to 93 C on a short burst: cooling problem, not load.
- Rule out the rest in the same pass: PSI memory `total=` delta, the
  sizes of log files written during the session (error spam), and shader
  cache sizes under `steamapps/shadercache/<appid>`.

SRV07 2026-11-09: 127 min GPU SW thermal, 13 min HW thermal, 133 min CPU
package throttling over about 170 min of gaming. The chassis is a Clevo
`NH5x_NH7xHP` (`/sys/class/dmi/id/product_name`). Its fans are invisible
to Linux (no hwmon `fan*_input`, no `/sys/firmware/acpi/platform_profile`),
so software can only reduce load. First fix, in the game's settings file
with the game closed: a frame cap (uncapped, the CPU and GPU run flat out),
then the costliest settings (Cyberpunk: `cyberpunk-2077.md`). Hardware
advice for the user: airflow and a stand, clean the fans, repaste; on many
Clevo models Fn+1 toggles full fan speed. Next lever:
`powerprofilesctl set balanced` while gaming (the user's call; it is
system-wide). Measure the fix with readings right before and right after
one session, from a fresh boot (the GPU counters need it) with no sleep
in between. `steam-status.sh` prints both
figures, and the raw 2026-11-09 counters are in
`steam/captures/thermal-baseline-*.txt`. A user who plays while the agent
is paused (Lumen game mode) leaves no before-reading: take one at the next
resume, before a session.

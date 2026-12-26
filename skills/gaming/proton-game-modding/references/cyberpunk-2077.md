# Cyberpunk 2077 Under Proton (appid 1091500)

Loaders deploy into the game root: CET `bin/x64/version.dll` and
`bin/x64/plugins/cyber_engine_tweaks.asi`; RED4ext `bin/x64/winmm.dll` and
`red4ext/RED4ext.dll`; redscript `engine/tools/scc.exe` and
`engine/config/base/scripts.ini`. The prefix needs `d3dcompiler_47`,
`vcrun2022` and native-first `winmm` + `version` overrides (SKILL.md step 3).

Install frameworks first (CET, RED4ext, redscript, then ArchiveXL, TweakXL,
Codeware), then content mods.

## Reading failures

- redscript error dialog and `r6/logs/redscript_rCURRENT.log` full of
  `UNRESOLVED_IMPORT` for Codeware, unresolved native types, and a closing
  "Install Codeware / ArchiveXL / TweakXL ..." list although they are
  installed: RED4ext did not start, so its plugins' script modules do not
  exist. `red4ext/logs/` tells the two causes apart:
  - No log from this launch: RED4ext never loaded. Fix the `winmm`
    override, not the mods.
  - A log ending `Could not attach the hook for init scripts. Detour error
    code: 6` and `RED4ext did not initialize properly`: the game was
    patched. See its `Product version` line and Steam
    `logs/content_log.txt` (`AppID 1091500 finished update ... (BuildID
    N)`); CET then logs `Unsupported game version! Only <old> is
    supported.` Nothing local fixes it: watch the loaders' releases
    ("Waiting for loader support after a patch" below), and once both
    support the patch, update the loaders and the frameworks the dialog
    names together in the mod manager. Until then the game runs without
    script mods; tell the user not to save over a modded save.
  - The dialog's minimum versions come from redscript's hints. Compare
    them with the version on the first line of each plugin's own log
    (`red4ext/plugins/<name>/<name>-<date>.log`).
- No `bin/x64/plugins/cyber_engine_tweaks/cyber_engine_tweaks.log` after a
  launch: CET did not load (`version` override). Lines ending "hook
  complete!" mean it loaded; `scripting.log` shows each Lua mod starting.
- Loader logs show the game root as `S:\\...` (a Proton drive letter):
  harmless.
- Freeze or crash in game: read the kernel log for an NVIDIA Xid naming the
  game's pid before mod crash logs (`references/display-input-gpu.md`).
  The engine's report is
  `pfx/.../AppData/Local/REDEngine/ReportQueue/<newest>/stacktrace.txt`.
  `Message: Watchdog timeout! (120 seconds)` means the game thread waited
  on a hung GPU, so look for an Xid 109 near the start of the stall.
  `CrashInfo.json` (next to `UserSettings.json`) adds the quest and
  position. ChoomLink writes `red4ext/logs/coopnet-crash.log` (stall
  start, game-thread stack) next to its `coopnet-<date>.log`.
- The game "hangs" about a minute in, as the save loads, until it is
  killed: look for a new folder in `pfx/.../AppData/Local/REDEngine/ReportQueue/`.
  - The name is `Cyberpunk2077-<date>-<time>-<pid>-<tid>`. Under Wine the
    RED4ext log's main thread id is pid + 4, and the tid is the `[tid]`
    of the mod log line written in that same second: the plugin that was
    running when the engine gave up.
  - Its dump had no exception record and no usable stack (2026-12-20),
    so take the culprit from the logs.
  - The engine then sits on its crash handler, so the user sees a hang,
    not a crash.
- After a run of Vortex updates, diff the `(version:` lines of the last
  good and the first bad RED4ext log, and read `vortex-log-timeline.py
  --since` for the time between them.
- For a suspect update, read `repos/<owner>/<repo>/compare/<old>...<new>`,
  not only the release notes.
  - ArchiveXL 1.29.2's notes named only garment and world-node fixes, but
    the compare showed a new async localization load hook.
  - With that hook, every save load ran a second translation merge
    (`Initializing texts` twice in the ArchiveXL log) and crashed in it.
    1.29.1 was fine.
- Roll back through Vortex: the older archive usually stays in its
  downloads (`vortex_list_downloads` with `search`).
  - `vortex_install_download` of it replaced the newer version in place,
    without a dialog (2026-12-20).
  - Verify by hashing the deployed DLL against the zip's copy and checking
    link count 2.

## Checking updates before the user updates

Asked "can I safely update everything": give a verdict per mod, with
evidence, before he clicks (2026-12-26: 10 offers, 9 taken, 1 removed).

1. Baseline, read-only: the sessions since the last change (versions,
   `plugin(s) unloaded`, crash reports), and whether Steam has a game patch
   pending (`appmanifest_1091500.acf`: `StateFlags` 4 and `TargetBuildID`
   equal to `buildid` mean none). A pending patch changes the whole plan.
2. `vortex_check_updates`, then `vortex_list_mods`. Only mods with a Nexus
   id get offers (here every mod but the collection entry).
3. `scripts/vortex-conflicts.py`. Vortex offers updates for an entry whose
   files all lose to a duplicate of the same mod (a second RED4ext entry,
   2026-12-26). Updating it changes nothing: remove it (his yes,
   `confirm=true`), which also clears Vortex's "unresolved file conflicts"
   and "redundant mods" notices.
4. Changelogs: `scripts/nexus-changelog.py MODID:INSTALLED ...`. For
   GitHub-hosted frameworks also read the releases, the compare and the
   issues opened since the installed release; mod pages hold version
   minimums ("needs AudioXL 0.12.1").
5. Grep the RED4ext log for `is incompatible with the current patch`: that
   plugin is skipped silently, and its update can be the fix. ARP 1.10.0
   asked for runtime 3.0.88.46235 on 2.51 (the log's `File version`:
   3.0.88.65183), so AMM had no ARP.
6. For a past crash, read the compare's patch to the function the crash log
   ended in, then the SDK semantics it relies on. ArchiveXL 1.29.3 changed
   `token->IsFinished()` to `IsLoaded()`; in RED4ext.SDK `IsFinished()` is
   `IsLoaded() || IsFailed()`, so 1.29.2 had read failed loads.
7. Weigh what the installed version already breaks: Codeware 1.22.3's
   DynamicEntitySystem deadlock (psiberx/cp2077-codeware#80, a freeze soon
   after a save loads) argued for updating to a day-old 1.23.0.

Then apply it:

- Back up the saves: `backups/compatdata-1091500-saves-<stamp>.tar.gz`,
  relative to `drive_c/users/steamuser`; compare entry counts.
- Run `vortex_update_mods`. On a free account he clicks Mod Manager
  Download, then Slow download, on each page Vortex opens.
- Follow with `vortex-log-timeline.py --follow 280`, and list the staged
  layout of each `fallback` install.
- Verify DLL versions from `VS_VERSION_INFO`. Find the UTF-16 key first:
  the bare 0xFEEF04BD signature also appears in psiberx's code. Rust-built
  plugins carry no version block, so wait for the RED4ext log.
- Vortex keeps old downloads for rollback, but not always the one that was
  installed (ARP 1.10.0 was missing). Check before promising a rollback.

## Waiting for loader support after a patch

- `steam/scripts/mod-loader-watch.py` (tests:
  `tests/test_mod_loader_watch.py`) checks RED4ext, CET, redscript,
  ArchiveXL, TweakXL and Codeware on GitHub: the newest stable release
  against the installed version in its `WATCH` table, default-branch
  commits that name the patch, and the loader issue about the patch. A
  plain run prints a report; `--json` for scripts; `--cron` prints only
  when a release or that issue changed (state:
  `~/.local/state/steam/mod-loader-watch.json`; delete it to force a
  report). Cron runs retry a failed GitHub request after 30 s, then 2 min.
  Without that retry, one HTTP 504 cost the first morning report
  (2026-12-10).
- A user who updates through Nexus waits on Nexus, and GitHub releases
  can reach it hours or days later (CET 1.39.0, 2026-12-10). So the watch
  also asks Nexus through Vortex: one read-only `checkUpdates` POST to the
  vortex-mcp bridge socket, like Vortex's Check for Updates button. A
  closed Vortex is reported, never opened, and is not news for `--cron`.
  A change in the Nexus updates on offer is news, even during a GitHub
  outage. `--no-nexus` skips it. Tell the user to leave Vortex open
  overnight.
- RED4ext and CET are not the whole set: psiberx's RED4ext plugins
  (ArchiveXL, TweakXL, Codeware) usually need their own release for a
  patch. Count a framework as needed once its default branch has a
  commit naming the patch, or the watch calls READY too early. On
  2026-12-11, TweakXL and ArchiveXL had unreleased "Support patch 2.51"
  commits. Also count an installed patch release as ready, or updating
  `WATCH` leaves the verdict stuck. Updates the user installed drop out
  of Vortex's offer; that is not news.
- Timing signals for a RED4ext release: commits on `master`, the SDK's
  releases and open PRs (`wopss/RED4ext.SDK`), the owner's public events
  (`users/wopss/events/public`), and the patch issue's timeline. Releases
  are tagged without a version-bump or changelog commit, so expect no
  warning. Its release workflow uploads to Nexus itself (#156, since
  v1.31.0), so unlike CET it should not lag on Nexus. The community
  fallback is Steam's rollback branch (`2_5_old` after 2.51); saves made
  on the newer patch may not load there.
- Read the maintainers, not the thread: the repo-wide
  `issues/comments?since=` and `pulls/comments?since=` endpoints return
  every new comment in two requests per repo; keep `author_association`
  OWNER, MEMBER or COLLABORATOR, since a patch issue fills with user
  reports and arguments. `rate_limit` is free: check it before the ~25
  unauthenticated requests (of 60 an hour) that a report plus these
  signals cost.
- A mod the user installs during the wait: list its staged folder to see
  which loaders it needs (`bin/x64/plugins/cyber_engine_tweaks/mods` CET,
  `r6/scripts` redscript, `*.xl` ArchiveXL, `r6/tweaks` TweakXL,
  `red4ext/plugins` RED4ext, `r6/audioware` Audioware) and tell him it
  waits on the same updates. Imports under `@if(ModuleExists("..."))`
  have fallbacks: optional integrations, not missing requirements.
- Keep it current: update `WATCH` after updating mods, and the patch
  version and issue it looks for after the next game patch. Take the
  installed versions from Vortex (`vortex_list_mods`, or
  `vortex-mcp/scripts/live-check.py --watch <names>`), never from docs or
  mod ids: on 2026-12-09 the docs' ArchiveXL, TweakXL and Codeware
  versions were stale, and the report would have flagged current mods as
  outdated.
- Support lands on the loaders' default branches (merged PRs, commits
  naming the patch) before a release. Report that as "close", but only a
  release installs through Vortex, so the cron trigger ignores commits.
- Compare with the newest stable release, not a pre-release: ArchiveXL
  publishes betas.
- For a morning report while the user is away, run it as a script-only
  cron job (SKILL.md, "While the user is away") through the wrapper
  `~/.hermes/scripts/steam_mod_loader_watch.py`. Test the wrapper with
  `HOME` pointed at a scratch folder, or the script with `--cron --state
  <scratch file>`: the first run prints, the second prints nothing, and
  the real state file stays untouched. To promise the user a report on
  the next run, move the real state file aside; an error already in the
  state would otherwise silence a second failing run.
- For a one-off check at a set time (user away), schedule a no_agent
  one-shot (ISO time with offset, `catch_up=true`) on
  `~/.hermes/scripts/steam_mod_loader_report.py`. It runs `--cron`
  against a throwaway state file, so it always reports, keeps cron
  mode's retries and outage message, and leaves the daily job's state
  alone. Dry-run the wrapper and compare the real state file's mtime
  before and after.

- Updated loaders are not the end of it: any RED4ext plugin built against
  the old SDK can still stop the game at start with "Failed to find the
  address for the hash (N) provided by the plugin ... needs to terminate
  the game's process". The dialog names the plugin, version and path;
  trust it over the RED4ext log. The log can end at that plugin's
  `Loading plugin from ...` line, or run on to `RED4ext has been started`
  when the plugin asks for the hash after loading (Audioware on 2.51). A
  plugin that declares the old patch's runtime is only skipped ("is
  incompatible with the current patch"), which does not stop the game.
- That dialog ends the game before redscript compiles, so
  `r6/logs/redscript_rCURRENT.log` keeps an older launch's errors. Check
  its mtime before quoting them; after a run of hash stops, the script
  result on the new patch is still unknown.
- Before the first launch after a patch, run
  `scripts/red4ext-hash-check.py` and tell the user which `OLD SDK BUILD`
  plugins still need their own updates. It is a hint only: it can miss
  the hash that actually stops the game. Its "plugin-specific" count is
  relative: a stale hash counts as SDK when 3+ old-SDK plugins share it,
  so the count rises as other plugins update. Compare stale totals
  between runs.
- The checker reads only `red4ext/plugins/<name>/*.dll`. A plugin that
  ships one build per patch behind a small loader (RedFunctions 0.23.0:
  `builds/RedFunctions_2_51.dll`) shows as "no resolver pattern". Check
  the build for the current patch by loading the script with importlib
  and calling `stale(<dll>, known_hashes(<game>))` on it.
- To judge how close a plugin's update is, read its repo's events
  (`repos/<owner>/<repo>/events`, all branches) and open PRs, then do the
  same for the libraries it builds on (red4ext-rs, RED4ext.SDK).
  Default-branch commits miss work in progress: the real status ("waits
  for SDK 1.2.0") was in a draft PR and an SDK issue.
- The events API's PullRequestEvent payload carries no title or body:
  fetch `pulls/<n>` for those and for the draft state. Read a draft
  PR's body before saying what the user must update: Audioware's 2.51
  PR named the redscript version it was tested with (1.0.5, on GitHub
  only; it "seemed to crash" with Nexus's 0.5.32).
- Before offering to switch a plugin off, list the mods that call its
  scripts outside an `@if(ModuleExists("<Module>"))` guard (grep the
  calls and the guards per mod under `r6/scripts`). One unguarded caller
  fails the whole redscript compile, which drops every script mod
  (scc 0.5.32: "The game will start but no scripts will take effect.").
  Grep its calls, not its name: comments and menu text name it too.
  ApexGrapple named Audioware in 8 files but called it in only 1, under
  a guard, and was still wrongly listed for switching off. Search the
  framework's entry points (`GameInstance.GetAudioSystemExt`, its class
  names), and map the hits to mods with `vortex.deployment.json`.
- Three kinds of hits are not dependencies:
  - CET mods that call the framework as `Game.GetX and Game.GetX() or
    <vanilla>` inside `pcall` fall back by themselves.
  - A vanilla method with the same name (`AudioSystem.PlayOnEmitter`)
    is not a dependency, unless the framework adds it to the vanilla
    class with `@addMethod`.
  - Names the mod declares under `@wrapMethod` or `@replaceMethod` are
    game methods it hooks; mods that hook or call them too do not need
    it (ChoomLink shared 28 such names with other mods). Only its own
    classes, global funcs, `@addMethod`/`@addField` members, `module`
    names and CET `GetMod("<name>")` targets can be dependencies.
- When the user updates the loaders, update the watch's WATCH installed
  versions: the report's "you have" and its next step come from them.

## LLM companion mods (Capri)

- Capri (Nexus 37034) runs a helper beside the game: under Proton its
  RED4ext plugin starts `CapriVoz/linux/capri_voz_linux.py` with Steam's
  Python (stdlib only). The helper serves her settings page on
  127.0.0.1:4325 and relays the game's plain-http AI calls to any
  address. Game and helper talk through files in
  `r6/storages/CapriConstruct`; helper logs are
  `CapriVoz/cache/linux.log` and `linux_inicio.txt`.
- The LLM is picked in her CET window > Connection, so it can only be
  set once CET and RED4ext load. For a local server, the Ollama button
  sets `http://127.0.0.1:11434/v1`; a LAN server goes in the address
  field.
- Her window ("Capri: Personality Construct", tabs Chat, Connection,
  Personality, Settings, Look) is drawn only while the CET overlay is open
  (`onOverlayOpen` in her `init.lua`). Her docs call it "her F1 window"
  after the author's own CET key; tell the user his `cet.overlay_key`
  from `bindings.json` (SRV07: backtick). The 127.0.0.1:4325 page is
  Capri Voz (voice and hearing only, in Spanish), not the LLM.
- Her keys are Mod Settings options (Capri: Personality Construct >
  Keys; `r6/scripts/CapriPersonalityConstruct/Capri.Config.reds`):
  Summon her F7, talk CapsLock (hold), switch seats V. F7 is also
  RedWindows' default overlay key (`r6/scripts/RedWindows/RW_System.reds`),
  so one F7 press opens both. Before an LLM was set, the user found F7's
  screen half-empty (2026-12-17; which mod drew it is unconfirmed). Set
  the LLM first, then move her summon key in Mod Settings if the clash
  bothers the user.
- Size the LLM against the game, not the machine: on this laptop the
  game fills most of the 6 GB GPU and 16 GB of RAM, so a model on the
  laptop's own Ollama competes with it for both. Offer a free hosted
  key (Gemini) or a LAN server first. The user pastes keys into her
  window himself, never into chat.
- Her voice on Linux needs "Install local voice" (~2.5 GB into
  `~/.local/share/CapriVoz/motor`), since there are no Windows voices
  to fall back on.
- "I can't hear her": read `CapriVoz/cache/linux.log` first. With the voice
  missing, each line logs "Couldn't say it: Local voice: The local voice
  isn't installed". The installer's progress, or its error, is in
  `motor/instalando.txt`; the file is deleted on success. Her installer tries
  the PyTorch download (`download.pytorch.org`) only once, so a network
  break ends it with "PyTorch failed: ... network connectivity, not pip".
  A rerun skips the Python step. It is her own command, and works from a
  terminal with the game closed:
  `python3 CapriVoz/linux/capri_voz_linux.py --instalar en <motor dir>`.
  The models go to the default Hugging Face cache.
- To prove her voice works without the game, ask her engine directly. It
  reads one JSON request per line on stdin and answers on stdout; its first
  line is `{"ok": true, "listo": true}`. Send it a file holding
  `{"op": "decir", "text": "...", "language": "en", "out": "<wav>"}` and run
  `env -u PYTHONHOME -u PYTHONPATH <motor>/python/bin/python3 -u
  CapriVoz/capri_motor.py 2 < req.jsonl`. A working engine answers
  `{"ok": true, "seconds": ..., "voz": "capri"}`. Check that the WAV holds
  speech (RMS per 50 ms window) before saying she works. Her installer
  exits 0 even on failure, so judge a run by `instalando.txt`: gone means
  success, and "error: ..." means it failed.
- Her loudness: don't judge it from the raw engine WAV. Before playback her
  helper scales every line to a 0.95 peak and applies
  `0.95*tanh(k*x/peak)/tanh(k)`. The drive k is 1 up to `volumen` 100, and
  `1+(v-100)/100*3` above it. Playback only turns volume down. At 100 she
  plays at about -14 dBFS RMS. On a test line, 140 lifted quiet syllables
  by 4.6 dB while squashing 2.4% of her voice by more than 3 dB. 150
  squashed 4%, and 175 and up distort (13-24%).
- To change `volumen` (in `CapriVoz/config.json`, which holds her keys),
  close the game and Capri Voz first, back the file up outside the mod
  folder, and rewrite it the way her `save_config` does
  (`json.dump(cfg, ensure_ascii=False, indent=4)`, tmp file + replace).
  Without `volumen_revisado: true`, her helper resets exactly 130 to 100
  once.
- Talking to her happens in the game world, not in her CET window, which
  only holds the connection settings and a voice test. Her keys (Mod
  Settings > Capri: Personality Construct):
  - Enter opens one of the game's text boxes, titled with her name; Enter
    sends.
  - Hold Caps Lock to speak; her hearing turns it into text.
  - Middle mouse marks a person, vehicle or device.
  - F7 summons her.
  - V swaps front seats while she drives.
- Her key handler (`Capri.System.reds` `OnKeyInput`) ignores keys when no
  save is loaded, when a game menu is open, or when she is asleep (an
  add-on said so). It also never sees keys swallowed by the CET overlay
  or by RedWindows' F7 desktop (in its RedBreach game, Enter is "Fire").
  If Enter shows nothing at all (no box, no thinking marker, no offline
  line, no error note), the key never reached her: close those overlays
  first.
- "She's still thinking about the last answer." (in CET's `gamelog.log`
  as `[Capri] !: ...`) means an LLM request is pending. Until it ends she
  drops whatever V types, which looks like a dead Enter key. Time her
  calls in `red4ext/logs/redhttpclient-*.log` (each "HTTP request:"
  followed by "HTTP response:" and a status line). Google's
  `-latest` Flash alias can be overloaded: it either answers in minutes
  or returns 503 "high demand". The fix is a Flash-Lite model
  (`gemini-flash-lite-latest`). He types it in her CET window >
  Connection > Gemini, and Enter saves it while the game runs. To
  compare models, send one tiny request to her endpoint
  (`v1beta/openai/chat/completions`) with the key read from
  `r6/storages/CapriConstruct/settings.json` (`geminiKey`); never print
  the key.
- Pair her LLM calls in `redhttpclient-*.log` with the latest request,
  not the oldest open one: she starts a call only after the last one
  ended, and a failed call (`Gemini: HTTP 0`, "Gemini doesn't answer.
  Check your internet.") logs no response. Oldest-first pairing shifts
  every later wait (it once showed false 3680 s waits).
  `scripts/capri-status.py <game dir> <since HH:MM>` does this pairing
  and prints her volume and model settings and recent log lines, never
  her keys (read-only).
- Her loudness is her helper's `volumen` (CapriVoz `config.json`) times
  the per-line `volumen` the game sends: the Mod Settings voice slider
  `voiceVolume`, 0-150 (`Capri.Player2.reds` `body.volumen`). A product
  above 100 adds tanh drive. Keep the helper at 100 and let him use the
  slider: helper 140 at slider 100 was "very loud" in game.
- Removing a mod in Vortex can leave folders that hold only
  `.__folder_managed_by_vortex`. These are harmless markers and nothing
  loads from them.

## CET overlay key

- First launch shows "CET First Time Setup", and keyboard input to the
  game is blocked until a key is bound. CET reads keys only via raw input
  (`WM_INPUT`) and starts recording only when exactly one key is held in
  its own state, so a key it believes is still down leaves the button on
  "Binding...". Losing window focus resets that state.
- Writing the key directly skips the setup window. With the game closed
  (CET may rewrite the file), back up
  `bin/x64/plugins/cyber_engine_tweaks/bindings.json` and set
  `cet.overlay_key` to `VK << 48`: CET packs up to four key codes with the
  first in the top 16 bits (`VKBindings::EncodeVKCodeBind`). Backtick/tilde
  (VK_OEM_3, 0xC0) = 54043195528445952; Home (0x24) = 10133099161583616.
  The encoding comes from CET's source; confirm in game. If that key then
  does nothing, CET is not receiving raw keyboard input; investigate that
  rather than rebinding.
- Mods with their own menu don't need the overlay; `scripting.log` often
  names their key (Give Me Everything: F10).
- Steam Deck, no keyboard: the usual setup is CET on tilde/backtick, with a
  back grip mapped to that key in Steam Input (Home and F1 also come up).
  The first-time window often sticks on "Binding..." when the key comes
  from Steam Input, so write the key into `bindings.json` (game closed).
  The owner then maps the grip: Steam button > Controller settings > Edit
  Layout > Back Grips > L4 > the bumpers to the Keyboard tab > the ` key.
  The overlay uses the mouse: the right trackpad, clicked to click. An
  untouched layout has no per-game file under `Steam Controller
  Configs/<account id>/config/<appid>/`, so its back grips are free.
- If clicks miss the setup window's button or other overlay controls, fix
  display scaling first (`references/display-input-gpu.md`).
- Overlay key does nothing (or the setup window can't bind any key): look
  for phantom held keys before rebinding. CET starts a combination only
  while exactly one key is down in its own state (`VKBindings::RecordKeyDown`,
  `m_keyStates.count() != 1`), and it forgets held keys only when the game
  window loses focus. Run `DISPLAY=:0 scripts/xkeys-held.py --watch 120`
  (read-only XQueryKeymap logger), have the user focus the game and touch
  nothing: any key listed then is phantom. SRV07 2026-12-17: Keypad 4,
  Page Up, Pause and F14 (a key the laptop lacks) whenever the game had
  focus. Unplugging the USB mouse dongle left them; the SRV07 input reset
  (re-binds atkbd) cleared them and the overlay opened. Find the device by
  removing candidates one at a time; the user is not in the `input` group,
  so per-device key state is not readable.

## ChoomLink co-op with other mods

- ChoomLink (0.2.3) shows the other player through its own puppet
  records (`Character.CoopPuppet*`; `IsPuppetRecord` in
  `coop_vehicles.reds`) and syncs vehicles and quest state. An NPC that
  another mod spawns through DynamicEntitySystem or `exEntitySpawner`
  exists only in the game that spawned it, so each player sees only their
  own BT-7274 Titan. Say so before a co-op night; no setting changes it.
- Read a session from one machine. In the CoopNet log,
  `join: welcomed as player 1` means this machine joined; the host is
  player 0. `coop.log` in the CET `mods/coop` folder tells the session in
  words ("Joined the party", "A player left", "Couldn't reach the
  party"). CoopNet's `net, last 30 s` summaries count dropped pieces; a
  spike just before `disconnected from host` points at the link, not the
  mods.
- A two-button controller combo is clumsy on a Steam Deck. BT-7274's
  on-foot combo is: hold LB, click L3, and keep the click down 0.8 s to
  send BT home. Map the Deck's back buttons in Steam Input to the mod's
  keyboard keys (BT-7274: Keypad 9 call, Keypad 8 send home, Keypad 0
  orders). Its Codeware `Input/Key` handler reads keyboard keys whichever
  device is in use.
- BT-7274 refuses a call under a roof, while a BT is out, and for two
  minutes after BT has left. Check those before suspecting the binding.

## ChoomLink on a new machine ("ChoomLink is missing")

- Vortex deploys only ChoomLink's files. Its state is per machine, so a
  second machine with the same collection first boots like a new player:
  - `coop-settings.txt` in CET `mods/coop/`: the settings, plus
    `playerName`
  - `pfx/drive_c/users/steamuser/AppData/Local/CoopNet/profile.txt`:
    `key=value` lines, sorted. `name` is the player name, `stats` the
    play-stats answer, `board` the leaderboard answer ("1" yes, "0" no, missing
    = ask). Also `code` (this machine's friend code), `board_id` (its EOS
    Product User ID), `friends`, `recent` and `matchsave`.
- First-boot signature in `coop.log`, with the plugin otherwise healthy
  ("loaded, CoopNet plugin found", "players online" counting): `name: no name
  saved: asking (first boot without the launcher)`, then `play stats: not
  asked yet: asking`; the leaderboard question follows. They open one text
  box at a time at the main menu. If CET's First Time Setup is up as well,
  input is blocked, and the owner sees a main menu without the ChoomLink he
  knows.
- To make it match the reference machine, with the game closed and backups:
  - copy `coop-settings.txt`;
  - set the profile's `name`, `stats` and `board` to the reference values;
  - set CET's overlay key (`bindings.json`, see "CET overlay key").
  - Keep the machine's own `code`, `board_id`, `board_week`, `recent` and
    `matchsave`: the code and IDs belong to its own EOS login, and
    `matchsave` names a save slot.
- Friends: ChoomLink friends Steam friends automatically (`social.lua`;
  entries end in `::steam`). A second machine on the same Steam account picks
  up the host when he is online; there is no need to copy `friends`.
- `ChoomLink 0.2.7 is out` in `coop.log` is a notice only. Co-op needs the
  same version on every machine, so update all of them together, or none.

## Graphics settings file

`pfx/drive_c/users/steamuser/AppData/Local/CD Projekt Red/Cyberpunk 2077/UserSettings.json`:
`data[]` groups (`group_name` such as `/graphics/presets`,
`/graphics/raytracing`), each with `options[]` (`name`, `type`, `value`; a
`string_list` also carries `values`, and `index` is the position of `value`
in `values`, so set both). Find options by `name` across all groups. Edit
with the game closed and a backup, keeping the file's indentation and line
endings. VRAM-heavy options: `RayTracing` and the `RayTraced*` switches,
`TextureQuality` (`Low`/`Medium`/`High`). `QuickPresets` has no `values`
list. On 2026-11-09, `RayTracing` was set to false while the preset still
read `Ray Tracing Low`, and ray tracing was back on (preset `Custom`) after
the next session. Whether the game or the user turned it back on is
unknown. Re-read the file after each session, and tell the user to leave
the preset on Custom. `steam/scripts/steam-status.sh` warns when ray
tracing is on with a 615 driver.

The rest of the trim drifts too, unnoticed: by 2026-12-03 reflections,
fog, clouds and decals were back on Ultra and textures on High, with the
preset still Custom and the frame cap intact, so steam-status (ray tracing
and cap only) passed. Before re-trimming, compare every graphics option
with the `.steam-backup-*` files and the runbook's trim list
(`steam/docs/RUNBOOKS/operate.md`), and report which values reverted.
Edit in place rather than re-serializing: the file is 4-space JSON with
LF endings; inside each target option's block replace only its `"value"`
and `"index"` lines (`"index"` must not match `"default_index"`), then
re-parse and assert that only the target options changed.

Performance options (2026-11-09 set, for a heat-limited RTX 3060 Laptop at
1080p, DLSS Performance):

- Frame cap: `MaximumFPS_OnOff` (bool) and `MaximumFPS_Value` (int,
  10-240) in `/video/display`. The user wants the cap at the panel's
  refresh rate (144 on SRV07, set 2026-11-09); verify the refresh rate
  first (`hyprctl monitors all -j`: `refreshRate`, `availableModes`). A cap
  at or above the frame rate the GPU reaches cuts no heat. For heat, offer
  half the refresh rate (72: even pacing), never an arbitrary 60.
- In `/graphics/advanced`:
  - `ScreenSpaceReflectionsQuality`: Off/Low/Medium/High/Ultra/Insane
  - `VolumetricFogResolution`: Low-Ultra
  - `VolumetricCloudsQuality`: Off/Medium/High/Ultra
  - `MaxDynamicDecals`: Low-Ultra
  - `CascadedShadowsResolution`: Low/Medium/High
- `CrowdDensity` (`name_list`, Low/Medium/High) appears in both
  `/gameplay/performance` and `/graphics/performance`; set both.
- `VSync` has no `values` list (`UI-Settings-Video-QualitySetting-Off`);
  leave it.

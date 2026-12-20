---
name: strudel-offline-render
description: Use when rendering Strudel music offline. Pin, lint, wrap.
version: 0.1.0
author: Hermes Agent
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [strudel, music, godot, loops, headless, chromium]
---

# Strudel offline render (headless, sample-exact game loops)

## When to Use
Rendering strudel.cc-style pattern files to looping stems for a game (Godot AudioStreamInteractive /
AudioStreamSynchronized), or re-rendering after a pattern edit.

## Tool on SRV07
`~/.local/opt/strudel-render/` (README.md there has install + usage). Official npm packages pinned:
@strudel/core, mini, tonal, transpiler 1.2.6; @strudel/webaudio, superdough 1.3.0; playwright-core 1.65.1
(system /usr/bin/chromium); esbuild bundles `src/entry.mjs` -> `web/bundle.js`.

    node render.mjs lint   <file> --cycles 16            # exit 1 on any non-allowed sound
    node render.mjs render <file> --name dig --out DIR --bpm 108 --cycles 16 --passes 2 --seed N --jobs 5
    /usr/bin/python3 $REPO/tools/audio/lint_strudel.py <file>...   # the game repo's lint: exit 0 before any render

Run the game repo's lint before every render, not only render.mjs lint: it is the one tools/check.sh runs on every
game/audio/src/**/*.strudel.js (plan Task 7.1), so a pattern it fails never lands. Write each sound as s("...") or
sound("...") with one plain string literal: it fails a variable, an object key, a ${} part or "piano".s(), since it
cannot read their names.

## Rules (each learned the hard way)
- Strudel is AGPL: tool lives outside the game repo; only rendered audio and our own pattern files enter it.
- One labelled line per stem (`pad: ...`); solo = prefix the other labels with `_` (strudel.cc's mute).
- Seamless loop: schedule the loop's events for 2 passes in one OfflineAudioContext, keep the last pass,
  so reverb/delay tails wrap. Prove it: a 3-pass render's last pass must equal the 2-pass output (~-130 dBFS).
- Pick a BPM where 64 beats is a whole number of 128-frame render quanta. At 44.1 kHz: 100, 105, 108,
  120 work; 112 does NOT (1,512,000 = 11,812.5 quanta) and worklet voices (wavetable, shape) then differ
  between odd/even passes by up to -4 dBFS. 108 also makes every 16th a whole frame (6125).
- Never trust renderPatternAudio's length: ((end-begin)/cps)*sr truncates floats; build the context with
  an exact integer frame count and snap onsets to whole frames (+0.25 frame guard).
- Set maxPolyphony huge in offline mode: every event is "active" before rendering starts, so the default
  128 steals voices.
- superdough generates reverb IRs asynchronously: wait until every ConvolverNode has a buffer before
  startRendering. Keep room size/lp/dim constant per stem (one reverb per orbit, last params win).
- Seed Math.random in the page AND in the AudioWorklet scope (register a tiny worklet module). Expect
  repeat renders to match within 1 LSB, not bit-for-bit (release callbacks run on the main thread).
- `n` on a basic waveform means partials; use note(); `n().scale()` converts to note names (safe).
- Level trims: use `.postgain()` (applied last, linear incl. sends) so a trim is predictable without
  guessing; check the SUM of all stems at 0 dB peaks <= -1 dBFS, then LUFS with ffmpeg ebur128.
- Numpy preview mixing: never np.convolve a long signal with a long kernel (timed out); use cumsum.
- System numpy is /usr/bin/python3; the Hermes venv python has none.
- Do not pkill -f with a pattern that appears in your own command line: it kills the tool's shell.

## Sounds
Allowed: exactly the names in the repo's tools/audio/strudel_allow.txt (R1: sine, sawtooth, square, triangle, white,
pink, brown, crackle, user, the z_ ZzFX synths superdough registers, wt_vgame (AKWF CC0)). samples(...) and bank(...)
always fail; VCSL or uzu-drumkit names join the list one by one, each after a licence check.
Never write "strudel" into anything that ships (an OGG tag, a file name, credits text, a script's string or name): both
export scripts run tools/check_export.sh, which rejects a build whose unpacked bytes or decompressed scripts (string
constants and identifiers) hold the word in any letter case, and any compressed resource or nested archive but
imported font data.
uzu-drumkit is Unlicense but its `brk` folder is an Amen break: never allow-list it. Synth drums:
kick = sine note 29 + penv(38).pdecay(0.045) + decay(0.42); hats = white + hpf 8000 + decay 0.03;
clap = white bpf 1500 with .off(1/200) and .off(1/100) velocity copies.

## Godot import (per OGG stem)
loop on, loop_offset 0, bpm, beat_count 64, bar_beats 4; switch clips on next bar to SAME position.
Clips need not share a role set (a calm clip may have no arp). When real stems replace placeholders, delete every
placeholder a clip does not ship, with its `.import` and its licence row: a leftover keeps playing under the real music.

## Verify a delivery (before anyone listens)

A render child's numbers are claims. Check them independently, then hand over a path and a listening guide.
1. Copy stems, masters, patterns, preview, report and the child's helper scripts out of scratch into the project's
   gitignored `captures/<date>-music-<theme>/`: scratch is pruned after a day idle.
2. `ffprobe -v error -select_streams a:0 -show_entries stream=sample_rate,channels,duration_ts -of csv=p=0 <f>`
   on every WAV and OGG: the rate, 2 channels, and exactly beats x 60 / bpm x rate frames (64 beats at 108 BPM =
   1,568,000).
3. `/usr/bin/python3 scripts/check_loops.py --bpm <bpm> <wav>...`: exact length, peak, and a click-free seam (the
   last-to-first step must not exceed the largest step within 20 ms of the seam). Exit 1 on any FAIL.
4. Loudness and true peak of each full mix and the preview: `ffmpeg -hide_banner -nostats -i <f> -af
   ebur128=peak=true -f null - 2>&1 | grep -E '^\s+(I:|Peak:)'`.
5. Patterns: `/usr/bin/python3 $REPO/tools/audio/lint_strudel.py <patterns>` exits 0; grep for `soundfont` and URLs
   too, and check that no stem or tag holds the word strudel (`grep -l -a -i strudel` prints nothing). Keep Strudel's own
   code out of the game repo: `git ls-files | grep -v '\.strudel\.js$' | grep -i -E 'strudel|superdough|node_modules'`
   prints nothing.
6. Spectrogram of the preview: `ffmpeg -i preview.wav -lavfi "showspectrumpic=s=1400x520:legend=1:scale=log:fscale=log"
   spec.png`, then look at it: each section and layer entry where the timeline puts it, no silent gaps, no broadband
   vertical smears (clipping).
7. Give the listener the timeline in m:ss from the bar math (one 4/4 bar = 240 / bpm seconds), and note that laptop
   speakers drop sub bass. The checks prove the files are intact; only a listener judges the music.

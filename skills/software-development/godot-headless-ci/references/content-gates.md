# Content gates in GUT: banned terms and asset licences

Read this when a Godot project gates its shipped text (an IP rule's banned names) or its assets (a licence record) with GUT tests.
- The gates are test-only classes under `res://tests/support/`, with their tests under `res://tests/ip/`. `tests/` never ships when the export filter excludes it.
- Everything here was probed on Godot 4.7.2 with GUT 9.7.1.

## Which files a gate reads

- Walk `res://` with `DirAccess.get_files_at`/`get_directories_at`. Hidden files and folders are skipped by default. Godot neither imports nor exports them, so the walk matches what ships.
- Skip exactly what the export presets exclude (`exclude_filter="tests/*, addons/gut/*"`), plus the Gradle template:
  - `res://tests/`;
  - `res://addons/gut/` and any other vendored addon the presets exclude, each recorded in the third-party record. A first-party addon (your own plugin's GDScript and `plugin.cfg`) ships, so the scan reads it; never skip all of `res://addons/`;
  - `res://android/build/`: the generated Gradle template. The walk enters `.gdignore` folders (SKILL.md, Pitfalls).

  Compare each skip with its trailing `/`, so `res://addons/gutter/` and `res://android/buildx/` are still read.
- To see what a preset ships, run `godot --headless --path game --export-pack "<preset name>" <abs path>.zip` and list the zip. It needs no signing key, Gradle or templates. Scripts come out as `<name>.gdc` plus `<name>.gd.remap`.
  - Probed on 4.7.2: the exported `.godot/global_script_class_cache.cfg` and `.godot/uid_cache.bin` are filtered to the exported files. So a dev-only script that the release preset excludes may keep its `class_name`. Pin with a text scan that no shipped `.gd` file names the class, and load the script by path inside the dev branch.
  - Check a dev preset's pack too, as the positive control.
- Text scan: an extension allow-list, matched in any letter case, such as `gd tscn tres json cfg godot md txt csv svg gdshader gdshaderinc`. Include `svg`: an SVG is XML, and its `<text>` renders as visible text. Include the shader extensions: a `.gdshader` ships as source text, comments included.
- Pin every listed extension in-tree, with one literal path per extension through the path rule. Do not derive the paths from the constant: a mutant that drops any one extension must fail a test.
- Asset record: a file is an asset in either case:
  - its extension is listed, in any letter case (`ogg wav mp3 ttf otf png svg webp jpg jpeg tga bmp`);
  - a `<file>.import` sidecar sits beside it, whatever its extension.

  A sidecar is never an asset itself.
- Store text kept outside `res://` (`<repo>/store/`): read every file except hidden files and images (`png jpg jpeg webp gif`). Release notes then count in any format.
- A whole-suite run on a scratch copy must carry what the gates read outside `res://` (`store/`, the licence record under `docs/`). A copy of `game/` and `tools/` alone fails them, and no line says a file is missing: the record reads as empty (`docs/assets/LICENSES.md: no table`, `Expected [PACKED_STRING_ARRAY([])] to contain value`, `store/name.txt holds one line`), so it looks like a real gap. Copy every top-level entry but `.git`, or `git archive` the whole commit. One such copy gave 6 false failures in a 1,718-test suite (4 asset-record tests, 1 banned-terms file list, 1 export-presets test); the same files passed in the worktree.
- Every file a scan reads must be UTF-8 text with no NUL byte; a leading BOM is allowed. Anything else fails the test, naming the file.
  - A `.docx` or `.pdf` draft hides its text in a binary container, and UTF-16 puts a NUL between letters.
  - Godot's `Unicode parsing error` lines fail nothing (SKILL.md, Pitfalls), so check validity explicitly.
  - Check the bytes before decoding them. `get_string_from_utf8()`, and so `get_file_as_string()`, stops at the first NUL with no message: UTF-16 `ok` decodes to `o`. It also drops a leading BOM. Validating first also keeps a bad file's Unicode lines out of the log.
  - Check `FileAccess.get_open_error()` after `get_file_as_bytes()`. A file that cannot be opened returns an empty array, prints nothing, and would otherwise scan as empty text. The error resets to `OK` on the next successful read.
  - Strict UTF-8 (RFC 3629) in a GDScript loop costs about 45 to 70 ms per MB. Allowed lead bytes are C2 to F4. The second byte's range is A0-BF after E0, 80-9F after ED, 90-BF after F0, 80-8F after F4, and 80-BF otherwise; later bytes are 80-BF. A BOM is then a valid sequence and needs no special case. Pin each bound with test bytes on both sides of it (`e0a080` valid, `e09fbf` not), written under `user://` at run time; otherwise its off-by-one mutant survives.

## Matching banned terms

Catch honest variants: letter case, plurals, separators and identifiers. Do not chase deliberate evasion: homoglyphs, zero-width characters, leetspeak. These patterns were probed in GDScript's `RegEx`.

- Phrases:
  - Join the listed words with `(?:[\s\p{Zs}_#-]|\\[nrt])*`: any whitespace including U+00A0, `_`, `-`, `#` (a comment wrapped onto a new `#` line, a hashtag), a `\n`, `\r` or `\t` escape as a GDScript or JSON string holds it, or nothing. So `NightCity`, `black-ice`, `Night\nCity` (escape) and `night #city` hit.
  - Start the first word at the word edge below (`START`), and give the last word no right edge. So `TheNebula`, `#nebula`, `nebulas` and `Cyberpunk2077` hit, while a longer first word stays clean: `planet runner`, `midnight city`. Without the left edge a project's own vocabulary (a botnet system) hits.
  - Wrap each word in `(?i:...)` and keep the edges and the join outside it. A global `(?i)` makes the hump lookarounds case-insensitive, so every letter pair becomes an edge.
  - A phrase whose last word runs on can still hit an innocent word: `machine Godot` gives `machine god`. Name such false hits with their rewording (`machine in Godot`).
  - A join that crosses a line (whitespace, `-`, `#`, a `\n` escape) pairs the last word of one line with the first word of the next. Check the project's own vocabulary for such pairs and name them too: a line ending in `near-black` above one starting with `ice-blue` gives `black ice`, in a Markdown list, a wrapped `#` comment and a `\n`-joined string alike.
  - Name the limits too: a phrase split across concatenated string literals, joined by `.` or `/` (adding those flags sentence breaks and `res://` paths), or wrapped across comment lines whose marker is not `#`: `//`, `;` (ConfigFile), `>` (a Markdown quote) or ` * ` (a block comment).
  - List a one-word name split at its join (`cyber punk`), so `Cyber-Punk` and `Cyber Punk` hit too.
- Words (common words banned as names): an optional plural `s` between word edges. An edge is the text's start or end, any character but a letter or digit (`_` and `-` included), or a camelCase hump.
  - `HUMP = (?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])`
  - `START = (?:(?<![A-Za-z0-9])|(?<=\\[nrt])|HUMP)`, `END = (?:(?![A-Za-z0-9])|HUMP)`. The escape lookbehind makes `\n`, `\r` and `\t` escapes left edges: without it, a left edge loses `Status:\nnight city` and `ok\tfleet`, because the escape's letter sits right before the word.
  - The pattern is `START + "(?i:" + word + "s?)" + END`: case-sensitive edges around a case-insensitive word.
  - Hits: `ARCHIVES`, `fleet_size`, `PAGE_YARD`, `ArchiveTab`, `UIArchive`, `JunkYard`.
  - Clean: `backyard`, `BACKYARD`, `archived`, `yardstick`, `shipyards`, `fleeting`.
  - Test the all-caps clean forms: a hump mutant `(?=[A-Z])` survives without them.
- Script ranges (a ban on a writing system): one character class built from the list's `\x{...}-\x{...}` ranges. One hit per character, named by code point (`japanese U+30CD`).
  - Escaped characters hit too: a `\uXXXX` escape (Python's `json.dump` writes one by default) and an XML or HTML reference, `&#DDDD;` or `&#xHHHH;`. Match the escapes with their own regex, `\\u([0-9A-Fa-f]{4})|&#xX;|&#([0-9]{1,7});`, and compare each code point with the ranges as numbers. Then each escape is one hit, the raw characters keep theirs, and no lone surrogate (`\ud83d`) is turned into a string for the regex.
- One hit per match, named as the list spells the term. Pin the wording with one assertion: a gate's failure message is what a later reader acts on.

## Avoided licences

Fail a licence cell on any of these, case-insensitive:
- `cc(?:[^a-z0-9]+(?:by|nd))*[^a-z0-9]+(?:sa|nc)`: a CC code with an SA or NC element, in any element order or separator (`CC BY-NC-SA 4.0`, `cc_by_sa`, `CC ND-NC 1.0`). `USA`, `NCSA` and `CC BY 4.0 (USA)` do not match.
- `share[^a-z0-9]*alike` and `non[^a-z0-9]*commercial`: the same, spelled out.
- `\b(?:none|unknown)\b`: no licence, as whole words, so `nonexclusive` passes.

These pass: `CC0`, `CC BY 4.0`, `OFL-1.1`, `MIT`, `Unlicense`, `own work`, `public domain`.

Take the avoided set from the project's research, not from a plan's summary of it: a summary can drop a whole class, such as non-commercial.

## The record's tests

- Parse the Markdown table by its header names.
- Test that:
  - every asset has a row;
  - every row's file exists, and its `HashingContext.HASH_SHA256` matches;
  - `made with` and `licence` are filled in;
  - `checked` is a `YYYY-MM-DD` date;
  - no licence is an avoided one.
- The row lands in the same commit as its file.

## Pinning the rules in-tree

- Put each path or name decision in a pure static helper and check it against a table of literal names: `scans(path) -> bool`, `is_asset(file, listing) -> bool`, `is_avoided_licence(text) -> bool`. Commit no image or sound fixtures for these: Godot imports what it can under `res://tests/`, which adds `.import` files to commit.
- Test that the walk lists a few known project files, one of them in a subfolder. Without that, an empty or non-recursive walk leaves "no hits" green.
- A rule about a folder the tree lacks (`store/`, `android/build/`) survives every in-tree mutant. Either give the folder a real placeholder file and pin its path, which also exercises the default path, or plant files in mutation copies (`test-driven-development`).
- Write any probe file a test needs at run time under `user://`, and delete it afterwards.

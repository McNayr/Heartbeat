# Herdr theming and layout pitfalls

Learned on SRV07 (Omarchy/Hyprland, herdr-app 0.1.13). Source of truth stays
`~/.config/herdr-app/AGENTS.md`; this file records what that guide does not say.

## Layout look keys (root node of `layouts/<name>.json`)

- `theme` (preset `graphite|ink|moss|paper`, a `themes/<name>.json` name, or
  `{light, dark}`), `colors` {name: #rrggbb}, `font`, `font_size`, `ui_font`,
  `terminal_padding` [v, h], `terminal_opacity` 0..1, `background`,
  `divider`, `preview` (`layouts/<name>.svg`, 320x200 viewBox works).
- Only the root's look applies today (per-block look not implemented).
- `background` accepts: a theme color name, `#rrggbb[aa]`,
  `{"gradient": [c1, c2], "angle": n}` with EXACTLY TWO stops (three stops ->
  `data did not match any variant of untagged enum Background`), or
  `{"image": "backgrounds/x.png", "fit": "cover"|"contain"}` relative to the app home.
- Pane frame (`content.pane` of the `tab: active` block): `gap`, `radius`,
  `background` (alpha colors OK, e.g. `#040b0de6`), `border`, `focus`,
  `shadow` sm|md|lg, `lone`, `header {content.mod, height, position, reveal}`.
- `terminal_opacity` < 1 lets the pane/layout background show through the
  terminal; combine with a translucent pane background to reveal a layout image.

## Theme files (`themes/<name>.json`)

`{background, foreground, selection, cursor?, ansi[16], colors?}` all `#rrggbb`.
`colors` overrides panel names: background, canvas, chrome, surface, popover,
raised, hover, selected, border, input, foreground, muted, dim, accent,
accent_foreground, solid, solid_foreground, ring, selection, working, blocked,
done, idle, unknown. New theme files are picked up live (no restart):
`herdr-app do app.theme '{"name":"x"}'` succeeded right after writing one.

Precedence: theme picker (`app.theme`, stored as a pick in
`layouts/.state/<layout>.json`) > layout root `theme` > settings.json. A pick
made once keeps winning over later layout-file edits; change it with the
picker/`app.theme` again. Never edit `layouts/.state/*`.

## Fonts

Drop `.ttf/.otf` into `~/.config/herdr-app/fonts/` (or a mod's `fonts/`); they
load at start and on the next look change. Terminal fonts need glyph coverage
(keep a Nerd Font for the terminal; use display fonts for `ui_font`).

## Applying and seeing changes

- File edits apply live, but if a shot looks unchanged, first confirm the
  window is actually rendering (see SKILL.md verify loop). When in doubt
  `layout.switch` to `main` and back to the clone to re-apply the look.
- `layout.clone` switches to the clone immediately and copies `.state` clicks
  (e.g. `panel.hidden`). `cloned_from` is recorded in the file.

## This machine's personal Herdr files (2026-11)

- `layouts/cyberpunk.json` (+ `cyberpunk.svg` preview): clone of `main`,
  square panes, cyan focus, Rajdhani UI font, JetBrainsMono Nerd Font terminal,
  background image `backgrounds/nebula-grid.png`, translucent sidebar/panes.
- `themes/nebula.json` (teal/cyan Breach-Protocol palette: accent #5ee9f5,
  teal #0abdc6, ICE red #ff2e52, mint done #1fe8b0) and `themes/cyberpunk.json`
  (Cyberpunk-2077 yellow #fcee0a accent, cyan working, red blocked).
- `backgrounds/make-nebula-grid.py` regenerates the hex-matrix PNG (PIL, seeded).
- `fonts/Rajdhani-{Regular,Medium,SemiBold,Bold}.ttf` (OFL, from google/fonts).

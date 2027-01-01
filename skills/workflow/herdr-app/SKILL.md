---
name: herdr-app
description: Use when driving or theming Herdr app or hc. Verify files.
version: 0.1.1
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [herdr, herdr-app, hc, herdr-core, terminal, layout, theme, mods]
---

# Herdr app (`herdr-app`) + herdr-core (`hc`)

## When to Use

The user mentions Herdr, `herdr-app`, `hc`, Herdr layouts/themes/keys/mods,
or wants agents/terminals shown or driven in the Herdr window. Not for the
legacy `herdr` TUI (see `devops/herdr`). Load `references/theming.md` for
look changes, `references/hc-manual.md` for agent orchestration.

Current-generation Herdr: `herdr-app` is the window (spaces, tabs, panes,
layouts, mods); `hc` runs every terminal and agent and keeps them alive.
This is NOT the legacy `herdr` TUI (`w1:p1` ids, `HERDR_ENV=1`); that one is
covered by the separate `devops/herdr` skill. The whole app UI is files under
`~/.config/herdr-app` and the window follows edits within a second.

## Read first, every time

- `~/.config/herdr-app/AGENTS.md` is the installed guide for THIS version
  (rewritten on every start, never edit). `herdr.d.ts` / `gpui-kit.d.ts` beside
  it are the mod API truth. Re-read when the app version changes.
- Verbatim manuals (refresh with `herdr-app --skill` / `hc --skill`):
  `references/herdr-app-manual.md`, `references/hc-manual.md`.
- Theming/layout pitfalls and this machine's custom files: `references/theming.md`.

## Inspect before acting

```sh
herdr-app status      # layout, focus, overlays, zoom, file/mod errors
herdr-app ls          # spaces > tabs > terminals (pane ids)
herdr-app commands    # every command + required args (works without a window)
ls ~/.config/herdr-app/*.error 2>/dev/null   # layout/keys/settings/programs rejects
```

Never launch bare `herdr-app` to inspect (it opens/raises the window); never
stop/restart the user's app or core; never automate pointer/keys or switch
Hyprland workspaces on the real display.

## Change things

- Commands: `herdr-app do <cmd> --key value` or one JSON object
  (`herdr-app do layout.switch '{"name":"main"}'`). Target ids are strings.
- Shipped layouts/mods are read-only (restored on restart; edits moved to
  `<name>-edited`). Clone first: `layout.clone {name, as}`, `mod.clone {name, as}`.
- Look (fonts, theme, colors, sounds) for the shipped `main` layout: `settings.json`.
  Structure, pane frames, gradients/images, custom fonts: edit a cloned layout.
- Mods: `mods/<name>/main.js` (+ `mod.json`), gpui-kit JS, no DOM/HTML/setTimeout.
  After every change: `herdr-app check ~/.config/herdr-app/mods/<name>`.

## Verify loop (do not skip)

1. Edit file -> `sleep 1.5` -> `ls ~/.config/herdr-app/*.error` -> `herdr-app status`
   (`errors: []`). A still-working screen is not proof; a reject keeps the
   last good version and writes `<name>.error`.
2. `herdr-app shot "$TMPDIR/x.png"` then look at it with vision_analyze.
   It returns the LAST RENDERED frame: if the Herdr window is on a non-active
   Hyprland workspace it does not render, so two shots are byte-identical
   (`md5sum`) and stale. Check `hyprctl activeworkspace -j` / `hyprctl clients -j`;
   if hidden, report that the files were accepted and ask the user to look
   rather than claiming or denying a visual result.
3. Escape hatch for the user: `ctrl-alt-shift-escape` resets to `main`.

## Agents and terminals (`hc`)

Use `hc` for orchestration that need not change the screen (`hc run --bg
--name x ...`, `hc wait`, `hc read`, `hc send`); use `herdr-app do tab.new /
space.new` only when the user should SEE a new tab/space. Details in
`references/hc-manual.md`.

- `tab.new` / `space.new` print `{"space","tab","terminal"}`; `focus false`
  adds it without changing the space the operator is looking at;
  `agent.focus --terminal tN` shows an existing terminal (its space and tab);
  `space.close --id <sp> --confirmed true` ends that space's terminals.
- Never use their `task` argument for a program herdr-app does not know:
  it appends `task` to `argv` as a positional argument (`hermes-hb "<task>"`
  then fails: "… is not a `hermes` command"). To start Hermes with a first
  message, use `--argv '["hermes-hb","chat","-q","<message>"]'`. On a real
  TTY, `hermes chat -q` seeds the first turn of an interactive session that
  stays open.
- A fresh terminal shows `app: null` for a few seconds before herdr-app detects
  the Hermes in it. Code that decides "no agent in this space, so start one"
  must remember its own recent starts, or a second request (a double click, a
  retry) starts a second agent: `heartbeat-console/scripts/lanes.py` records
  each start for 90 s (`$XDG_RUNTIME_DIR/heartbeat-console/lane-starts.json`)
  and serializes resumes with an flock.
- `herdr-app ls` / `do` also work from a systemd user unit (they talk to
  `~/.config/herdr-app/herdr-app.sock`; HOME, PATH and XDG_RUNTIME_DIR are
  enough), and `ls` answers in ~4 ms.
- Throwaway test: `space.new --name <x>-probe --focus false`, run your
  `tab.new` calls into it, then `space.close` it. Nothing the operator sees
  changes, and `hc ls` loses only the probe terminals.

## Integrating with hc from other tools (dashboards, sources, scripts)

- Read herdr-core, not the legacy server: the live state is behind
  `$XDG_RUNTIME_DIR/herdr-core/default.sock` (JSON-RPC 2.0: `server.status`,
  `terminal.list {all}`, `terminal.get`, `terminal.read {lines}`,
  `events.subscribe`) or `hc ls` / `hc get <t>` / `hc read --lines N <t>`,
  which print JSON when piped. The legacy `herdr` socket
  (`~/.config/herdr/herdr.sock`) only knows workspaces created through the
  legacy CLI, so a tool that reads it shows an empty or stale Herdr even while
  the operator's terminals are busy. If both exist, hc is primary and legacy a
  fallback; confirm which is live with `hc server status` and
  `ss -xlp | grep -i herdr` before trusting either.
- Status is program-reported (OSC 7501: idle/working/done/blocked/error).
  A terminal whose program does not emit it (plain shells, agents without the
  hook) shows `null`: surface it as `unknown`, never as idle, and never infer
  state from screen text.
- Smoke-test an integration with a throwaway terminal:
  `hc run --bg --rm --no-notify --name <tool>-smoke -- sleep 40` appears in
  `hc ls` within ~2 s and removes itself on exit. Close only terminals you
  created; never touch the operator's terminals or `hc server stop`.
- `hc run` parents the new terminal to the terminal it is started from
  (`HC_TERMINAL_ID`): it types notes into that parent and ends when the
  parent's program ends unless `--outlive-parent`. Everything started inside a
  pane inherits that identity: a Hermes pane's terminal tool (the client env is
  passed through) and daemons launched from a pane, such as a gateway that
  `hermes update` relaunched there. A tool that starts jobs for someone else
  passes `--no-parent --no-notify --outlive-parent` (or an explicit
  `--parent`); a long-lived service starts under `systemd-run --user` (fresh
  environment) or with `HC_*`/`HERDR_*` stripped.
- `hc get <t> --json` carries `labels` (`herdr.space`, `herdr.tab`, `where`,
  plus your own `--label k=v`) along with `template`, `argv` and `exit_code`;
  `hc ls --json` rows do not, so find labelled jobs with `hc get`.
- Messaging running agents from a script (a mode switch, a broadcast): list
  them with `hc ls --json`. Each row's id is `address` (such as `t3f`; there
  is no `id` key); rows also carry `agent` (such as
  `hermes` or `bash`), `where` (space / tab), `cwd`, `status` and `turn`;
  `done` means idle after a turn. `cwd` is only where the pane started:
  Hermes panes start in `$HOME` and reach projects through absolute paths.
  So map an agent to its project by the space in `where` (one space per
  project), never by `cwd`. Gate every send on the status you routed for:
  `hc send --if idle <t> "…"` or `hc send --if working <t> "…"`. A refused
  gate means the status moved, so re-read it and route again. Never send to
  `blocked`: a person must answer, and `--force` would type into the dialog.
  Name the agent to the operator instead.
- Answer a blocked Hermes approval for the operator only when he names the
  terminal and the choice himself. He wants to approve from whichever surface
  he is in: the pane, the Console, or the orchestrator. Relay his choice as one
  key press after these checks, never as typed text:
  1. `hc get <t>` still shows `blocked`.
  2. `hc read --lines 0 <t>` shows the approval panel for the command he named.
  3. Find his choice's position among the options that panel lists. Hermes
     binds 1-9, 0 to them in order, so the digit for deny depends on the panel.
  4. Press `hc keys <t> <digit>`.
  5. Re-check `hc get` until the terminal leaves `blocked`.

  Refuse if any check fails. Confirm the sequence on a throwaway Hermes
  terminal before a script relies on it. Choice sets:
  `skill_view(name='hermes-agent', file_path='references/approvals.md')`.
- A working Hermes handles typed text according to its profile's
  `display.busy_input_mode`. In the default profile that is `interrupt`, so
  a plain message redirects the run. To reach a working Hermes without
  interrupting it, send `/steer <text>` (alias `/s`): it lands after the next
  tool call, ahead of anything queued. Idle agents get plain text. Confirm
  both paths on a throwaway Hermes terminal before a script relies on them.

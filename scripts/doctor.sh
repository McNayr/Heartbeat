#!/usr/bin/env bash
# Heartbeat doctor: one read-only check of every part of this kit, with the next
# step for anything missing. Parts you chose not to set up show as "skip".
#   scripts/doctor.sh      (or: hb doctor)
# Exit 1 only when the core (the kit itself) is broken.
set -uo pipefail
KIT="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
ok=0 todo=0 skip=0 fail=0 wsl=0
line() {  # state, part, text
  printf '%-5s %-17s %s\n' "$1" "$2" "$3"
  case "$1" in ok) ok=$((ok + 1)) ;; todo) todo=$((todo + 1)) ;; skip) skip=$((skip + 1)) ;; fail) fail=$((fail + 1)) ;; esac
}
have() { command -v "$1" >/dev/null 2>&1; }
answers() { curl -fsS --max-time 2 "$1" >/dev/null 2>&1; }
quiet() { "$@" >/dev/null 2>&1; }
# WSL: the Windows C: drive as Ubuntu sees it (tests point this at a fake one)
WIN_DRIVE="${DOCTOR_WIN_DRIVE:-/mnt/c}"
on_windows_side() { case "$1" in "$WIN_DRIVE"/*) return 0 ;; esac; return 1; }
# WSL only: prints the path of a copy that exists only on the Windows side, and returns 0. An Ubuntu copy
# returns 1. It only checks that files exist: a Windows program is never run, so nothing on Windows is started.
winhit() {  # names...
  local n p d
  [ "$wsl" = 1 ] || return 1
  for n in "$@"; do
    p="$(command -v "$n" 2>/dev/null)" || continue
    [ -n "$p" ] || continue
    if on_windows_side "$p"; then printf '%s\n' "$p"; return 0; fi
    return 1   # an Ubuntu copy comes first on PATH
  done
  local IFS=:
  for d in $PATH; do
    on_windows_side "$d" || continue
    for n in "$@"; do
      if [ -f "$d/$n" ]; then printf '%s\n' "$d/$n"; return 0; fi
    done
  done
  return 1
}
# An agent that runs inside Ubuntu: on WSL a copy reached through /mnt/c does not count. Checks every PATH folder,
# so a Windows copy listed first does not hide an Ubuntu copy later on PATH.
have_ubuntu() {  # name
  local IFS=: d
  [ "$wsl" = 1 ] || { have "$1"; return; }
  for d in $PATH; do
    [ -x "$d/$1" ] || continue
    on_windows_side "$d" || return 0
  done
  return 1
}

printf 'Heartbeat doctor: %s\n\n' "$KIT"

# This computer
case "$(uname -s)" in
  Darwin) line ok system "macOS $(sw_vers -productVersion 2>/dev/null)" ;;
  Linux)
    name="$( (. /etc/os-release 2>/dev/null && printf '%s' "${PRETTY_NAME:-Linux}") || printf 'Linux')"
    case "$(uname -r)" in
      *[Mm]icrosoft-standard* | *WSL2*)
        line ok system "Windows (WSL 2): $name"
        wsl=1
        case "$KIT" in
          /mnt/*) line todo windows-files "the kit is on the Windows drive: move it into your Linux home, e.g. ~/Projects/Heartbeat (much faster, and file permissions work there)" ;;
        esac ;;
      *[Mm]icrosoft*) line todo system "Windows (WSL 1): Heartbeat needs WSL 2; in PowerShell: wsl --set-version <distro> 2" ;;
      *) line ok system "$name" ;;
    esac ;;
  MINGW* | MSYS* | CYGWIN*) line fail system "Windows without WSL: Heartbeat runs inside WSL's Ubuntu (README: Get started)" ;;
  *) line ok system "$(uname -s)" ;;
esac

# The kit itself
missing=""
for t in bash git python3 rg curl; do have "$t" || missing="$missing $t"; done
if [ -n "$missing" ]; then line fail tools "missing:$missing (SETUP.md step 1)"; else line ok tools "bash, git, python3, rg, curl"; fi
if have python3 && ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
  line fail python "$(python3 --version 2>&1) is too old: 3.11 or newer (macOS: Homebrew's python3 first in PATH; Ubuntu: 24.04 or newer)"
fi
if [ -z "${HEARTBEAT_HOME:-}" ]; then
  line todo HEARTBEAT_HOME "not set: add export HEARTBEAT_HOME=\"$KIT\" to ~/.zshrc or ~/.bashrc (SETUP.md step 2)"
elif [ "$(cd "$HEARTBEAT_HOME" 2>/dev/null && pwd)" != "$KIT" ]; then
  line todo HEARTBEAT_HOME "points to $HEARTBEAT_HOME, but this kit is $KIT"
else
  line ok HEARTBEAT_HOME "$KIT"
fi
if HEARTBEAT_HOME="$KIT" quiet "$KIT/scripts/self_test.sh"; then line ok self-test "PASSED"; else line fail self-test "failing: run scripts/self_test.sh to see why"; fi
case ":$PATH:" in
  *":$HOME/.local/bin:"*) line ok PATH "~/.local/bin is on PATH" ;;
  *) line todo PATH "add export PATH=\"\$HOME/.local/bin:\$PATH\" to ~/.zshrc or ~/.bashrc" ;;
esac
if have hb; then line ok hb "$(command -v hb)"; else line todo hb "ln -sf \"$KIT/bin/hb\" ~/.local/bin/hb (SETUP.md step 3)"; fi
# Updates (scripts/update_check.sh; read-only here: the last result, no download)
if [ -x "$KIT/scripts/update_check.sh" ]; then
  if ! git -C "$KIT" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    line todo updates "this copy is not a git clone, so it cannot update itself (README: Updates)"
  else
    case "${HEARTBEAT_AUTO_UPDATE:-on}" in
      on | ON | On | 1 | yes | true | auto) pol="automatic at startup" ;;
      off | OFF | Off | 0 | no | false | never) pol="startup check off" ;;
      *) pol="startup only reports" ;;
    esac
    st="${XDG_STATE_HOME:-$HOME/.local/state}/heartbeat-kit/update-check"
    last=""
    if [ "$(sed -n 's/^kit=//p' "$st" 2>/dev/null)" = "$(cd "$KIT" && pwd -P)" ]; then
      last="$(sed -n 's/^result=//p' "$st" 2>/dev/null | cut -c1-110)"
    fi
    case "$last" in
      *"could not"* | *"same lines"* | *"in the way"* | *"unsaved edits"* | WARN*) line todo updates "$pol; last check: $last" ;;
      *) line ok updates "$pol; ${last:+last check: $last; }hb update checks now" ;;
    esac
  fi
fi
n="$(grep -Eo '\./projects/[A-Za-z0-9._-]+\.md' "$KIT/PROJECTS.md" 2>/dev/null | sort -u | wc -l | tr -d ' ')"
if [ "$n" -gt 0 ]; then line ok projects "$n registered"; else line todo projects "none yet: PROJECTS.md shows how to add one"; fi

# Agents
agents="" winagents=""
# A copy that exists only on the Windows side (through /mnt/c) is not an Ubuntu agent. Hermes is not listed as a
# Windows agent to install: a Windows Hermes needs no second install (see the Hermes line below).
for a in codex claude hermes gemini; do
  if winhit "$a" >/dev/null; then
    [ "$a" = hermes ] || winagents="$winagents $a"
  elif have "$a"; then agents="$agents $a"; fi
done
if [ -n "$agents" ]; then line ok agents "found:$agents"
elif [ -n "$winagents" ]; then line todo agents "only a Windows copy of:$winagents. Heartbeat needs the Ubuntu copy: install it inside Ubuntu (SETUP.md step 1)"
elif winhit hermes hermes.exe hermes.cmd >/dev/null; then line todo agents "none found: install Codex or Claude Code inside Ubuntu (SETUP.md step 1)"
else line todo agents "none found: install Codex, Claude Code or Hermes"; fi
unlinked=""
if have_ubuntu claude && [ ! -e "$HOME/.claude/skills/heartbeat" ]; then unlinked="$unlinked claude"; fi
if have_ubuntu codex && [ ! -e "$HOME/.codex/skills/heartbeat" ]; then unlinked="$unlinked codex"; fi
if [ -n "$unlinked" ]; then line todo skill-links "not linked for:$unlinked (scripts/install_runtime_links.sh)"
elif [ -z "$agents" ] && ! have_ubuntu claude && ! have_ubuntu codex && winhit claude codex >/dev/null; then
  line todo skill-links "no Ubuntu copy of Claude Code or Codex yet: install one inside Ubuntu (SETUP.md step 1)"
elif quiet "$KIT/scripts/install_runtime_links.sh" --check; then line ok skill-links "Heartbeat skill linked for each agent found"
else line todo skill-links "drifted: scripts/install_runtime_links.sh"; fi
if have_ubuntu codex || have_ubuntu claude; then
  if quiet "$KIT/agents/install_agents.sh" --check; then line ok agent-catalogs "installed"
  else line todo agent-catalogs "agents/install_agents.sh (optional)"; fi
else
  line skip agent-catalogs "for Claude Code or Codex"
fi

# Hermes
if hp="$(winhit hermes hermes.exe hermes.cmd)"; then
  line skip hermes "Windows has Hermes ($hp). It works there on its own, and nothing needs a second install. Heartbeat's copy in Ubuntu waits: skip today (optional: SETUP.md step 4)"
elif have hermes; then
  gaps=""
  quiet "$KIT/integrations/hermes/install_heartbeat_skill.sh" --check || gaps="$gaps integrations/hermes/install_heartbeat_skill.sh;"
  quiet "$KIT/integrations/hermes/install_opsec_skill.sh" --check || gaps="$gaps integrations/hermes/install_opsec_skill.sh;"
  quiet "$KIT/integrations/hermes/install_program_status_plugin.sh" --check || gaps="$gaps integrations/hermes/install_program_status_plugin.sh;"
  have hermes-hb || gaps="$gaps link integrations/hermes/bin/hermes-hb into ~/.local/bin;"
  if [ -z "$gaps" ]; then line ok hermes "skills, plugin and hermes-hb in place"; else line todo hermes "run:$gaps"; fi
  if quiet "$KIT/skills/install_skills.sh" --check; then line ok hermes-skills "installed"
  else line todo hermes-skills "skills/install_skills.sh (optional)"; fi
else
  line skip hermes "not installed (optional: SETUP.md step 4)"
fi

# Herdr
if hp="$(winhit hc hc.exe)"; then
  line skip herdr "Windows has Herdr ($hp). Heartbeat's Herdr roles wait until they are tested on Windows. Nothing needs a second install: skip today (optional: SETUP.md step 5)"
elif have hc; then
  if quiet "$KIT/integrations/herdr/install_herdr_templates.sh" --check; then line ok herdr "templates installed"
  else line todo herdr "integrations/herdr/install_herdr_templates.sh"; fi
else
  line skip herdr "not installed (optional: SETUP.md step 5)"
fi

# Console and orchestrator
url="http://127.0.0.1:${HEARTBEAT_CONSOLE_PORT:-8787}"
dist="$KIT/console/frontend/dist"
cu="$KIT/scripts/console_update.sh"
port="${HEARTBEAT_CONSOLE_PORT:-8787}"
# What the Console needs: on Windows always shown, elsewhere once it is built.
if [ "$wsl" = 1 ] || [ -f "$dist/index.html" ]; then
  if ! problem="$(bash "$cu" --node 2>/dev/null)"; then
    line todo console-node "$problem. Fix: ask your agent \"install Node.js 22.12 or newer inside Ubuntu for the Heartbeat Console\" (SETUP.md step 1)"
  elif ! have uv; then
    line todo console-node "uv is missing. Fix: ask your agent \"install uv for the Heartbeat Console\" (SETUP.md step 1)"
  else
    line ok console-node "Node.js and uv are ready"
  fi
  if answers "$url/api/health"; then
    line ok console-port "the Console is answering on port $port"
  elif python3 -c 'import socket, sys
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", int(sys.argv[1])))' "$port" 2>/dev/null; then
    line ok console-port "port $port is free"
  else
    line todo console-port "another program is using port $port, so the Console cannot start. Fix: restart the computer, then type hb console"
  fi
fi
# A working build: the page and every script and style it names are there.
broken=""
if [ -f "$dist/index.html" ]; then
  for f in $(grep -Eo '/assets/[A-Za-z0-9._-]+' "$dist/index.html"); do
    [ -f "$dist$f" ] || broken=1
  done
fi
if [ ! -f "$dist/index.html" ]; then
  line skip console "not built (optional: SETUP.md step 6)"
elif [ -n "$broken" ]; then
  line todo console "its pages are incomplete. Fix: ask your agent \"rebuild the Heartbeat Console pages\""
elif bash "$cu" --status 2>/dev/null; then
  line todo console "an update is not finished. Fix: type hb update (details: ${XDG_STATE_HOME:-$HOME/.local/state}/heartbeat-kit/console-update.log)"
elif answers "$url/api/health"; then
  line ok console "up at $url"
else
  line todo console "built but not running. Fix: type hb console"
fi
ph="$HOME/.hermes/profiles/orchestrator"
if [ -d "$ph" ]; then
  gaps=""
  grep -q '^API_SERVER_ENABLED=true' "$ph/.env" 2>/dev/null || gaps="$gaps API_SERVER_ENABLED=true in .env;"
  grep -q '^API_SERVER_KEY=.' "$ph/.env" 2>/dev/null || gaps="$gaps API_SERVER_KEY in .env;"
  grep -Eq '^[[:space:]]*standalone:[[:space:]]*true' "$ph/config.yaml" 2>/dev/null || gaps="$gaps gateway.standalone: true;"
  grep -Eq '^[[:space:]]*dispatch_in_gateway:[[:space:]]*false' "$ph/config.yaml" 2>/dev/null || gaps="$gaps kanban.dispatch_in_gateway: false;"
  oport="$(sed -n 's/^API_SERVER_PORT=//p' "$ph/.env" 2>/dev/null | tail -n 1)"
  if [ -n "$gaps" ]; then line todo orchestrator "missing:$gaps (SETUP.md step 7)"
  elif answers "http://127.0.0.1:${oport:-8643}/health"; then line ok orchestrator "gateway up on 127.0.0.1:${oport:-8643}"
  else line todo orchestrator "set up but not running: hb console starts it"; fi
else
  line skip orchestrator "no orchestrator profile (optional: SETUP.md step 7)"
fi

# Vault brain
vb="$(python3 "$KIT/integrations/obsidian/check_obsidian.py" --json 2>/dev/null | python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
except ValueError:
    print("error"); sys.exit()
checks = d.get("checks", [])
rows = {c["check"]: c["state"] for c in checks}
left = sum(c["state"] == "todo" for c in checks)
app_win = any(c["check"] == "Obsidian app" and c.get("where") == "windows" for c in checks)
vault_win = any(c["state"] == "windows" for c in checks)
if d.get("ready"): print("ready")
elif vault_win and left == 0: print("windows")
elif app_win and left == 1 and rows.get("Vault") == "todo": print("windows")
elif rows.get("Obsidian app") == "todo" and rows.get("Vault") == "todo": print("none")
else: print("todo %d" % left)' 2>/dev/null)"
case "$vb" in
  ready) line ok vault-brain "Obsidian and the vault are ready" ;;
  none) line skip vault-brain "no Obsidian or vault yet (optional: SETUP.md step 8)" ;;
  windows) line skip vault-brain "Obsidian is on Windows. Nothing needs a second install. Its vault's plugins and notes are checked in Obsidian on Windows, not from Ubuntu (optional: SETUP.md step 8)" ;;
  todo*) line todo vault-brain "${vb#todo } step(s) left: python3 integrations/obsidian/check_obsidian.py" ;;
  *) line todo vault-brain "check failed: python3 integrations/obsidian/check_obsidian.py" ;;
esac

printf '\ndoctor: %d ok, %d todo, %d skip, %d fail\n' "$ok" "$todo" "$skip" "$fail"
[ "$fail" -eq 0 ]

#!/usr/bin/env bash
# console_update.sh: after an update changed the Console, rebuild its pages and
# restart it. hb runs it before your agent opens. A copy that never built the
# Console is left alone, unless you ask for the first build with --build.
#   scripts/console_update.sh            bring the Console up to date now
#   scripts/console_update.sh --build    build it the first time, and start it
#   scripts/console_update.sh --startup  for hb: only when HEARTBEAT_AUTO_UPDATE is on
#   scripts/console_update.sh --status   exit 0 when an update is waiting; changes nothing
#   scripts/console_update.sh --node     say what is wrong with Node.js, if anything (exit 1)
# The new pages are built to the side and swapped in only when complete, so the
# old ones keep working until then. A marker stays until it all succeeds, so a
# closed window or a failure is simply tried again at the next start.
# It writes only inside console/frontend (dist, node_modules) and the state
# folder, never your own files.
# State: ${XDG_STATE_HOME:-~/.local/state}/heartbeat-kit/console-update*
set -uo pipefail

KIT="$(CDPATH='' cd -- "$(dirname -- "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd -P)"
FRONT="$KIT/console/frontend"
BACK="$KIT/console/backend"
DIST="$FRONT/dist"
# Both side folders sit in node_modules: ignored by git, same disk as dist.
NEXT="$FRONT/node_modules/.hb-build"
OLD="$FRONT/node_modules/.hb-old"
STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/heartbeat-kit"
MARKER="$STATE_DIR/console-update-pending"
LOG="$STATE_DIR/console-update.log"
LOCK="$STATE_DIR/console-update.lock"

say() { printf '%s\n' "$1"; }

# node_problem: nothing and 0 when Node.js and npm can build the Console.
node_problem() {
  local v major minor
  # nvm puts node on PATH only in interactive shells: load it when needed.
  if ! command -v node >/dev/null 2>&1 && [ -s "${NVM_DIR:-$HOME/.nvm}/nvm.sh" ]; then
    set +u
    # shellcheck disable=SC1091
    . "${NVM_DIR:-$HOME/.nvm}/nvm.sh" >/dev/null 2>&1
    set -u
  fi
  command -v node >/dev/null 2>&1 || { say "Node.js is not installed"; return 1; }
  command -v npm >/dev/null 2>&1 || { say "npm is not installed"; return 1; }
  case "$(command -v node) $(command -v npm)" in
    /mnt/* | *" /mnt/"*) say "only the Windows copy of Node.js was found, and Ubuntu needs its own"; return 1 ;;
  esac
  v="$(node --version 2>/dev/null)"
  v="${v#v}"
  major="${v%%.*}"
  minor="${v#*.}"
  minor="${minor%%.*}"
  case "$major$minor" in '' | *[!0-9]*) say "Node.js does not run"; return 1 ;; esac
  if [ "$major" -lt 22 ] || { [ "$major" -eq 22 ] && [ "$minor" -lt 12 ]; }; then
    say "Node.js $v is too old (the Console needs 22.12 or newer)"
    return 1
  fi
}

# One fingerprint of the Console's committed code; fails outside a git clone.
code_id() {
  [ "$(git -C "$KIT" rev-parse --show-toplevel 2>/dev/null)" = "$KIT" ] || return 1
  git -C "$KIT" ls-tree HEAD console/frontend console/backend/heartbeat_console \
    console/backend/pyproject.toml console/backend/uv.lock 2>/dev/null |
    git -C "$KIT" hash-object --stdin
}

built() { [ -f "$DIST/index.html" ] || [ -f "$OLD/index.html" ]; }

pending() {
  local id newer
  built || return 1
  [ -f "$MARKER" ] && [ "$(head -n 1 "$MARKER")" = "$KIT" ] && return 0
  [ -f "$DIST/index.html" ] || return 0
  if [ -f "$DIST/.hb-built" ] && id="$(code_id)"; then
    [ "$(cat "$DIST/.hb-built")" != "$id" ]
    return
  fi
  # Built by hand (setup, or before this script existed): code newer than the pages.
  newer="$(find "$FRONT/src" "$FRONT/index.html" "$FRONT/package.json" "$FRONT/package-lock.json" \
    "$BACK/heartbeat_console" "$BACK/pyproject.toml" "$BACK/uv.lock" \
    -type f ! -path '*/__pycache__/*' -newer "$DIST/index.html" 2>/dev/null | head -n 1)"
  [ -n "$newer" ]
}

mode="${1:-}"
case "$mode" in
  "" | --startup | --build) ;;
  --status) pending; exit ;;
  --node) node_problem; exit ;;
  -h | --help) sed -n '2,15p' "${BASH_SOURCE[0]}"; exit 0 ;;
  *) printf "console_update.sh: unknown option '%s' (see --help)\n" "$mode" >&2; exit 2 ;;
esac
if [ "$mode" = --startup ]; then
  case "${HEARTBEAT_AUTO_UPDATE:-on}" in
    on | ON | On | 1 | yes | true | auto) ;;
    *) exit 0 ;;
  esac
fi
[ "$mode" = --build ] || pending || exit 0
# A first install speaks of one until it has worked, also when only the start
# failed, and also when hb tries again: the marker says so. The rest is an update.
first=0
if [ "$mode" = --build ] || [ "$(cat "$MARKER" 2>/dev/null)" = "$KIT"$'\nfirst' ]; then first=1; fi

if ! mkdir -p "$STATE_DIR" 2>/dev/null; then
  [ "$mode" = --build ] || exit 0
  say "The Console could not be built: the folder $STATE_DIR cannot be created."
  exit 1
fi
if ! mkdir "$LOCK" 2>/dev/null; then
  pid="$(cat "$LOCK/pid" 2>/dev/null)"
  # After a reboot the recorded pid can belong to anything: it counts only when
  # that process is a console_update.
  if { [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null &&
    case "$(ps -ww -p "$pid" -o command= 2>/dev/null)" in *console_update*) true ;; *) false ;; esac; } ||
    { [ -z "$pid" ] && [ -z "$(find "$LOCK" -maxdepth 0 -mmin +2 2>/dev/null)" ]; }; then
    say "Another window is updating the Console right now."
    exit 0
  fi
  rm -rf "$LOCK" # left by a window that was closed half way
  mkdir "$LOCK" 2>/dev/null || exit 0
fi
printf '%s\n' "$$" >"$LOCK/pid"
trap 'rm -rf "$LOCK"' EXIT
trap 'exit 130' INT TERM HUP

printf '%s\n' "$KIT" >"$MARKER"
[ "$first" = 0 ] || printf 'first\n' >>"$MARKER"
# Closed half way through the swap: put the old pages back first.
if [ ! -f "$DIST/index.html" ] && [ -f "$OLD/index.html" ]; then
  rm -rf "$DIST"
  mv "$OLD" "$DIST"
fi

AGAIN="\"$KIT/scripts/console_update.sh\" --build"
keep_old() { # why [what to do next]
  if [ "$first" = 1 ]; then
    say "The Console could not be built$1.${2:-}"
  else
    say "The Console could not be updated$1, so the old pages stay for now; Heartbeat will try again next time you start it.${2:-}"
  fi
  exit 1
}

# Pages already built from this exact code (only the restart failed last time):
# no second build, just the restart.
current=0
if [ -f "$DIST/index.html" ] && [ -f "$DIST/.hb-built" ] && id="$(code_id)" &&
  [ "$(cat "$DIST/.hb-built")" = "$id" ]; then current=1; fi

if [ "$current" = 0 ]; then
  if ! problem="$(node_problem)"; then
    keep_old " because $problem (ask your agent to run hb doctor and fix the Console)"
  fi
  node_problem >/dev/null # again here: the check above loaded nvm in a subshell only
fi

if [ "$first" = 1 ] && [ "$current" = 1 ]; then
  [ "${HEARTBEAT_CONSOLE_AUTOSTART:-1}" = 0 ] || say "The Console is already built. Starting it."
elif [ "$first" = 1 ]; then
  say "Building the Console. This can take a few minutes."
elif [ "${HEARTBEAT_OLD_HB:-}" = 1 ]; then
  say "Updating the Console. This can take a few minutes. You do not need to type anything."
else
  say "Updating the Console. This can take a few minutes."
fi

build() {
  cd "$FRONT" &&
    npm ci --include=dev --no-audit --no-fund &&
    npm run build -- --outDir node_modules/.hb-build --emptyOutDir &&
    [ -f "$NEXT/index.html" ]
}
if [ "$current" = 0 ]; then
  # npm can drop a download and still report success, and then the build fails:
  # one more npm ci and build before giving up.
  if ! (build) >"$LOG" 2>&1 </dev/null; then
    say "That did not work the first time. Trying once more."
    if ! (build) >>"$LOG" 2>&1 </dev/null; then
      if [ "$first" = 1 ]; then next="type the same command again: $AGAIN"; else next="type: hb update"; fi
      keep_old "" " Check your internet connection, then $next
The full output is in: $LOG"
    fi
  fi

  if id="$(code_id)"; then printf '%s\n' "$id" >"$NEXT/.hb-built"; fi
  rm -rf "$OLD"
  if [ -d "$DIST" ]; then mv "$DIST" "$OLD" || keep_old ""; fi
  if ! mv "$NEXT" "$DIST"; then
    mv "$OLD" "$DIST"
    keep_old ""
  fi
  rm -rf "$OLD"
fi

if [ "${HEARTBEAT_CONSOLE_AUTOSTART:-1}" != 0 ]; then
  # The first start after an update may download Python packages: wait longer.
  # A first start that was cut off leaves .venv behind, but no uvicorn in it.
  [ -x "$BACK/.venv/bin/uvicorn" ] ||
    say "The first start downloads some parts and can take a few minutes."
  out="$(HEARTBEAT_CONSOLE_REPO="$KIT/console" HEARTBEAT_CONSOLE_WAIT="${HEARTBEAT_CONSOLE_WAIT:-180}" \
    "$KIT/scripts/console_up.sh" --restart-web 2>&1)"
  printf '%s\n' "$out" >>"$LOG"
  case "$out" in
    *"Console: started at"* | *"another session started it"*) ;;
    *)
      if [ "$first" = 1 ]; then
        say "The Console is built, but it did not start. Check your internet connection, then type the same command again: $AGAIN
The full output is in: $LOG"
        exit 1
      fi
      say "The new Console pages are ready, but the Console did not restart; Heartbeat will try again next time you start it."
      exit 1
      ;;
  esac
fi

rm -f "$MARKER"
if [ "$first" = 0 ]; then
  say "The Console is updated. If it is already open in your browser, reload the page."
elif [ "${HEARTBEAT_CONSOLE_AUTOSTART:-1}" = 0 ]; then
  say "The Console is built. To start it, type: \"$KIT/scripts/console_up.sh\""
else
  say "The Console is ready. Open http://127.0.0.1:${HEARTBEAT_CONSOLE_PORT:-8787} in your browser."
fi

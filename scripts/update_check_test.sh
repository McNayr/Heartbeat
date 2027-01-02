#!/usr/bin/env bash
# Tests for scripts/update_check.sh, in throwaway git repositories: no network,
# no real home folder, nothing outside a temporary directory.
#   scripts/update_check_test.sh
# Ends with "update_check tests: N passed, 0 failed"; exit 1 on any failure.
# Written for bash 3.2 and BusyBox/BSD tools, like the script it tests.
set -uo pipefail
HERE="$(CDPATH='' cd -- "$(dirname -- "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd -P)"
SUT="$HERE/update_check.sh"
INSTALLER="$HERE/../integrations/hermes/install_heartbeat_skill.sh"
T="$(mktemp -d "${TMPDIR:-/tmp}/hb-update-test.XXXXXX")" || exit 1
T="$(cd "$T" && pwd -P)"
trap 'rm -rf "$T"' EXIT

# A clean, isolated git and home: no identity (the updater must supply its own
# for a merge commit), no system config, state and locks under $T.
export HOME="$T/home" XDG_STATE_HOME="$T/state" XDG_RUNTIME_DIR="$T/run"
export GIT_CONFIG_GLOBAL="$T/gitconfig" GIT_CONFIG_NOSYSTEM=1
mkdir -p "$HOME" "$XDG_RUNTIME_DIR"
printf '[user]\n\tuseConfigOnly = true\n[init]\n\tdefaultBranch = main\n' >"$GIT_CONFIG_GLOBAL"
unset HEARTBEAT_AUTO_UPDATE HEARTBEAT_UPDATE_HOURS HEARTBEAT_UPDATE_TIMEOUT HEARTBEAT_UPDATE_DONE \
  HEARTBEAT_HOME HERMES_SKILL_DEST HERMES_OPSEC_SKILL_DEST GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL \
  GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL EMAIL GIT_DIR GIT_WORK_TREE

pass=0 fail=0 out="" rc=0
ok() { pass=$((pass + 1)); printf 'ok   %s\n' "$1"; }
bad() { fail=$((fail + 1)); printf 'FAIL %s\n' "$1"; printf '%s\n' "$out" | sed 's/^/       | /'; }
expect() { # name, then a test command
  local name="$1"
  shift
  if "$@"; then ok "$name"; else bad "$name"; fi
}
has() { case "$out" in *"$1"*) return 0 ;; esac; return 1; }
hasnt() { ! has "$1"; }
g() { git -c user.name=Tester -c user.email=tester@localhost "$@"; }

# fresh: a new upstream (DEV pushes to ORIGIN) and a user clone (U).
n=0
fresh() {
  n=$((n + 1))
  local d="$T/s$n"
  DEV="$d/dev" ORIGIN="$d/origin.git" U="$d/user"
  rm -rf "$XDG_STATE_HOME" "$XDG_RUNTIME_DIR"/heartbeat-kit-update.lock
  mkdir -p "$DEV/scripts" "$DEV/integrations/hermes/skills/heartbeat" \
    "$DEV/console/frontend/src" "$DEV/skills/demo"
  cp "$SUT" "$DEV/scripts/update_check.sh"
  cp "$HERE/console_update.sh" "$DEV/scripts/console_update.sh"
  if [ -f "$INSTALLER" ]; then
    cp "$INSTALLER" "$DEV/integrations/hermes/install_heartbeat_skill.sh"
  else # stand-in with the real installer's contract
    cat >"$DEV/integrations/hermes/install_heartbeat_skill.sh" <<'EOF'
#!/usr/bin/env bash
SRC="$(cd "$(dirname "$0")" && pwd)/skills/heartbeat"
DEST="${HERMES_SKILL_DEST:-$HOME/.hermes/skills/workflow/heartbeat}"
if [ "${1:-}" = "--check" ]; then cmp -s "$SRC/SKILL.md" "$DEST/SKILL.md"; exit; fi
mkdir -p "$DEST" && cp "$SRC/SKILL.md" "$DEST/SKILL.md"
EOF
  fi
  chmod +x "$DEV/scripts/update_check.sh" "$DEV/integrations/hermes/install_heartbeat_skill.sh"
  printf 'line one\nline two\n' >"$DEV/README.md"
  printf '# Projects\n' >"$DEV/PROJECTS.md"
  printf 'skill v1\n' >"$DEV/integrations/hermes/skills/heartbeat/SKILL.md"
  printf 'app v1\n' >"$DEV/console/frontend/src/app.ts"
  printf '{}\n' >"$DEV/console/frontend/package-lock.json"
  printf 'demo v1\n' >"$DEV/skills/demo/SKILL.md"
  printf 'console/frontend/dist/\n' >"$DEV/.gitignore"
  (cd "$DEV" && git init -q && g add -A && g commit -qm "kit v1") || exit 1
  git clone -q --bare "$DEV" "$ORIGIN" || exit 1
  git -C "$DEV" remote add origin "$ORIGIN"
  git -C "$DEV" fetch -q origin && git -C "$DEV" branch -q -u origin/main main
  git clone -q "$ORIGIN" "$U" || exit 1
}
upstream() { # file, text: one new upstream commit
  mkdir -p "$(dirname "$DEV/$1")"
  printf '%s\n' "$2" >"$DEV/$1"
  (cd "$DEV" && g add -A && g commit -qm "change $1" && git push -q origin main) || exit 1
}
run() { # [VAR=value ...] [option]: the user's own copy of the script
  local vars="" opt=""
  while [ "$#" -gt 0 ]; do
    case "$1" in
      *=*) vars="$vars $1" ;;
      *) opt="$1" ;;
    esac
    shift
  done
  # shellcheck disable=SC2086 # $vars: test-written VAR=value words without spaces
  out="$(cd "$U" && env $vars "$U/scripts/update_check.sh" $opt 2>&1)"
  rc=$?
}
run1() { out="$(cd "$U" && "$U/scripts/update_check.sh" "$@" 2>&1)"; rc=$?; }
head_is() { [ "$(git -C "$U" rev-parse HEAD)" = "$(git -C "$ORIGIN" rev-parse "$1")" ]; }
head_was() { [ "$(git -C "$U" rev-parse HEAD)" = "$1" ]; }
clean() { [ -z "$(git -C "$U" status --porcelain --untracked-files=no)" ] && [ ! -e "$U/.git/MERGE_HEAD" ]; }

[ -x "$SUT" ] || { out="missing or not executable: $SUT"; bad "script exists"; printf '\nupdate_check tests: %s passed, %s failed\n' "$pass" "$fail"; exit 1; }

# 1. Up to date.
fresh
run1
expect "up to date: says so" has "Updates: up to date with origin/main"
expect "up to date: exit 0" [ "$rc" = 0 ]

# 2. Behind: fast-forward, then the startup throttle.
fresh
upstream README.md "line one, improved"
run1
expect "fast-forward: reports the update" has "updated with 1 new change from origin/main"
expect "fast-forward: names the change" has "change README.md"
expect "fast-forward: HEAD is upstream" head_is main
upstream PROJECTS.md "# Projects (newer)"
before="$(git -C "$U" rev-parse HEAD)"
run1 --startup
expect "throttle: startup within the window does not fetch" head_was "$before"
expect "throttle: repeats the last result" has "Updates: checked 0m ago: updated with 1 new change"
run1
expect "explicit run ignores the throttle" head_is main

# 3. Report-only modes.
fresh
upstream README.md "line one, v2"
before="$(git -C "$U" rev-parse HEAD)"
run1 --check
expect "--check: reports what is ready" has "1 new change ready on origin/main"
expect "--check: changes nothing" head_was "$before"
run HEARTBEAT_AUTO_UPDATE=check --startup
expect "policy check: startup reports" has "ready on origin/main"
expect "policy check: startup changes nothing" head_was "$before"
rm -rf "$XDG_STATE_HOME"
run HEARTBEAT_AUTO_UPDATE=off --startup
expect "policy off: startup says it is off" has "startup check is off"
expect "policy off: changes nothing" head_was "$before"
run HEARTBEAT_AUTO_UPDATE=off
expect "policy off: an explicit run still updates" head_is main
rm -rf "$XDG_STATE_HOME"
upstream README.md "line one, v3"
before="$(git -C "$U" rev-parse HEAD)"
run HEARTBEAT_AUTO_UPDATE=typo --startup
expect "unknown policy value: report only" head_was "$before"
expect "unknown policy value: reports what is ready" has "ready on origin/main"

# 4. Your own saved commits: a clean merge.
fresh
printf '# Projects\n- mine\n' >"$U/PROJECTS.md"
(cd "$U" && g commit -qam "my project")
upstream README.md "line one, upstream"
run1
expect "merge: reports the update" has "updated with 1 new change"
expect "merge: a merge commit with two parents" [ "$(git -C "$U" rev-list --parents -n 1 HEAD | wc -w | tr -d ' ')" = 3 ]
expect "merge: keeps my project" grep -q mine "$U/PROJECTS.md"
expect "merge: takes the upstream change" grep -q "line one, upstream" "$U/README.md"
expect "merge: works without a git identity" [ "$(git -C "$U" log -1 --format=%an)" = "Heartbeat updater" ]
expect "merge: tree clean" clean
run1
expect "ahead only: up to date, notes own saves" has "plus 2 saved changes of your own"

# 5. A clash with your saved edits: nothing changes.
fresh
printf 'line one, mine\nline two\n' >"$U/README.md"
(cd "$U" && g commit -qam "my readme")
before="$(git -C "$U" rev-parse HEAD)"
upstream README.md "line one, theirs"
run1
expect "clash: reported with the file" has "same lines as your own saved edits (README.md)"
expect "clash: HEAD unchanged" head_was "$before"
expect "clash: merge undone, tree clean" clean
expect "clash: my text stays" grep -q "line one, mine" "$U/README.md"
expect "clash: exit 0" [ "$rc" = 0 ]

# 6. Unsaved edits.
fresh
printf '# Projects\n- unsaved\n' >"$U/PROJECTS.md"
upstream README.md "line one, ff"
run1
expect "dirty, no overlap: fast-forward still applies" head_is main
expect "dirty, no overlap: the unsaved edit stays" grep -q unsaved "$U/PROJECTS.md"
fresh
printf 'line one, unsaved\nline two\n' >"$U/README.md"
before="$(git -C "$U" rev-parse HEAD)"
upstream README.md "line one, ff2"
run1
expect "dirty, overlap: says what is in the way" has "unsaved edits are in the way (README.md)"
expect "dirty, overlap: HEAD unchanged" head_was "$before"
expect "dirty, overlap: the unsaved edit stays" grep -q "line one, unsaved" "$U/README.md"
fresh
(cd "$U" && printf 'x\n' >>PROJECTS.md && g commit -qam "mine" && printf 'y\n' >>PROJECTS.md)
before="$(git -C "$U" rev-parse HEAD)"
upstream README.md "line one, diverged"
run1
expect "dirty and diverged: waits for a save" has "your copy has unsaved edits (PROJECTS.md)"
expect "dirty and diverged: HEAD unchanged" head_was "$before"

# 7. Nothing to update from, or not safe to try.
fresh
(cd "$U" && git checkout -q -b local-only)
run1
expect "no upstream: skipped with the reason" has "follows no remote branch"
expect "no upstream: exit 0" [ "$rc" = 0 ]
fresh
mkdir -p "$T/zip"
cp -R "$U/." "$T/zip/" && rm -rf "$T/zip/.git"
out="$("$T/zip/scripts/update_check.sh" 2>&1)"
rc=$?
expect "not a git clone: says so" has "not a git clone"
expect "not a git clone: exit 0" [ "$rc" = 0 ]
fresh
git -C "$U" rev-parse HEAD >"$U/.git/MERGE_HEAD"
upstream README.md "line one, mid-merge"
before="$(git -C "$U" rev-parse HEAD)"
run1
expect "merge in progress: skipped" has "merge or rebase is in progress"
expect "merge in progress: HEAD unchanged" head_was "$before"
rm -f "$U/.git/MERGE_HEAD"

# 8. Offline, junk settings, a wrong option.
fresh
git -C "$U" remote set-url origin "$T/nowhere.git"
run1
expect "offline: could not reach, exit 0" has "could not reach origin"
expect "offline: exit 0" [ "$rc" = 0 ]
fresh
upstream README.md "line one, junk knobs"
run HEARTBEAT_UPDATE_HOURS=abc HEARTBEAT_UPDATE_TIMEOUT=-1
expect "junk knobs: still updates" head_is main
expect "junk knobs: exit 0" [ "$rc" = 0 ]
run1 --bogus
expect "unknown option: exit 2" [ "$rc" = 2 ]

# 9. A check already ran in this launch (hb, then the agent's preflight).
fresh
upstream README.md "line one, done"
before="$(git -C "$U" rev-parse HEAD)"
run HEARTBEAT_UPDATE_DONE="$(date +%s)" --startup
expect "HEARTBEAT_UPDATE_DONE: no second check" head_was "$before"
expect "HEARTBEAT_UPDATE_DONE: exit 0, nothing to repeat yet" [ "$rc:$out" = "0:" ]

# 10. Two windows at once.
fresh
upstream README.md "line one, race"
(cd "$U" && scripts/update_check.sh >"$T/race1" 2>&1) &
p1=$!
(cd "$U" && scripts/update_check.sh >"$T/race2" 2>&1) &
p2=$!
wait "$p1"; r1=$?
wait "$p2"; r2=$?
out="$(cat "$T/race1" "$T/race2")"
expect "race: both exit 0" [ "$r1$r2" = 00 ]
expect "race: updated once, HEAD is upstream" head_is main
expect "race: no lock left behind" [ ! -e "$XDG_RUNTIME_DIR/heartbeat-kit-update.lock" ]
expect "race: no git lock left behind" [ ! -e "$U/.git/index.lock" ]

# 11. Follow-ups: Hermes skill copy, Console build, kit skills.
fresh
export HERMES_SKILL_DEST="$T/hermes-skill"
(cd "$U" && integrations/hermes/install_heartbeat_skill.sh >/dev/null 2>&1)
upstream integrations/hermes/skills/heartbeat/SKILL.md "skill v2"
run1
expect "skill in sync before: refreshed" grep -q "skill v2" "$HERMES_SKILL_DEST/SKILL.md"
expect "skill refresh: reported" has "refreshed Hermes' copy of the Heartbeat skill"
printf 'my own edit\n' >"$HERMES_SKILL_DEST/SKILL.md"
upstream integrations/hermes/skills/heartbeat/SKILL.md "skill v3"
run1
expect "skill edited by the user: left alone" grep -q "my own edit" "$HERMES_SKILL_DEST/SKILL.md"
unset HERMES_SKILL_DEST
fresh
mkdir -p "$U/console/frontend/dist"
printf '<html>\n' >"$U/console/frontend/dist/index.html"
touch -t 202001010000 "$U/console/frontend/dist/index.html"
upstream console/frontend/src/app.ts "app v2"
run1
expect "console sources changed: hint" has "To bring it up to date, type: hb update"
touch "$U/console/frontend/dist/index.html"
run1 --startup
expect "console rebuilt: no hint" hasnt "To bring it up to date"
upstream skills/demo/SKILL.md "demo v2"
run1
expect "kit skills changed: install hint" has "skills/install_skills.sh --check"

# 12. The update replaces this script while it runs.
fresh
cp "$U/scripts/update_check.sh" "$T/next.sh"
printf '# a later version\n' >>"$T/next.sh"
cp "$T/next.sh" "$DEV/scripts/update_check.sh"
(cd "$DEV" && g commit -qam "update the updater" && git push -q origin main)
run1
expect "self-update: completes and reports" has "updated with 1 new change"
expect "self-update: exit 0" [ "$rc" = 0 ]
expect "self-update: new script in place" grep -q "a later version" "$U/scripts/update_check.sh"

# 13. hb brings a built Console up to date (scripts/console_update.sh). node,
# npm, the agent and (here) the Console starter are stand-ins.
unset NVM_DIR HEARTBEAT_NEW_HB HEARTBEAT_FROM_HB HEARTBEAT_CONSOLE_AUTOSTART HEARTBEAT_CONSOLE_WAIT
export HB_T="$T"
mkdir -p "$T/bin"
printf '#!/usr/bin/env bash\ncat "$HB_T/node-version" 2>/dev/null || echo v24.0.0\n' >"$T/bin/node"
printf '#!/usr/bin/env bash\necho "agent opened: $*"\n' >"$T/bin/claude"
cat >"$T/bin/npm" <<'EOF'
#!/usr/bin/env bash
echo "$1" >>"$HB_T/npm-calls"
case "$1" in
  ci)
    rm -rf node_modules && mkdir -p node_modules
    if [ -f "$HB_T/npm-drop" ]; then # exit 0, but one package is missing
      rm -f "$HB_T/npm-drop"
      : >node_modules/dropped
    fi ;;
  run)
    mkdir -p node_modules/.hb-build
    [ -f "$HB_T/npm-fail" ] && exit 1
    [ -f node_modules/dropped ] && exit 1
    if [ -f "$HB_T/npm-kill" ]; then # the window closes half way
      kill -9 "$(cat "$XDG_STATE_HOME/heartbeat-kit/console-update.lock/pid")"
      exit 1
    fi
    echo new >node_modules/.hb-build/index.html ;;
esac
EOF
chmod +x "$T/bin/node" "$T/bin/claude" "$T/bin/npm"
MARK="$XDG_STATE_HOME/heartbeat-kit/console-update-pending"

console_kit() { # a user copy with hb and a Console it built earlier ("old")
  fresh
  rm -f "$T/npm-fail" "$T/npm-drop" "$T/npm-kill" "$T/npm-calls" "$T/restarts" "$T/node-version"
  mkdir -p "$DEV/bin"
  cp "$HERE/../bin/hb" "$DEV/bin/hb"
  cp "$HERE/console_update.sh" "$DEV/scripts/console_update.sh"
  printf '#!/usr/bin/env bash\necho "$*" >>"$HB_T/restarts"\necho "Console: started at test"\n' >"$DEV/scripts/console_up.sh"
  chmod +x "$DEV/bin/hb" "$DEV/scripts/console_update.sh" "$DEV/scripts/console_up.sh"
  printf '<html>\n' >"$DEV/console/frontend/index.html"
  printf '{}\n' >"$DEV/console/frontend/package.json"
  printf 'console/frontend/dist/\nconsole/frontend/node_modules/\n' >"$DEV/.gitignore"
  (cd "$DEV" && g add -A && g commit -qm "console" && git push -q origin main) || exit 1
  git -C "$U" pull -q || exit 1
  mkdir -p "$U/console/frontend/dist"
  echo old >"$U/console/frontend/dist/index.html"
}
hbrun() { # [VAR=value ...]: the user types hb
  out="$(cd "$U" && env PATH="$T/bin:$PATH" HEARTBEAT_AGENT=claude "$@" "$U/bin/hb" 2>&1)"
  rc=$?
}
page_is() { [ "$(cat "$U/console/frontend/dist/index.html")" = "$1" ]; }

console_kit
upstream console/frontend/src/app.ts "app v2"
hbrun
expect "console success: start line" has "Updating the Console. This can take a few minutes."
expect "console success: end line" has "The Console is updated."
expect "console success: new pages" page_is new
expect "console success: web app restarted" grep -q -- --restart-web "$T/restarts"
expect "console success: marker gone" [ ! -e "$MARK" ]
expect "console success: no manual instruction" hasnt "type: hb update"
expect "console success: the agent opens after" has "agent opened: Open Heartbeat"
expect "console success: user tree clean" clean
hbrun
expect "console success: not rebuilt twice" hasnt "Updating the Console"

console_kit
upstream console/backend/heartbeat_console/app.py "v2"
hbrun
expect "backend-only change: updated and restarted" grep -q -- --restart-web "$T/restarts"

console_kit
upstream console/frontend/src/app.ts "app v2"
touch "$T/npm-fail"
hbrun
expect "build failure: one plain sentence" has "could not be updated, so the old pages stay for now"
expect "build failure: old pages kept" page_is old
expect "build failure: marker stays" [ -e "$MARK" ]
expect "build failure: no restart" [ ! -e "$T/restarts" ]
expect "build failure: the agent still opens" has "agent opened"
rm -f "$T/npm-fail"
hbrun
expect "build failure: next start succeeds" page_is new
expect "build failure: marker then gone" [ ! -e "$MARK" ]

console_kit
upstream console/frontend/src/app.ts "app v2"
touch "$T/npm-kill"
hbrun
expect "interrupted build: old pages kept" page_is old
expect "interrupted build: marker stays" [ -e "$MARK" ]
rm -f "$T/npm-kill"
hbrun
expect "interrupted build: next start succeeds" page_is new
expect "interrupted build: no lock left" [ ! -e "$XDG_STATE_HOME/heartbeat-kit/console-update.lock" ]
# closed between the two renames of the swap: only the saved old pages exist
mkdir -p "$U/console/frontend/node_modules" "$(dirname "$MARK")"
mv "$U/console/frontend/dist" "$U/console/frontend/node_modules/.hb-old"
printf '%s\n' "$U" >"$MARK"
touch "$T/npm-fail"
hbrun
expect "interrupted swap: old pages put back" page_is new

console_kit
upstream console/frontend/src/app.ts "app v2"
echo v18.19.1 >"$T/node-version"
hbrun
expect "old Node.js: says so" has "Node.js 18.19.1 is too old"
expect "old Node.js: npm not run" [ ! -e "$T/npm-calls" ]
expect "old Node.js: old pages kept" page_is old

console_kit
rm -rf "$U/console/frontend/dist"
upstream console/frontend/src/app.ts "app v2"
hbrun
expect "no dist: nothing about the Console" hasnt "Updating the Console"
expect "no dist: npm not run" [ ! -e "$T/npm-calls" ]
expect "no dist: none created" [ ! -e "$U/console/frontend/dist" ]

console_kit
upstream console/frontend/src/app.ts "app v2"
git -C "$U" pull -q
hbrun HEARTBEAT_AUTO_UPDATE=off
expect "updates off: no rebuild" page_is old
hbrun HEARTBEAT_AUTO_UPDATE=check
expect "updates check: no rebuild" page_is old
expect "updates check: npm not run" [ ! -e "$T/npm-calls" ]
out="$(cd "$U" && env PATH="$T/bin:$PATH" HEARTBEAT_AUTO_UPDATE=off "$U/bin/hb" update 2>&1)"
expect "updates off: hb update still rebuilds" page_is new

# An hb from before this feature restarts into this one with the check done.
console_kit
upstream console/frontend/src/app.ts "app v2"
git -C "$U" pull -q
hbrun HEARTBEAT_UPDATE_DONE="$(date +%s)"
expect "first update from an old hb: rebuilds at once" page_is new
expect "first update from an old hb: says nothing to type" has "You do not need to type anything"

# A lock left by a shutdown: its pid now belongs to some other process.
LOCKDIR="$XDG_STATE_HOME/heartbeat-kit/console-update.lock"
console_kit
upstream console/frontend/src/app.ts "app v2"
git -C "$U" pull -q
sleep 60 &
other=$!
mkdir -p "$LOCKDIR" && echo "$other" >"$LOCKDIR/pid"
hbrun
expect "stale lock, pid reused: still updates" page_is new
kill "$other" 2>/dev/null
wait "$other" 2>/dev/null
# A console_update that really is running keeps its lock.
console_kit
upstream console/frontend/src/app.ts "app v2"
git -C "$U" pull -q
printf 'sleep 60 &\ntrap "kill $!; exit" TERM\nwait\n' >"$T/console_update_holder.sh"
bash "$T/console_update_holder.sh" &
other=$!
mkdir -p "$LOCKDIR" && echo "$other" >"$LOCKDIR/pid"
hbrun
expect "live lock: says another window is updating" has "Another window is updating the Console"
expect "live lock: no build" [ ! -e "$T/npm-calls" ]
kill "$other" 2>/dev/null
wait "$other" 2>/dev/null

# The pages are built but the restart fails: later starts do not build again.
console_kit
upstream console/frontend/src/app.ts "app v2"
git -C "$U" pull -q
printf '#!/usr/bin/env bash\necho "$*" >>"$HB_T/restarts"\necho "Console: up at test (already running)"\n' >"$U/scripts/console_up.sh"
hbrun
expect "failed restart: says so" has "did not restart"
calls="$(cat "$T/npm-calls")"
hbrun
expect "failed restart, next start: no second build" [ "$(cat "$T/npm-calls")" = "$calls" ]
expect "failed restart, next start: restart retried" [ "$(wc -l <"$T/restarts" | tr -d ' ')" = 2 ]
expect "failed restart, next start: marker stays" [ -e "$MARK" ]
printf '#!/usr/bin/env bash\necho "Console: started at test"\n' >"$U/scripts/console_up.sh"
hbrun
expect "restart then works: marker gone" [ ! -e "$MARK" ]
expect "restart then works: still no second build" [ "$(cat "$T/npm-calls")" = "$calls" ]

# The first build (console_update.sh --build), and the one retry.
first_kit() { # a user copy whose Console was never built
  console_kit
  rm -rf "$U/console/frontend/dist"
}
build_console() { # [VAR=value ...]
  out="$(cd "$U" && env PATH="$T/bin:$PATH" "$@" "$U/scripts/console_update.sh" --build 2>&1)"
  rc=$?
}
ci_runs() { [ "$(grep -c '^ci$' "$T/npm-calls")" = "$1" ]; }
ended() { [ "$rc" = "$1" ] && has "$2"; } # exit code, text

first_kit
build_console
expect "first build: exit 0" [ "$rc" = 0 ]
expect "first build: pages built" page_is new
expect "first build: npm ci runs once" ci_runs 1
expect "first build: started" grep -q -- --restart-web "$T/restarts"
expect "first build: warns about the slow first start" has "The first start downloads some parts"
expect "first build: says where to look" has "The Console is ready. Open http://127.0.0.1:"

first_kit
touch "$T/npm-drop"
build_console
expect "dropped package: second try works" page_is new
expect "dropped package: exit 0" [ "$rc" = 0 ]
expect "dropped package: npm ci runs twice" ci_runs 2
expect "dropped package: says it tries again" has "Trying once more"

first_kit
touch "$T/npm-fail"
build_console
expect "both fail: exit 1" [ "$rc" = 1 ]
expect "both fail: npm ci runs twice, no more" ci_runs 2
expect "both fail: says it was not built" has "The Console could not be built."
expect "both fail: says what to check" has "Check your internet connection"
expect "both fail: gives the command again" has "console_update.sh\" --build"
expect "both fail: says where the output is" has "$XDG_STATE_HOME/heartbeat-kit/console-update.log"
expect "both fail: nothing half built" [ ! -e "$U/console/frontend/dist" ]
expect "both fail: no start" [ ! -e "$T/restarts" ]
hbrun
expect "both fail: hb leaves the unbuilt Console alone" ci_runs 2
rm -f "$T/npm-fail"
build_console
expect "same command again: works" page_is new

# The pages are built, but the first start fails. The same command typed again
# still speaks of a first install: the address, or the file with the output.
starter_says() { # text: what the stand-in Console starter reports from now on
  printf '#!/usr/bin/env bash\necho "$*" >>"$HB_T/restarts"\necho "%s"\n' "$1" >"$U/scripts/console_up.sh"
}
first_kit
starter_says "Console: WARN started, but it did not answer"
build_console
mkdir -p "$U/console/backend/.venv" # uv makes it before the downloads
build_console
expect "start fails again: says it is built but did not start" ended 1 "The Console is built, but it did not start."
expect "start fails again: gives the command again" has "type the same command again: \"$U/scripts/console_update.sh\" --build"
expect "start fails again: says where the output is" has "The full output is in: $XDG_STATE_HOME/heartbeat-kit/console-update.log"
expect "start fails again: does not claim to build or update" has "The Console is already built. Starting it."
expect "start fails again: still says that it can take a while" has "The first start downloads some parts"
starter_says "Console: started at test"
build_console HEARTBEAT_CONSOLE_PORT=8123
expect "start works then: says where to look" ended 0 "The Console is ready. Open http://127.0.0.1:8123 in your browser."
build_console HEARTBEAT_CONSOLE_AUTOSTART=0
expect "already built, autostart off: only says how to start it" \
  [ "$out" = "The Console is built. To start it, type: \"$U/scripts/console_up.sh\"" ]

# hb typed instead of that command still speaks of a first install, until that
# has worked. Then it is an update, whatever another copy's marker says.
first_kit
starter_says "Console: WARN started, but it did not answer"
build_console
hbrun
expect "start fails, then hb fails too: says where the output is" has "The full output is in: $XDG_STATE_HOME/heartbeat-kit/console-update.log"
starter_says "Console: started at test"
hbrun HEARTBEAT_CONSOLE_PORT=8123
expect "start fails, then hb: says where to look" has "The Console is ready. Open http://127.0.0.1:8123 in your browser."
upstream console/frontend/src/app.ts "app v2"
git -C "$U" pull -q
printf '%s\nfirst\n' "$T/another-copy" >"$MARK"
hbrun
expect "an update after that: says updated" has "The Console is updated."

console_kit
upstream console/frontend/src/app.ts "app v2"
touch "$T/npm-drop"
hbrun
expect "update, dropped package: second try works" page_is new
expect "update, dropped package: npm ci runs twice" ci_runs 2

# The starter names the one build command when it ships next to it. Nothing is
# built here, so it only reports: port 1 has no Console.
starter="$HERE/console_up.sh"                                          # in the kit
[ -f "$starter" ] || starter="$HERE/../../../../scripts/console_up.sh" # in the source workspace
mkdir -p "$T/unbuilt/scripts" "$T/unbuilt/console"
cp "$starter" "$HERE/console_update.sh" "$T/unbuilt/scripts/"
chmod +x "$T/unbuilt/scripts/console_update.sh"
out="$(env HEARTBEAT_CONSOLE_REPO="$T/unbuilt/console" HEARTBEAT_CONSOLE_PORT=1 \
  bash "$T/unbuilt/scripts/console_up.sh" 2>&1)"
expect "not built: names the build command" has "console_update.sh\" --build"

# --help prints the description at the top of the script.
out="$("$HERE/console_update.sh" --help 2>&1)"
whole_help() { has "# State:" && ! printf '%s\n' "$out" | grep -qv '^#'; }
expect "--help: the description to its last line, and no code" whole_help

# 14. No systemd (some WSL installs): the real Console starter restarts the web
# app. A stand-in server on a free port, never the real Console.
UP="$HERE/console_up.sh"                                  # in the kit
[ -f "$UP" ] || UP="$HERE/../../../../scripts/console_up.sh" # in the source workspace
if [ "$(uname -s)" = Linux ] && [ -f "$UP" ]; then
  K="$T/nosd/console"
  mkdir -p "$K/scripts" "$K/backend" "$K/frontend/dist"
  echo page >"$K/frontend/dist/index.html"
  printf '#!/usr/bin/env bash\nexit 1\n' >"$T/bin/systemctl"
  cp "$T/bin/systemctl" "$T/bin/systemd-run"
  cat >"$T/server.py" <<'EOF'
import http.server, pathlib, sys
body = pathlib.Path("version").read_bytes()
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *args):
        pass
port = int(sys.argv[sys.argv.index("--port") + 1])
http.server.HTTPServer(("127.0.0.1", port), H).serve_forever()
EOF
  cat >"$K/scripts/dev.sh" <<'EOF'
#!/usr/bin/env bash
cd "$(dirname "$0")/../backend" && exec python3 "$HB_T/server.py" heartbeat_console.app:app --port "$HEARTBEAT_CONSOLE_PORT"
EOF
  chmod +x "$T/bin/systemctl" "$T/bin/systemd-run" "$K/scripts/dev.sh"
  port="$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
  up() { out="$(env PATH="$T/bin:$PATH" HEARTBEAT_CONSOLE_REPO="$K" HEARTBEAT_CONSOLE_PORT="$port" \
    HEARTBEAT_RUNTIME_DIR="$T/nosd/run" HEARTBEAT_CONSOLE_WAIT=30 \
    HEARTBEAT_CGROUP_ROOT="$T/nosd/cg" bash "$UP" "$@" 2>&1)"; }
  served() { [ "$(curl -fs --max-time 2 "http://127.0.0.1:$port/api/health")" = "$1" ]; }
  installed() { # backend folder: what a finished first start leaves there
    mkdir -p "$1/.venv/bin"
    printf '#!/bin/sh\n' >"$1/.venv/bin/uvicorn"
    chmod +x "$1/.venv/bin/uvicorn"
  }
  echo v1 >"$K/backend/version"
  up
  expect "no systemd: starts" served v1
  expect "no .venv: says the first start is slow" has "the first start downloads some parts"
  installed "$K/backend"
  echo v2 >"$K/backend/version"
  up --restart-web
  expect "no systemd: restart reports a start" has "Console: started at"
  expect "with .venv: no first-start note" hasnt "the first start downloads"
  expect "no systemd: restart runs the new code" served v2
  up --stop
  expect "no systemd: stop stops it" [ -z "$(curl -fs --max-time 2 "http://127.0.0.1:$port/api/health")" ]
  # Servers this starter must leave alone, run from the same backend folder.
  serve() { # port: sets srv to its pid, once it answers
    (cd "$K/backend" && exec python3 "$T/server.py" heartbeat_console.app:app --port "$1") &
    srv=$!
    for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
      curl -fs --max-time 1 "http://127.0.0.1:$1/api/health" >/dev/null 2>&1 && return 0
      sleep 0.25
    done
  }
  port2="$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
  serve "$port2"
  up --stop
  expect "another port: stop leaves it running" [ "$(curl -fs --max-time 2 "http://127.0.0.1:$port2/api/health")" = v2 ]
  kill "$srv" 2>/dev/null
  wait "$srv" 2>/dev/null
  serve "$port"
  mkdir -p "$T/nosd/cg/$srv"
  echo "0::/user.slice/user-1000.slice/user@1000.service/app.slice/heartbeat-console.service" >"$T/nosd/cg/$srv/cgroup"
  up --stop
  expect "unit's Console, no user bus: stop leaves it running" served v2
  echo v3 >"$K/backend/version"
  up --restart-web
  expect "unit's Console, no user bus: restart-web leaves it running" served v2
  echo "0::/user.slice/user-1000.slice/session-1.scope" >"$T/nosd/cg/$srv/cgroup"
  up --stop
  expect "same server outside a unit: stop stops it" [ -z "$(curl -fs --max-time 2 "http://127.0.0.1:$port/api/health")" ]
  kill "$srv" 2>/dev/null
  wait "$srv" 2>/dev/null

  # A Console that never answers: how long the starter waits for it. On this
  # clock every pause lasts five seconds, so 180 seconds are over in one or two.
  Q="$T/silent/console"
  mkdir -p "$Q/scripts" "$Q/backend" "$Q/frontend/dist"
  echo page >"$Q/frontend/dist/index.html"
  printf '#!/usr/bin/env bash\nexit 1\n' >"$Q/scripts/dev.sh"
  chmod +x "$Q/scripts/dev.sh"
  printf 'sleep() { SECONDS=$((SECONDS + 5)); echo "$SECONDS" >>"$HB_T/clock"; }\n' >"$T/clock.sh"
  silent() { # no HEARTBEAT_CONSOLE_WAIT: the starter's own choice
    : >"$T/clock"
    out="$(env PATH="$T/bin:$PATH" BASH_ENV="$T/clock.sh" HEARTBEAT_CONSOLE_REPO="$Q" HEARTBEAT_CONSOLE_PORT="$port" \
      HEARTBEAT_RUNTIME_DIR="$T/silent/run" bash "$UP" 2>&1)"
  }
  waited() { # seconds: what the starter says, and what passed between its first and last pause
    local from to passed
    from="$(head -n 1 "$T/clock")" to="$(tail -n 1 "$T/clock")"
    passed=$((${to:-0} - ${from:-0}))
    has "did not answer within ${1}s" && [ "$passed" -ge $(($1 - 10)) ] && [ "$passed" -le "$1" ]
  }
  silent
  expect "first start, no answer: waits 180 seconds" waited 180
  mkdir -p "$Q/backend/.venv" # uv makes it before the downloads
  silent
  expect "first start cut off, then again: waits 180 seconds" waited 180
  installed "$Q/backend"
  silent
  expect "later start, no answer: waits 15 seconds" waited 15

  # The whole way with the real starter: the first start gets no answer, and the
  # same command typed again works: the address it names answers.
  first_kit
  cp "$UP" "$U/scripts/console_up.sh"
  mkdir -p "$U/console/scripts"
  installed "$U/console/backend" # so the 180 seconds here come from console_update.sh
  cp "$Q/scripts/dev.sh" "$U/console/scripts/dev.sh"
  echo v4 >"$U/console/backend/version"
  : >"$T/clock"
  build_console HEARTBEAT_CONSOLE_PORT="$port" BASH_ENV="$T/clock.sh"
  out="$(cat "$XDG_STATE_HOME/heartbeat-kit/console-update.log")"
  expect "real starter, no answer: --build waits 180 seconds" waited 180
  cp "$K/scripts/dev.sh" "$U/console/scripts/dev.sh"
  build_console HEARTBEAT_CONSOLE_PORT="$port"
  address="$(printf '%s\n' "$out" | sed -n 's/^The Console is ready\. Open \([^ ]*\) in your browser\.$/\1/p')"
  expect "real starter, same command again: the address it names answers" \
    [ "$(curl -fs --max-time 2 "${address:-http://127.0.0.1:1}/api/health")" = v4 ]
  K="$U/console" up --stop

  # A window closed half way leaves the start lock behind. Waiting for it must
  # not keep it fresh, and after two minutes the next session starts the Console.
  lock="$T/silent/run/console-up.lock"
  mkdir "$lock" && sleep 1 && touch "$T/stamp"
  silent
  left_alone() { has "another session is starting it" && [ -d "$lock" ] && [ "$T/stamp" -nt "$lock" ]; }
  expect "lock left behind: waiting for it does not refresh it" left_alone
  touch -t 202001010000 "$lock"
  silent
  expect "lock left behind two minutes ago: the next session starts" has "Console: WARN started, but"

  # A first start can take three minutes, and a lock counts as left behind after
  # two. A second session in between waits for the first one's Console and starts
  # no copy. The lock is made to look old here; a session that is still there
  # marks it as fresh again.
  lock="$T/nosd/run/console-up.lock"
  soon() { for _ in $(seq 1 80); do "$@" && return 0; sleep 0.25; done; return 1; }
  lock_is_fresh() { [ -d "$lock" ] && [ -z "$(find "$lock" -maxdepth 0 -mmin +2)" ]; }
  cat >"$K/scripts/dev.sh" <<'EOF'
#!/usr/bin/env bash
echo started >>"$HB_T/starts"
until [ -e "$HB_T/answer" ]; do sleep 0.1; done
cd "$(dirname "$0")/../backend" && exec python3 "$HB_T/server.py" heartbeat_console.app:app --port "$HEARTBEAT_CONSOLE_PORT"
EOF
  # Loaded by the second session: its first pause lets the server answer.
  printf 'sleep() { : >"$HB_T/answer"; command sleep "$@"; }\n' >"$T/answer.sh"
  up &
  holder=$!
  soon [ -s "$T/starts" ]
  touch -c -t 202001010000 "$lock"
  soon lock_is_fresh
  export BASH_ENV="$T/answer.sh"
  up
  unset BASH_ENV
  wait "$holder"
  expect "second session in a long first start: one Console started" [ "$(wc -l <"$T/starts" | tr -d ' ')" = 1 ]
  expect "second session in a long first start: waits for that one" has "another session started it just now"
  up --stop

  # --build in a second window (--restart-web) stops the copy the first window
  # still waits for. That one's lock then stands for nothing: a new copy starts.
  printf 'import os, time\nopen(os.environ["HB_T"] + "/starts", "w").write("started\\n")\ntime.sleep(60)\n' >"$T/hang.py"
  cat >"$K/scripts/dev.sh" <<'EOF'
#!/usr/bin/env bash
cd "$(dirname "$0")/../backend" || exit 1
[ -s "$HB_T/starts" ] || exec python3 "$HB_T/hang.py" heartbeat_console.app:app --port "$HEARTBEAT_CONSOLE_PORT"
exec python3 "$HB_T/server.py" heartbeat_console.app:app --port "$HEARTBEAT_CONSOLE_PORT"
EOF
  : >"$T/starts"
  up &
  holder=$!
  soon [ -s "$T/starts" ]
  up --restart-web
  expect "restart while another session waits: starts a new copy" has "Console: started at"
  wait "$holder"
  up --stop
else
  printf 'skip no systemd: needs Linux and console_up.sh\n'
fi

printf '\nupdate_check tests: %s passed, %s failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]

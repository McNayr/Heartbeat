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
expect "console sources changed: rebuild hint" has "rebuild them with (cd console/frontend && npm ci && npm run build)"
touch "$U/console/frontend/dist/index.html"
run1 --startup
expect "console rebuilt: no rebuild hint" hasnt "rebuild them"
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

printf '\nupdate_check tests: %s passed, %s failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]

#!/usr/bin/env bash
# update_check.sh: keep this copy of Heartbeat current with the repository it
# was cloned from. hb and preflight.sh run it at startup; `hb update` runs it
# by hand.
#   scripts/update_check.sh            check now, and take the update when safe
#   scripts/update_check.sh --check    check now, report only: no file changes
#   scripts/update_check.sh --startup  for hb and preflight: a real check at most
#                                      every HEARTBEAT_UPDATE_HOURS, otherwise
#                                      one line with the last result
# Safe means a fast-forward, or a merge of your own saved commits with the new
# ones that git finishes without a conflict. Anything else changes nothing and
# says why: your files are never discarded or overwritten.
# Env: HEARTBEAT_AUTO_UPDATE    on (default): startup takes safe updates;
#                               check: startup only reports them; off: skipped
#      HEARTBEAT_UPDATE_HOURS   hours between startup checks (default 12)
#      HEARTBEAT_UPDATE_TIMEOUT seconds allowed for the download (default 20)
# State: ${XDG_STATE_HOME:-~/.local/state}/heartbeat-kit/update-check
# Output: lines that start with "Updates:". Exit 0, or 2 for an unknown option.
set -uo pipefail

KIT="$(CDPATH='' cd -- "$(dirname -- "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd -P)"
mode=apply
startup=0
case "${1:-}" in
  "") ;;
  --check) mode=check ;;
  --startup) startup=1 ;;
  -h | --help) sed -n '2,19p' "${BASH_SOURCE[0]}"; exit 0 ;;
  *) printf "update_check.sh: unknown option '%s' (see --help)\n" "$1" >&2; exit 2 ;;
esac

case "${HEARTBEAT_AUTO_UPDATE:-on}" in
  on | ON | On | 1 | yes | true | auto) policy=on ;;
  off | OFF | Off | 0 | no | false | never) policy=off ;;
  *) policy=check ;; # "check", and any value it does not know: report only
esac
num() { case "${1:-}" in '' | *[!0-9]*) return 1 ;; esac; }
hours="${HEARTBEAT_UPDATE_HOURS:-12}"
if num "$hours"; then hours=$((10#$hours)); else hours=12; fi
[ "$hours" -ge 1 ] || hours=12
limit="${HEARTBEAT_UPDATE_TIMEOUT:-20}"
if num "$limit"; then limit=$((10#$limit)); else limit=20; fi
[ "$limit" -ge 1 ] && [ "$limit" -le 90 ] || limit=20

STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/heartbeat-kit"
STATE="$STATE_DIR/update-check"
now="$(date +%s)"
nl='
'
say() { printf 'Updates: %s\n' "$1"; }
plural() { if [ "$1" = 1 ]; then printf '1 %s' "$2"; else printf '%s %ss' "$1" "$2"; fi; }
join() { awk 'NR > 1 { printf "%s", sep } { printf "%s", $0 }' sep="$1"; }

s_last="" s_next="" s_kit="" s_result="" s_applied="" s_skills=0 s_console=0
read_state() {
  s_last="" s_next="" s_kit="" s_result="" s_applied="" s_skills=0 s_console=0
  [ -f "$STATE" ] || return 0
  local k v
  while IFS='=' read -r k v; do
    case "$k" in
      kit) s_kit="$v" ;;
      last) s_last="$v" ;;
      next) s_next="$v" ;;
      result) s_result="$v" ;;
      applied) s_applied="$v" ;;
      skills) s_skills="$v" ;;
      console) s_console="$v" ;;
    esac
  done <"$STATE"
}
write_state() { # result, retry-in-seconds, [applied-epoch skills console]
  mkdir -p "$STATE_DIR" 2>/dev/null || return 0
  local tmp="$STATE.tmp.$$"
  {
    printf 'kit=%s\nlast=%s\nnext=%s\nresult=%s\n' "$KIT" "$now" "$((now + $2))" "$1"
    if [ -n "${3:-}" ]; then
      printf 'applied=%s\nskills=%s\nconsole=%s\n' "$3" "$4" "$5"
    elif [ "$s_kit" = "$KIT" ] && [ -n "$s_applied" ]; then
      printf 'applied=%s\nskills=%s\nconsole=%s\n' "$s_applied" "$s_skills" "$s_console"
    fi
  } >"$tmp" 2>/dev/null && mv -f "$tmp" "$STATE" 2>/dev/null
  rm -f "$tmp" 2>/dev/null
  return 0
}
ago() {
  local s=$((now - $1))
  if [ "$s" -lt 3600 ]; then printf '%sm' $((s / 60))
  elif [ "$s" -lt 172800 ]; then printf '%sh' $((s / 3600))
  else printf '%sd' $((s / 86400)); fi
}

# What a person or their agent should do next, worked out when it is printed.
fresh_apply() { num "$s_applied" && [ $((now - s_applied)) -lt 900 ]; }
console_stale() {
  local dist="$KIT/console/frontend/dist/index.html" f
  [ -f "$dist" ] || return 1
  f="$(find "$KIT/console/frontend/src" "$KIT/console/frontend/index.html" \
    "$KIT/console/frontend/package.json" "$KIT/console/frontend/package-lock.json" \
    -type f -newer "$dist" 2>/dev/null | head -n 1)"
  [ -n "$f" ]
}
hints() {
  read_state
  [ "$s_kit" = "$KIT" ] || return 0
  if console_stale; then
    say "the Console's screens changed: rebuild them with (cd console/frontend && npm ci && npm run build), then restart it: scripts/console_up.sh --restart"
  elif fresh_apply && [ "$s_console" = 1 ] && [ -f "$KIT/console/frontend/dist/index.html" ]; then
    say "the Console's code changed: restart it with scripts/console_up.sh --restart"
  fi
  if fresh_apply && [ "$s_skills" = 1 ]; then
    say "the kit's Hermes skills changed: skills/install_skills.sh --check lists them; skills/install_skills.sh adds new ones and never replaces yours"
  fi
}
print_last() {
  [ "$s_kit" = "$KIT" ] && [ -n "$s_result" ] || return 0
  if num "$s_last"; then say "checked $(ago "$s_last") ago: $s_result"; else say "$s_result"; fi
  hints
}
finish() { # result, [retry-in-seconds]: record, print, exit 0
  write_state "$1" "${2:-$((hours * 3600))}"
  say "$1"
  hints
  exit 0
}

if [ "$startup" = 1 ]; then
  if [ "$policy" = off ]; then
    say "the startup check is off (HEARTBEAT_AUTO_UPDATE=off); hb update checks by hand"
    exit 0
  fi
  read_state
  done_at="${HEARTBEAT_UPDATE_DONE:-}"
  if num "$done_at" && [ $((now - done_at)) -ge 0 ] && [ $((now - done_at)) -lt 900 ]; then
    print_last # this launch checked already (hb, then the agent's preflight)
    exit 0
  fi
  if [ "$s_kit" = "$KIT" ] && num "$s_next" && [ "$now" -lt "$s_next" ]; then
    print_last
    exit 0
  fi
fi

command -v git >/dev/null 2>&1 || finish "skipped: git is not installed"
cd "$KIT" || exit 0
git rev-parse --is-inside-work-tree >/dev/null 2>&1 ||
  finish "skipped: this copy is not a git clone, so it cannot update itself (a clone can: git clone https://github.com/McNayr/Heartbeat.git)"
top="$(git rev-parse --show-toplevel 2>/dev/null)"
top="$(cd "$top" 2>/dev/null && pwd -P)"
[ "$top" = "$KIT" ] || finish "skipped: this folder is part of another git repository ($top)"
branch="$(git symbolic-ref -q --short HEAD 2>/dev/null)" || finish "skipped: no branch is checked out"
up="$(git rev-parse --abbrev-ref --symbolic-full-name '@{upstream}' 2>/dev/null)" ||
  finish "skipped: branch $branch follows no remote branch"
remote="$(git config --get "branch.$branch.remote" 2>/dev/null)"
[ -n "$remote" ] && [ "$remote" != . ] || finish "skipped: branch $branch follows a local branch"
for f in MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD rebase-merge rebase-apply; do
  p="$(git rev-parse --git-path "$f" 2>/dev/null)"
  [ -n "$p" ] && [ -e "$p" ] && finish "skipped: a merge or rebase is in progress here; finish it first" 3600
done

# One window at a time: several panes often start together.
LOCK="${XDG_RUNTIME_DIR:-$STATE_DIR}/heartbeat-kit-update.lock"
mkdir -p "$(dirname "$LOCK")" 2>/dev/null
[ -n "$(find "$LOCK" -maxdepth 0 -mmin +2 2>/dev/null)" ] && rmdir "$LOCK" 2>/dev/null
waited=0
until mkdir "$LOCK" 2>/dev/null; do
  waited=$((waited + 1))
  if [ "$waited" -gt $(((limit + 10) * 5)) ]; then
    say "skipped: another Heartbeat window is still checking"
    exit 0
  fi
  sleep 0.2
done
ERR="$(mktemp "${TMPDIR:-/tmp}/hb-update.XXXXXX" 2>/dev/null)" || ERR=""
# shellcheck disable=SC2329 # runs from the EXIT trap
cleanup() {
  rmdir "$LOCK" 2>/dev/null
  [ -z "$ERR" ] || rm -f "$ERR"
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP
errfile="${ERR:-/dev/null}"
if [ "$startup" = 1 ] && [ "$waited" -gt 0 ]; then # another window just checked
  read_state
  if [ "$s_kit" = "$KIT" ] && num "$s_next" && [ "$now" -lt "$s_next" ]; then print_last; exit 0; fi
fi
first_error() { head -n 1 "$errfile" 2>/dev/null | sed -E 's#(://)[^/@]+@#\1#g' | cut -c1-140; }

fetch() { # never prompts, never hangs past $limit seconds
  local ssh="${GIT_SSH_COMMAND:-ssh -o BatchMode=yes -o ConnectTimeout=10}" pid t=0
  if timeout -k 1 5 true >/dev/null 2>&1; then
    GIT_TERMINAL_PROMPT=0 GIT_SSH_COMMAND="$ssh" timeout -k 5 "$limit" \
      git -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=10 fetch --quiet --no-tags "$remote" >"$errfile" 2>&1
    return
  fi
  GIT_TERMINAL_PROMPT=0 GIT_SSH_COMMAND="$ssh" \
    git -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=10 fetch --quiet --no-tags "$remote" >"$errfile" 2>&1 &
  pid=$!
  while kill -0 "$pid" 2>/dev/null; do
    if [ "$t" -ge $((limit * 5)) ]; then
      kill "$pid" 2>/dev/null
      wait "$pid" 2>/dev/null
      return 124
    fi
    sleep 0.2
    t=$((t + 1))
  done
  wait "$pid"
}
if ! fetch; then
  why="$(first_error)"
  finish "could not reach $remote${why:+ ($why)}; trying again in an hour" 3600
fi

behind="$(git rev-list --count 'HEAD..@{upstream}' 2>/dev/null)"
ahead="$(git rev-list --count '@{upstream}..HEAD' 2>/dev/null)"
if ! num "$behind" || ! num "$ahead"; then
  finish "could not compare this copy with $up; trying again in an hour" 3600
fi
own=""
[ "$ahead" -gt 0 ] && own=" (plus $(plural "$ahead" "saved change") of your own)"
[ "$behind" -gt 0 ] || finish "up to date with $up$own"
what="$(plural "$behind" "new change")"
subjects="$(git log --no-merges --format='%s' -n 3 'HEAD..@{upstream}' 2>/dev/null | cut -c1-72 | join '; ')"
[ "$behind" -gt 3 ] && subjects="$subjects; ..."

if [ "$mode" = check ] || { [ "$startup" = 1 ] && [ "$policy" = check ]; }; then
  finish "$what ready on $up: $subjects. To take them: hb update (or scripts/update_check.sh)"
fi

# Hermes keeps copies of two kit skills. Refresh a copy after the update only
# when it matched the kit before it: then nobody edited it.
in_sync() { # installer, destination
  [ -x "$KIT/$1" ] && [ -f "$2/SKILL.md" ] && "$KIT/$1" --check >/dev/null 2>&1
}
hb_sync=0 op_sync=0
in_sync integrations/hermes/install_heartbeat_skill.sh \
  "${HERMES_SKILL_DEST:-$HOME/.hermes/skills/workflow/heartbeat}" && hb_sync=1
in_sync integrations/hermes/install_opsec_skill.sh \
  "${HERMES_OPSEC_SKILL_DEST:-$HOME/.hermes/skills/security/opsec}" && op_sync=1

old="$(git rev-parse HEAD)"
if [ "$ahead" -eq 0 ]; then
  if ! git merge --ff-only --quiet '@{upstream}' >"$errfile" 2>&1; then
    files="$(grep -E '^[[:space:]]+[^[:space:]]' "$errfile" 2>/dev/null | sed 's/^[[:space:]]*//' | head -n 4 | join ', ')"
    [ -n "$files" ] && finish "$what waiting on $up, but your unsaved edits are in the way ($files), so nothing was changed. The update follows once your agent saves them (close out)" 3600
    finish "$what waiting on $up could not be applied ($(first_error)); nothing was changed" 3600
  fi
else
  dirty="$(git status --porcelain --untracked-files=no 2>/dev/null | cut -c4- | head -n 4 | join ', ')"
  [ -n "$dirty" ] && finish "$what waiting on $up; your copy has unsaved edits ($dirty), so nothing was changed. The update follows once your agent saves them (close out)" 3600
  ident=1
  git var GIT_COMMITTER_IDENT >/dev/null 2>&1 && git var GIT_AUTHOR_IDENT >/dev/null 2>&1 && ident=0
  merge() {
    if [ "$ident" = 1 ]; then
      git -c user.name="Heartbeat updater" -c user.email="heartbeat-updater@localhost" "$@"
    else
      git "$@"
    fi
  }
  if ! merge merge --no-edit --quiet -m "Take Heartbeat updates from $up" '@{upstream}' >"$errfile" 2>&1; then
    clash="$(git diff --name-only --diff-filter=U 2>/dev/null | head -n 4 | join ', ')"
    git merge --abort >/dev/null 2>&1 || git reset --merge >/dev/null 2>&1
    mh="$(git rev-parse --git-path MERGE_HEAD 2>/dev/null)"
    if [ "$(git rev-parse HEAD)" != "$old" ] || { [ -n "$mh" ] && [ -e "$mh" ]; }; then
      finish "WARN the update merge failed and was not undone cleanly; ask your agent to run git status in $KIT and finish or abort the merge" 3600
    fi
    [ -n "$clash" ] && finish "$what on $up change the same lines as your own saved edits ($clash); nothing was changed. Ask your agent: \"merge the Heartbeat update from $up by hand, keeping my project files\""
    finish "$what waiting on $up could not be merged ($(first_error)); nothing was changed" 3600
  fi
fi

new="$(git rev-parse HEAD)"
changed="$(git diff --name-only "$old" "$new" 2>/dev/null)"
touched() { case "$nl$changed" in *"$nl$1"*) return 0 ;; esac; return 1; }
extra=""
if [ "$hb_sync" = 1 ] && touched integrations/hermes/skills/heartbeat/ &&
  "$KIT/integrations/hermes/install_heartbeat_skill.sh" >/dev/null 2>&1; then
  extra="$extra; refreshed Hermes' copy of the Heartbeat skill"
fi
if [ "$op_sync" = 1 ] && touched integrations/hermes/skills/opsec/ &&
  "$KIT/integrations/hermes/install_opsec_skill.sh" >/dev/null 2>&1; then
  extra="$extra; refreshed Hermes' copy of the opsec skill"
fi
skills=0
touched skills/ && skills=1
console=0
touched console/ && console=1
result="updated with $what from $up ($(git rev-parse --short "$old")..$(git rev-parse --short "$new")): $subjects$extra"
write_state "$result" "$((hours * 3600))" "$now" "$skills" "$console"
say "$result"
hints
exit 0

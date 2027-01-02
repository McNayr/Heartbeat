#!/usr/bin/env bash
# Heartbeat launch step: make sure the Heartbeat Console web app answers at
# http://127.0.0.1:8787, with the orchestrator gateway (127.0.0.1:8643) behind
# its chat panel. Operator request 2026-11-09: the Heartbeat launch brings it
# online unless a session already did. Called by preflight.sh Step 5 and by the
# `resume <project>` startup batch.
#
# Idempotent and quick: when the Console already answers it only reports. When
# it does not, it runs the Console repo's own scripts (scripts/orchestrator-
# gateway.sh run, scripts/dev.sh) as transient systemd user units, so they
# outlive the pane and the session that started them. Nothing is installed or
# enabled; the units end at logout or reboot (the next launch starts them
# again), and both servers bind 127.0.0.1 only. A lock keeps panes that open
# together from starting two copies. An orchestrator gateway that `hermes update`
# relaunched inside a Herdr pane (that pane's cgroup and hc identity) is moved
# back under its unit when idle; --status only reports it.
#
# Usage: console_up.sh            ensure, then report (one or two lines)
#        console_up.sh --status   report only, read-only (preflight --check)
#        console_up.sh --restart  stop the units this script started, then ensure
#        console_up.sh --stop     stop the units this script started
#        console_up.sh --restart-web  restart only the web app, not the orchestrator gateway
# Env:   HEARTBEAT_CONSOLE_AUTOSTART=0  report only, never start
#        HEARTBEAT_CONSOLE_WAIT=N       seconds to wait for the Console (default 15,
#                                       180 for a first start)
# Logs:  journalctl --user -u heartbeat-console -u heartbeat-orchestrator-gw
set -uo pipefail

REPO="${HEARTBEAT_CONSOLE_REPO:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)/console}"
PORT="${HEARTBEAT_CONSOLE_PORT:-8787}"
URL="http://127.0.0.1:$PORT"
PROFILE="${ORCHESTRATOR_PROFILE:-orchestrator}"
PHOME="$HOME/.hermes/profiles/$PROFILE"
OPORT="$(sed -n 's/^API_SERVER_PORT=//p' "$PHOME/.env" 2>/dev/null | tail -1)"
OURL="http://127.0.0.1:${OPORT:-8643}"
U_CONSOLE=heartbeat-console
U_ORCH=heartbeat-orchestrator-gw
# Without systemd (some WSL installs) there may be no /run/user folder at all.
run_base="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
[ -d "$run_base" ] && [ -w "$run_base" ] || run_base="${XDG_STATE_HOME:-$HOME/.local/state}"
RUNDIR="${HEARTBEAT_RUNTIME_DIR:-$run_base/heartbeat}"
LOCK="$RUNDIR/console-up.lock"
# The program dev.sh runs is not there yet: this first start downloads Python
# and the packages. The .venv folder alone says nothing: uv makes it before the
# downloads, so a first start that was cut off leaves it behind.
FIRST_START=0
[ -x "$REPO/backend/.venv/bin/uvicorn" ] || FIRST_START=1
WAIT="${HEARTBEAT_CONSOLE_WAIT:-$([ "$FIRST_START" = 1 ] && echo 180 || echo 15)}"
LOGS="journalctl --user -u $U_CONSOLE -u $U_ORCH -n 40"

health() { curl -fs --max-time 5 "$URL/api/health" 2>/dev/null; }
orch_up() { curl -fs --max-time 2 "$OURL/health" >/dev/null 2>&1; }
port_held() { ss -ltnH "sport = :$PORT" 2>/dev/null | grep -q .; }
have_systemd() { command -v systemd-run >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; }
unit_up() { systemctl --user is-active --quiet "$1.service" 2>/dev/null; }
orch_lock_pid() { # print the pid the profile's gateway.lock names when it is alive (pid + start time)
  local pid st
  pid="$(sed -n 's/.*"pid": *\([0-9][0-9]*\).*/\1/p' "$PHOME/gateway.lock" 2>/dev/null)"
  st="$(sed -n 's/.*"start_time": *\([0-9][0-9]*\).*/\1/p' "$PHOME/gateway.lock" 2>/dev/null)"
  [ -n "$pid" ] && [ -r "/proc/$pid/stat" ] || return 1
  [ -z "$st" ] || [ "$(sed -E 's/^.*\) //' "/proc/$pid/stat" | awk '{print $20}')" = "$st" ] || return 1
  printf '%s\n' "$pid"
}
orch_lock_alive() { orch_lock_pid >/dev/null; }
# The gateway can end up outside the unit this script starts: `hermes update` relaunches
# every running profile gateway from the updater's own process, so an update run
# from a Herdr pane leaves the orchestrator in that pane's cgroup with its HC_TERMINAL_ID/HC_SCOPE
# and session markers (2026-11-18), and its `hc run --bg` children attach to that pane.
orch_stray_pid() { # print the live gateway's pid when it is not in $U_ORCH's cgroup
  local pid
  have_systemd || return 1
  pid="$(orch_lock_pid)" || return 1
  grep -q "/$U_ORCH\.service\$" "/proc/$pid/cgroup" 2>/dev/null && return 1
  printf '%s\n' "$pid"
}
orch_tainted() { # $1 = pid: it started with a Herdr pane's or a Hermes session's markers
  tr '\0' '\n' <"/proc/$1/environ" 2>/dev/null |
    grep -Eq '^(HC_TERMINAL_ID|HC_SCOPE|HERMES_INTERACTIVE|HERMES_KANBAN_BOARD)='
}
orch_origin() { # $1 = pid: the hc terminal it inherited, else its cgroup's unit
  local t
  t="$(tr '\0' '\n' <"/proc/$1/environ" 2>/dev/null | sed -n 's/^HC_TERMINAL_ID=//p' | head -1)"
  if [ -n "$t" ]; then printf 'hc terminal %s' "$t"
  else sed -n 's#^0::.*/##p' "/proc/$1/cgroup" 2>/dev/null | head -1; fi
}
orch_idle() { grep -Eq '"active_agents": *0[,}]' "$PHOME/gateway_state.json" 2>/dev/null; }
orch_rehome() { # $1 = stray pid: stop it, then start the gateway again under $U_ORCH (clean env)
  local pid="$1" i
  "$REPO/scripts/orchestrator-gateway.sh" stop >/dev/null 2>&1
  for i in $(seq 1 80); do [ -d "/proc/$pid" ] || break; sleep 0.25; done
  [ -d "/proc/$pid" ] && return 1
  start_bg "$U_ORCH" "Heartbeat Console orchestrator gateway (127.0.0.1:${OPORT:-8643})" -- \
    "$REPO/scripts/orchestrator-gateway.sh" run
}
orch_heal() { # a pane-inherited gateway goes back under $U_ORCH when idle; prints a note for the report
  local pid origin
  pid="$(orch_stray_pid)" || return 0
  origin="$(orch_origin "$pid")"
  if ! orch_tainted "$pid"; then
    printf '; orchestrator gateway pid %s runs outside its unit (%s), left as is' "$pid" "$origin"
  elif ! orch_idle; then
    printf '; WARN orchestrator gateway pid %s was relaunched inside %s and is busy: run console_up.sh again when it is idle' "$pid" "$origin"
  elif orch_rehome "$pid"; then
    printf '; orchestrator gateway moved back under its unit (it had been relaunched inside %s)' "$origin"
  else
    printf '; WARN orchestrator gateway pid %s (relaunched inside %s) did not stop (%s)' "$pid" "$origin" "$LOGS"
  fi
}
# Not pgrep: a gateway's command line is a python bootstrap, and a pattern would
# also match any shell whose command text mentions it. The lock survives a clean
# stop, so it counts only when its pid is alive with the recorded start time.
orch_running() { orch_up || unit_up "$U_ORCH" || orch_lock_alive; }
orch_ready() { # the preconditions orchestrator-gateway.sh run enforces
  [ -f "$PHOME/config.yaml" ] && grep -q '^API_SERVER_ENABLED=true' "$PHOME/.env" 2>/dev/null &&
    grep -Eq '^[[:space:]]*standalone:[[:space:]]*true' "$PHOME/config.yaml" &&
    grep -Eq '^[[:space:]]*dispatch_in_gateway:[[:space:]]*false' "$PHOME/config.yaml"
}
chat_state() { # $1 = /api/health JSON
  if printf '%s' "$1" | grep -Eq '"orchestrator": ?true'; then echo on
  elif orch_running && ! orch_up; then echo "starting"
  else echo off; fi
}
since() { awk -v s="$1" -v e="$EPOCHREALTIME" 'BEGIN { printf "%.1f", e - s }'; }

first_start_note() {
  [ "$FIRST_START" = 0 ] ||
    printf 'Console: the first start downloads some parts and can take a few minutes\n'
}

start_bg() { # unit description [VAR=value ...] -- command...
  local unit="$1" desc="$2" e; shift 2
  local -a envs=()
  while [ "$#" -gt 0 ] && [ "$1" != "--" ]; do envs+=("$1"); shift; done
  shift
  if have_systemd; then
    local -a sets=() props=(-p WorkingDirectory="$REPO")
    for e in "${envs[@]}"; do sets+=("--setenv=$e"); done
    # The orchestrator gateway drains in-flight turns for up to 60 s (cron 30 s) when
    # stopped, and warns at start when its unit allows less than 90 s. User units get the
    # manager's DefaultTimeoutStopSec, 2 s on Omarchy (/etc/systemd/user.conf.d/
    # 10-faster-shutdown.conf): --restart, --stop, logout or shutdown would cut a turn.
    [ "$unit" = "$U_ORCH" ] && props+=(-p TimeoutStopSec=90)
    systemd-run --user --quiet --collect --unit="$unit" --description="$desc" \
      "${props[@]}" "${sets[@]}" "$@" >/dev/null 2>&1
  else # no user bus: detach into its own session, log under $RUNDIR
    (cd "$REPO" && env "${envs[@]}" setsid -f nohup "$@" >>"$RUNDIR/$unit.log" 2>&1 </dev/null)
  fi
}

wait_console() { # seconds own-start -> 0 once /api/health answers; own-start 1: this session holds the lock
  local end=$((SECONDS + $1))
  while [ "$SECONDS" -lt "$end" ]; do
    health >/dev/null && return 0
    if [ "$2" = 1 ]; then
      if have_systemd && ! unit_up "$U_CONSOLE"; then return 1; fi # unit exited
      touch -c "$LOCK" 2>/dev/null # still here: the lock does not count as left behind
    fi
    sleep 0.25
  done
  return 1
}

status() {
  local h pid
  if h="$(health)"; then printf 'Console: up at %s (orchestrator chat %s)\n' "$URL" "$(chat_state "$h")"
  elif port_held; then printf 'Console: WARN port %s is held but %s/api/health does not answer\n' "$PORT" "$URL"
  else printf 'Console: down (the Heartbeat launch starts it: scripts/console_up.sh)\n'; fi
  if pid="$(orch_stray_pid)"; then
    printf 'Console: WARN orchestrator gateway pid %s runs outside its unit (inside %s)%s\n' "$pid" \
      "$(orch_origin "$pid")" "$(orch_tainted "$pid" && printf '; console_up.sh moves it back when idle')"
  fi
}

ensure() {
  local h t0 note=""
  if [ "${HEARTBEAT_CONSOLE_AUTOSTART:-1}" = "0" ]; then status; return; fi
  if h="$(health)"; then
    # Up already. Bring its chat gateway back when it is configured but down, or move a
    # gateway relaunched inside a pane back under its unit.
    if orch_ready && ! orch_running; then
      start_bg "$U_ORCH" "Heartbeat Console orchestrator gateway (127.0.0.1:${OPORT:-8643})" -- \
        "$REPO/scripts/orchestrator-gateway.sh" run
    elif orch_ready; then
      note="$(orch_heal)"
      [ -n "$note" ] && h="$(health)"
    fi
    printf 'Console: up at %s (already running; orchestrator chat %s)%s\n' "$URL" "$(chat_state "$h")" "$note"
    return
  fi
  if port_held && ! unit_up "$U_CONSOLE"; then
    printf 'Console: WARN port %s is held by another process and %s/api/health does not answer; not starting a second copy\n' "$PORT" "$URL"
    return
  fi
  mkdir -p "$RUNDIR"
  if ! mkdir "$LOCK" 2>/dev/null; then
    [ -n "$(find "$LOCK" -maxdepth 0 -mmin +2 2>/dev/null)" ] && rmdir "$LOCK" 2>/dev/null
    if ! mkdir "$LOCK" 2>/dev/null; then # another pane is starting it right now
      if wait_console "$WAIT" 0; then
        h="$(health)"
        printf 'Console: up at %s (another session started it just now; orchestrator chat %s)\n' "$URL" "$(chat_state "$h")"
      else
        printf 'Console: WARN another session is starting it, still not answering after %ss (%s)\n' "$WAIT" "$LOGS"
      fi
      return
    fi
  fi
  trap 'rmdir "$LOCK" 2>/dev/null' EXIT
  if unit_up "$U_CONSOLE"; then # ours, still starting
    first_start_note
    wait_console "$WAIT" 1 && { status; return; }
    printf 'Console: WARN unit %s is running but %s/api/health does not answer (%s)\n' "$U_CONSOLE" "$URL" "$LOGS"
    return
  fi
  if [ ! -x "$REPO/scripts/dev.sh" ]; then
    printf 'Console: WARN %s/scripts/dev.sh not found; not started\n' "$REPO"
    return
  fi
  local -a bridge=()
  if orch_ready; then
    note="$(orch_heal)"
    if ! orch_running; then
      start_bg "$U_ORCH" "Heartbeat Console orchestrator gateway (127.0.0.1:${OPORT:-8643})" -- \
        "$REPO/scripts/orchestrator-gateway.sh" run ||
        printf 'Console: WARN orchestrator gateway did not start (%s)\n' "$LOGS"
    fi
    # dev.sh enables the chat bridge only when the gateway already answers; the
    # gateway is still starting here, so name the bridge explicitly (it checks
    # the gateway's /health on every request).
    bridge=("HEARTBEAT_CONSOLE_BRIDGE=heartbeat_console.orchestrator:HermesApiBridge")
  fi
  first_start_note
  t0=$EPOCHREALTIME
  if ! start_bg "$U_CONSOLE" "Heartbeat Console web app (127.0.0.1:$PORT)" \
    HEARTBEAT_CONSOLE_HOST=127.0.0.1 "HEARTBEAT_CONSOLE_PORT=$PORT" "PATH=$PATH" "${bridge[@]}" -- "$REPO/scripts/dev.sh"; then
    printf 'Console: WARN could not start it (%s)\n' "$LOGS"
    return
  fi
  if wait_console "$WAIT" 1; then
    h="$(health)"
    printf 'Console: started at %s in %ss (orchestrator chat %s)%s\n' "$URL" "$(since "$t0")" "$(chat_state "$h")" "$note"
  else
    printf 'Console: WARN started, but %s/api/health did not answer within %ss (%s)\n' "$URL" "$WAIT" "$LOGS"
  fi
}

# This copy's web app processes that no unit tracks: started without systemd, or
# by hand. Matched by working folder, command line and port, so nothing else is
# hit. One that a systemd unit runs is never listed: a shell with no user bus
# cannot ask systemd about it, but its cgroup says so.
# HEARTBEAT_CGROUP_ROOT stands in for /proc when reading cgroups (tests).
web_pids() {
  local d be
  be="$(cd "$REPO/backend" 2>/dev/null && pwd -P)" || return 0
  for d in /proc/[0-9]*; do
    [ "$(readlink "$d/cwd" 2>/dev/null)" = "$be" ] || continue
    grep -qa 'heartbeat_console\.app:app' "$d/cmdline" 2>/dev/null || continue
    case " $(tr '\0' ' ' 2>/dev/null <"$d/cmdline")" in *" --port $PORT "*) ;; *) continue ;; esac
    grep -q '\.service$' "${HEARTBEAT_CGROUP_ROOT:-/proc}/${d#/proc/}/cgroup" 2>/dev/null && continue
    printf '%s\n' "${d#/proc/}"
  done
}
stop_web_processes() { # 0 when it found any to stop
  local pids i
  pids="$(web_pids)"
  [ -n "$pids" ] || return 1
  # shellcheck disable=SC2086 # one pid per word
  kill $pids 2>/dev/null
  # A session still waiting for that copy holds the start lock for nothing now.
  rmdir "$LOCK" 2>/dev/null
  for i in $(seq 1 40); do
    [ -n "$(web_pids)" ] || return 0
    sleep 0.25
  done
  # shellcheck disable=SC2046
  kill -9 $(web_pids) 2>/dev/null
  sleep 0.5
}
restart_web() {
  if [ "${HEARTBEAT_CONSOLE_AUTOSTART:-1}" != 0 ]; then
    unit_up "$U_CONSOLE" && systemctl --user stop "$U_CONSOLE.service"
    stop_web_processes
  fi
  ensure
}

stop() {
  local u stopped=()
  for u in "$U_CONSOLE" "$U_ORCH"; do
    unit_up "$u" && systemctl --user stop "$u.service" && stopped+=("$u")
  done
  if ! have_systemd && stop_web_processes; then stopped+=("$U_CONSOLE"); fi
  if [ "${#stopped[@]}" -gt 0 ]; then printf 'Console: stopped %s\n' "${stopped[*]}"
  else printf 'Console: no units started by this script are running\n'; fi
  health >/dev/null && printf 'Console: still answering at %s (started outside this script; stop it where it was started)\n' "$URL"
}

# A fresh kit that skipped the Console: say so instead of failing.
if [ ! -f "$REPO/frontend/dist/index.html" ] && ! curl -fsS --max-time 2 "$URL/api/health" >/dev/null 2>&1; then
  builder="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/console_update.sh" # the public kit ships it
  if [ -x "$builder" ]; then
    printf 'Console: not set up yet (build it once: "%s" --build)\n' "$builder"
  else
    printf 'Console: not set up yet (build it once: cd "%s/frontend" && npm ci && npm run build)\n' "$REPO"
  fi
  exit 0
fi

# macOS has no systemd: the Console, and the orchestrator gateway when its profile
# exists, run as background process groups that outlive this shell, remembered by
# pid files. HEARTBEAT_OS=Darwin exercises this path on Linux (tests).
if [ "${HEARTBEAT_OS:-$(uname -s)}" = Darwin ]; then
  RUNDIR="${HEARTBEAT_RUNTIME_DIR:-$HOME/Library/Caches/heartbeat}"
  LOGDIR="${HEARTBEAT_LOG_DIR:-$HOME/Library/Logs/heartbeat}"
  mkdir -p "$RUNDIR" "$LOGDIR"
  answers() { curl -fsS --max-time 2 "$1" >/dev/null 2>&1; }
  bg_stop() {  # name
    local f="$RUNDIR/$1.pid"
    if [ -f "$f" ]; then
      kill -- "-$(cat "$f")" 2>/dev/null || kill "$(cat "$f")" 2>/dev/null || true
      rm -f "$f"
    fi
  }
  bg_start() {  # name, command...
    local name="$1"
    shift
    set -m
    nohup "$@" >>"$LOGDIR/$name.log" 2>&1 </dev/null &
    echo "$!" >"$RUNDIR/$name.pid"
    set +m
  }
  mac_report() {  # word
    local chat=""
    if answers "$OURL/health"; then chat=" (orchestrator chat on)"; fi
    if answers "$URL/api/health"; then
      printf 'Console: %s at %s%s\n' "$1" "$URL" "$chat"
    else
      printf 'Console: down at %s\n' "$URL"
    fi
  }
  case "${1:-}" in
    --status) mac_report up; exit 0 ;;
    --stop) bg_stop "$U_CONSOLE"; bg_stop "$U_ORCH"; printf 'Console: stopped\n'; exit 0 ;;
    --restart) bg_stop "$U_CONSOLE"; bg_stop "$U_ORCH"; sleep 1 ;;
    --restart-web) [ "${HEARTBEAT_CONSOLE_AUTOSTART:-1}" = 0 ] || { bg_stop "$U_CONSOLE"; sleep 1; } ;;
  esac
  if answers "$URL/api/health"; then mac_report up; exit 0; fi
  # Started earlier but unreachable from here (an agent sandbox can block localhost): no second copy.
  if [ -f "$RUNDIR/$U_CONSOLE.pid" ] && kill -0 "$(cat "$RUNDIR/$U_CONSOLE.pid")" 2>/dev/null; then
    printf 'Console: running, not reachable from here; open %s in a browser (log: %s/%s.log)\n' "$URL" "$LOGDIR" "$U_CONSOLE"
    exit 0
  fi
  if [ "${HEARTBEAT_CONSOLE_AUTOSTART:-1}" = 0 ]; then printf 'Console: down at %s (autostart off)\n' "$URL"; exit 0; fi
  if grep -q '^API_SERVER_ENABLED=true' "$PHOME/.env" 2>/dev/null && ! answers "$OURL/health"; then
    bg_start "$U_ORCH" "$REPO/scripts/orchestrator-gateway.sh" run
  fi
  first_start_note
  bg_start "$U_CONSOLE" env HEARTBEAT_CONSOLE_PORT="$PORT" "$REPO/scripts/dev.sh"
  i=0
  while [ "$i" -lt "$WAIT" ]; do
    if answers "$URL/api/health"; then mac_report started; exit 0; fi
    sleep 1
    i=$((i + 1))
  done
  printf 'Console: WARN not answering after %ss; log: %s/%s.log\n' "$WAIT" "$LOGDIR" "$U_CONSOLE"
  exit 0
fi

case "${1:-}" in
  "" | --ensure) ensure ;;
  --status) status ;;
  --stop) stop ;;
  --restart) stop; ensure ;;
  --restart-web) restart_web ;;
  -h | --help) sed -n '2,26p' "$0" ;;
  *) printf 'usage: %s [--status|--stop|--restart|--restart-web]\n' "$0" >&2; exit 2 ;;
esac
exit 0

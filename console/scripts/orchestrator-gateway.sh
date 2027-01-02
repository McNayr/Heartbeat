#!/usr/bin/env bash
# Start the Hermes `orchestrator` profile's own gateway (API server for the Console chat bridge).
#
# The profile is `gateway.standalone: true` (not served by the default/host gateway) and has
# `kanban.dispatch_in_gateway: false` (only the default gateway dispatches kanban cards), so this
# second gateway is safe to run beside the default one. Binds 127.0.0.1:8643 (profile .env).
#
# Every HERMES_* / AI_AGENT variable is stripped first: a gateway started from inside another
# Hermes session would otherwise inherit that session's delegated-child / kanban fences and
# cripple the orchestrator's tools. HC_* / HERDR_* go too: inside a Herdr pane they carry that
# pane's identity (HC_TERMINAL_ID, HC_SCOPE), so `hc run --bg` / `hc wait --children` from the
# orchestrator would attach to the operator's pane (seen 2026-11-18 after `hermes update` in a
# pane relaunched this gateway). HOME/PATH/XDG/DBUS stay so systemd scopes and CLIs work.
#
# Then AI_AGENT=hermes-agent is set again, with the value Hermes gives its children. Hermes also sets
# it inside its running process, but /proc/<pid>/environ shows only what a process started with, and
# that is what the Console reads (docs/TRUST_GUARD.md): without it, a browser her browser tool starts
# counts as the CEO's.
#
# Usage: scripts/orchestrator-gateway.sh [run|status|stop|log]
set -euo pipefail

PROFILE="${ORCHESTRATOR_PROFILE:-orchestrator}"
PROFILE_HOME="${HOME}/.hermes/profiles/${PROFILE}"
LOG="${PROFILE_HOME}/logs/gateway.log"
cmd="${1:-run}"

clean_env() {
  # exec hermes with every HERMES_* / agent-session marker removed (see header).
  local -a args=()
  while IFS='=' read -r name _; do
    case "$name" in
      HERMES_*|AI_AGENT|CLAUDECODE|CLAUDE_CODE*|HC_*|HERDR_*) ;;   # drop agent-session / pane markers
      *) args+=("${name}=${!name}") ;;
    esac
  done < <(env | grep -E '^[A-Za-z_][A-Za-z0-9_]*=')
  exec env -i "${args[@]}" "$@"
}

case "$cmd" in
  run)
    if [[ ! -f "$PROFILE_HOME/config.yaml" ]]; then
      echo "profile '$PROFILE' not found at $PROFILE_HOME (see docs/ORCHESTRATOR.md)" >&2; exit 1
    fi
    grep -q '^API_SERVER_ENABLED=true' "$PROFILE_HOME/.env" || { echo "API_SERVER_ENABLED=true missing in $PROFILE_HOME/.env" >&2; exit 1; }
    grep -Eq '^[[:space:]]*standalone:[[:space:]]*true' "$PROFILE_HOME/config.yaml" || { echo "gateway.standalone: true missing in $PROFILE_HOME/config.yaml — refusing (the host gateway would own this profile)" >&2; exit 1; }
    grep -Eq '^[[:space:]]*dispatch_in_gateway:[[:space:]]*false' "$PROFILE_HOME/config.yaml" || { echo "kanban.dispatch_in_gateway: false missing in $PROFILE_HOME/config.yaml — refusing (two kanban dispatchers)" >&2; exit 1; }
    cd "$HOME"
    clean_env AI_AGENT=hermes-agent hermes -p "$PROFILE" gateway run
    ;;
  status)
    hermes -p "$PROFILE" gateway status
    port="$(grep -E '^API_SERVER_PORT=' "$PROFILE_HOME/.env" | cut -d= -f2)"
    curl -s --max-time 2 "http://127.0.0.1:${port:-8643}/health" && echo
    ;;
  stop)
    hermes -p "$PROFILE" gateway stop
    ;;
  log)
    tail -n "${2:-50}" "$LOG"
    ;;
  *)
    echo "usage: $0 [run|status|stop|log [N]]" >&2; exit 2
    ;;
esac

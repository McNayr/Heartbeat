#!/usr/bin/env bash
# Heartbeat Console dev server: backend on 127.0.0.1:8787, serving ../frontend/dist when built.
#
# Usage: scripts/dev.sh [--reload] [extra uvicorn args]
# Env:   HEARTBEAT_CONSOLE_PORT (default 8787), HEARTBEAT_CONSOLE_HOST (default 127.0.0.1, keep it local),
#        HEARTBEAT_WORKSPACE, HERMES_HOME, CLAUDE_HOME, CODEX_HOME, HERDR_SOCKET_PATH,
#        HEARTBEAT_CONSOLE_FRONTEND_DIST (default <repo>/frontend/dist) — see docs/BACKEND.md.
#        HEARTBEAT_CONSOLE_DEV_PORTS (default none): the Vite ports, for a second Console that `npm run dev` uses.
#        Never set it for the live Console; see docs/FRONTEND.md.
#        HEARTBEAT_MODEL_WATCH=off skips the check for newer models at startup.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND="$REPO_ROOT/backend"
HOST="${HEARTBEAT_CONSOLE_HOST:-127.0.0.1}"
PORT="${HEARTBEAT_CONSOLE_PORT:-8787}"
DIST="${HEARTBEAT_CONSOLE_FRONTEND_DIST:-$REPO_ROOT/frontend/dist}"

if ! command -v uv >/dev/null 2>&1; then
  echo "dev.sh: 'uv' not found on PATH (https://docs.astral.sh/uv/)." >&2
  exit 1
fi

if [[ -f "$DIST/index.html" ]]; then
  echo "dev.sh: serving frontend from $DIST"
else
  echo "dev.sh: no frontend build at $DIST — '/' returns JSON until 'cd frontend && npm run build' has run"
fi

export HEARTBEAT_CONSOLE_FRONTEND_DIST="$DIST"
# Chat bridge: default to the orchestrator profile's API server when it is up
# (scripts/orchestrator-gateway.sh run → 127.0.0.1:8643). Override with
# HEARTBEAT_CONSOLE_BRIDGE (see docs/ORCHESTRATOR.md); set it to "none" to force the 503 stub.
ORCH_URL="${ORCHESTRATOR_API_URL:-http://127.0.0.1:8643}"
if [[ -z "${HEARTBEAT_CONSOLE_BRIDGE:-}" ]]; then
  if command -v curl >/dev/null 2>&1 && curl -fs --max-time 2 "$ORCH_URL/health" >/dev/null 2>&1; then
    export HEARTBEAT_CONSOLE_BRIDGE="heartbeat_console.orchestrator:HermesApiBridge"
    echo "dev.sh: orchestrator gateway reachable at $ORCH_URL — chat bridge enabled"
  else
    echo "dev.sh: orchestrator gateway not reachable at $ORCH_URL — chat returns 503 (start it with scripts/orchestrator-gateway.sh run)"
  fi
elif [[ "$HEARTBEAT_CONSOLE_BRIDGE" == "none" ]]; then
  unset HEARTBEAT_CONSOLE_BRIDGE
fi
# Newer models: report only, in the background, so a slow network never holds up the start. The answer lands in
# ~/.config/heartbeat-console/model-check.json (docs/MODELS_AND_CATALOG.md); nothing is changed here.
if [[ "${HEARTBEAT_MODEL_WATCH:-on}" != "off" ]] && command -v python3 >/dev/null 2>&1; then
  (python3 "$REPO_ROOT/scripts/model_watch.py" check --json --save </dev/null >/dev/null 2>&1 &)
fi
echo "dev.sh: backend on http://$HOST:$PORT  (health: http://$HOST:$PORT/api/health)"
cd "$BACKEND"
# --no-proxy-headers: nothing stands in front of the Console, so X-Forwarded-For must not replace the caller's address
# (approvals.calling_agent also refuses to trust a request that carries it).
exec uv run uvicorn heartbeat_console.app:app --host "$HOST" --port "$PORT" --no-proxy-headers "$@"

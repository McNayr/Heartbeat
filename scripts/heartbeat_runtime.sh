#!/usr/bin/env bash
# Detect the active agent runtime for Heartbeat startup guidance.
# Side-effect free: prints detection only; never runs preflight, spawns agents,
# or changes state. Override with HEARTBEAT_RUNTIME for deterministic tests.

heartbeat_runtime_label() {
  case "$1" in
    claude) printf 'Claude Code' ;;
    codex) printf 'Codex CLI' ;;
    antigravity) printf 'Google Antigravity (agy)' ;;
    gemini) printf 'Gemini CLI' ;;
    hermes) printf 'Hermes Agent' ;;
    generic) printf 'generic shell' ;;
    *) printf 'unknown' ;;
  esac
}

detect_heartbeat_runtime() {
  case "${HEARTBEAT_RUNTIME:-}" in
    claude|codex|antigravity|gemini|hermes|generic)
      printf '%s\n' "$HEARTBEAT_RUNTIME"; return 0 ;;
    agy) printf 'antigravity\n'; return 0 ;;
    claude-code) printf 'claude\n'; return 0 ;;
  esac

  # Environment markers set by the runtimes themselves.
  if [ -n "${HERMES_SESSION_ID:-}" ] || [ -n "${HERMES_INTERACTIVE:-}" ] || [ -n "${HERMES_TUI_DIR:-}" ]; then
    printf 'hermes\n'; return 0
  fi
  if [ -n "${ANTIGRAVITY_CLI:-}" ] || [ -n "${ANTIGRAVITY_AGENT:-}" ] || [ -n "${AGY_SESSION_ID:-}" ]; then
    printf 'antigravity\n'; return 0
  fi
  if [ "${CLAUDECODE:-}" = "1" ] || [ -n "${CLAUDE_CODE_ENTRYPOINT:-}" ]; then
    printf 'claude\n'; return 0
  fi
  if [ -n "${GEMINI_CLI:-}" ]; then
    printf 'gemini\n'; return 0
  fi

  # Fall back to process ancestry.
  local ancestry="${HEARTBEAT_TEST_ANCESTRY:-}"
  if [ -z "$ancestry" ] && command -v ps >/dev/null 2>&1; then
    local pid="$$" guard=0 row
    while [ "$pid" -gt 1 ] 2>/dev/null && [ "$guard" -lt 40 ]; do
      row="$(ps -p "$pid" -o ppid= -o comm= -o args= 2>/dev/null || true)"
      [ -n "$row" ] || break
      ancestry="$ancestry
$row"
      pid="$(printf '%s\n' "$row" | awk '{print $1}')"
      [ -n "$pid" ] || break
      guard=$((guard + 1))
    done
  fi

  if printf '%s\n' "$ancestry" | grep -Eiq 'hermes_cli\.main|/hermes-agent/|(^|[ /])hermes([ ]|$)'; then
    printf 'hermes\n'; return 0
  fi
  if printf '%s\n' "$ancestry" | grep -Eiq 'antigravity-cli|(^|[ /])agy([ ]|$)|/\.gemini/antigravity-cli'; then
    printf 'antigravity\n'; return 0
  fi
  if printf '%s\n' "$ancestry" | grep -Eiq '(^|[ /])claude([ ]|$)|@anthropic-ai/claude-code'; then
    printf 'claude\n'; return 0
  fi
  if printf '%s\n' "$ancestry" | grep -Eiq '(^|[ /])codex([ ]|$)|codex_core|/\.codex/tmp/arg0/codex-arg0'; then
    printf 'codex\n'; return 0
  fi
  if printf '%s\n' "$ancestry" | grep -Eiq '(^|[ /])gemini([ ]|$)|@google/gemini-cli'; then
    printf 'gemini\n'; return 0
  fi

  case ":${HEARTBEAT_TEST_PATH:-${PATH:-}}:" in
    *"/.codex/tmp/arg0/codex-arg0"*) printf 'codex\n'; return 0 ;;
  esac

  printf 'generic\n'
}

print_heartbeat_runtime_guidance() {
  local runtime="${1:-$(detect_heartbeat_runtime)}"
  printf 'Runtime: %s\n' "$(heartbeat_runtime_label "$runtime")"
  case "$runtime" in
    hermes)
      printf 'Runtime note: the Heartbeat skill comes from integrations/hermes/install_heartbeat_skill.sh; Codex TOMLs are routing material, not Hermes skills.\n' ;;
    claude)
      printf 'Runtime note: CLAUDE.md imports AGENTS.md; map roles to Explore/Plan/general-purpose subagents (RUNTIMES.md).\n' ;;
    codex)
      printf 'Runtime note: AGENTS.md applies; check the pin ledger in AGENT_MAINTENANCE.md before relying on a custom agent.\n' ;;
    antigravity)
      printf 'Runtime note: AGENTS.md applies; corp-sdlc-orchestrator is opt-in for explicit full-team requests only (RUNTIMES.md).\n' ;;
    gemini)
      printf 'Runtime note: GEMINI.md points to AGENTS.md; skills load from ~/.agents/skills.\n' ;;
    generic)
      printf 'Runtime note: generic shell; this launcher prints the startup path for an agent or a human operator.\n' ;;
  esac
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  print_heartbeat_runtime_guidance "$(detect_heartbeat_runtime)"
fi

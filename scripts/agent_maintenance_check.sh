#!/usr/bin/env bash
# Read-only agent-layer summary for preflight. Derives counts from disk so the
# output cannot drift from reality.
set -euo pipefail

BASE="${HEARTBEAT_HOME:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"
AGENTS_DIR="$HOME/.codex/agents"

printf '\nAgent Maintenance Check\n=======================\n\n'
if [ -d "$AGENTS_DIR" ]; then
  total="$(find "$AGENTS_DIR" -maxdepth 1 -name '*.toml' | wc -l)"
  printf 'Local catalog: %s TOMLs in %s\n' "$total" "$AGENTS_DIR"
  printf 'Model pins:\n'
  grep -h '^model *=' "$AGENTS_DIR"/*.toml 2>/dev/null | sed 's/model *= *//; s/"//g' | sort | uniq -c | sed 's/^/  /'
else
  printf 'Local catalog: %s not found\n' "$AGENTS_DIR"
fi
printf '\nCompatibility ledger: %s (see "Compatibility Ledger")\n' "$BASE/AGENT_MAINTENANCE.md"
unverified="$(grep -c '\*\*unverified\*\*' "$BASE/AGENT_MAINTENANCE.md" || true)"
printf 'Unverified runtime rows: %s (run the Runtime Smoke Test before relying on them)\n' "$unverified"
printf 'Upstream check: %s\n\n' "$BASE/scripts/agent_upstream_check.sh"

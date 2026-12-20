#!/usr/bin/env bash
# Heartbeat launcher: prints the runtime, the startup ladder, and the
# registered project briefs in PROJECTS.md priority order. Read-only.
set -euo pipefail

root="${HEARTBEAT_HOME:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"
# shellcheck source=../scripts/heartbeat_runtime.sh
source "$root/scripts/heartbeat_runtime.sh"
runtime="$(detect_heartbeat_runtime)"

printf '\nHeartbeat\n================\n\n'
print_heartbeat_runtime_guidance "$runtime"

printf '\nStartup ladder (START_HERE.md):\n'
printf '  1. Orient from files (below), not memory\n'
printf '  2. Offer preflight: %s\n' "'$root/scripts/preflight.sh'"
printf '  3. Present resume candidates in priority order; ask what to resume\n'
printf '  4. Open only the chosen brief, then the project README, CURRENT_STATE, SESSION_SAVE, TODO, CHRONOLOGY\n'
printf '  5. Close out per SESSION_SHUTDOWN.md (includes a Heartbeat git commit)\n'

printf '\nControl files (open only when a decision needs them):\n'
for f in START_HERE.md PROJECTS.md MISSION_BOARD.md CURRENT_STATE.md WORKFLOW_RULES.md RUNTIMES.md; do
  printf '  - %s\n' "$root/$f"
done

printf '\nRegistered projects (PROJECTS.md priority order):\n'
briefs=()
while IFS= read -r rel; do briefs+=("$rel"); done < <(grep -Eo '\./projects/[A-Za-z0-9._-]+\.md' "$root/PROJECTS.md" | sed 's|^\./||' | awk '!seen[$0]++')
for rel in ${briefs[@]+"${briefs[@]}"}; do
  title="$(grep -m1 '^# ' "$root/$rel" 2>/dev/null | sed 's/^# //; s/ Brief$//')"
  status=""
  if awk -v r="$rel" '$0 ~ "^## Paused" {p=1} p && index($0, r) {f=1} END {exit !f}' "$root/MISSION_BOARD.md"; then
    status=" (paused)"
  fi
  printf '  - %-28s %s%s\n' "${title:-$rel}" "$root/$rel" "$status"
done

printf '\nRecovery rule: orientation -> brief -> CURRENT_STATE -> SESSION_SAVE -> TODO -> CHRONOLOGY -> runbook\n'
printf 'Heartbeat state: %s\n\n' "$(git -C "$root" log -1 --format='last commit %cs %h %s' 2>/dev/null || echo 'not a git repo')"

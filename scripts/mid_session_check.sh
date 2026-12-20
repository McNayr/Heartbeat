#!/usr/bin/env bash
set -euo pipefail

BASE="${HEARTBEAT_HOME:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"

printf '\nHeartbeat Mid-Session Check\n'
printf '=================================\n\n'

printf 'Light alignment path:\n'
printf '  0. Drift? (2 failed fixes, behavior contradicts docs) -> stop changing things\n'
printf '  1. Reopen your current project brief\n'
printf '  2. Reopen CURRENT_STATE.md or RESUME.md\n'
printf '  3. Reopen SESSION_SAVE.md if present\n'
printf '  4. Confirm the next immediate action\n\n'

printf 'Use these control docs only if needed:\n'
printf '  - %s\n' "$BASE/MID_SESSION_CHECK.md"
printf '  - %s\n' "$BASE/ACTIVE_CONTEXT_POLICY.md"
printf '  - %s\n' "$BASE/WORKFLOW_RULES.md"
printf '  - %s\n\n' "$BASE/SESSION_USAGE_STATUS.md"

printf 'Escalate to full preflight only if the session is genuinely drifted:\n'
printf '  %s\n\n' "$BASE/scripts/preflight.sh"

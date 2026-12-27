#!/usr/bin/env bash
set -euo pipefail

BASE="${HEARTBEAT_HOME:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"
CHECK_ONLY="${HEARTBEAT_PREFLIGHT_READONLY:-0}"
if [ "${1:-}" = "--check" ] || [ "${1:-}" = "--check-only" ]; then
  CHECK_ONLY=1
fi

# Updates, before anything else reads the kit: a copy of the public kit checks
# its GitHub repository at most every 12 hours and takes safe updates
# (scripts/update_check.sh, which only the public kit ships: a workspace
# without it skips this). A changed preflight then runs again from the new
# copy. Check modes never download.
if [ "$CHECK_ONLY" != "1" ] && [ -x "$BASE/scripts/update_check.sh" ] && [ -z "${HEARTBEAT_PREFLIGHT_RERUN:-}" ]; then
  hb_head="$(git -C "$BASE" rev-parse -q --verify HEAD 2>/dev/null || true)"
  "$BASE/scripts/update_check.sh" --startup || printf 'Updates: WARN update_check.sh failed\n'
  if [ -n "$hb_head" ] && [ "$hb_head" != "$(git -C "$BASE" rev-parse -q --verify HEAD 2>/dev/null || true)" ]; then
    HEARTBEAT_PREFLIGHT_RERUN=1 HEARTBEAT_UPDATE_DONE="$(date +%s)" exec "$BASE/scripts/preflight.sh" "$@"
  fi
fi

printf '\nHeartbeat Preflight\n'
printf '=========================\n\n'

# The launch brings the Heartbeat Console web app up unless a session already did
# (operator request 2026-11-09). It runs first so a failing self-test (which ends
# preflight) cannot skip it; check modes only report. Never fails preflight.
printf 'Step 0: Heartbeat Console\n'
if [ "$CHECK_ONLY" = "1" ]; then
  "$BASE/scripts/console_up.sh" --status || printf 'Console: status unavailable\n'
else
  "$BASE/scripts/console_up.sh" || printf 'Console: WARN console_up.sh failed\n'
fi

printf '\nStep 1: Heartbeat self-test\n'
HEARTBEAT_IN_PREFLIGHT=1 "$BASE/scripts/self_test.sh"

printf '\nStep 2: Agent maintenance check\n'
"$BASE/scripts/agent_maintenance_check.sh"

printf '\nStep 3: Session usage tracker init\n'
if [ "$CHECK_ONLY" = "1" ]; then
  printf 'Skipped session_usage_init.sh in read-only check mode (SESSION_USAGE_STATUS.md preserved).\n'
else
  "$BASE/scripts/session_usage_init.sh"
fi

# Office (operator request 2026-12-26): with no company yet, one line asks the agent to ask the user once for the
# business's name (scripts/office_name_check.sh: a file check, silent once named or put off with "not now").
office_line="$(bash "$BASE/scripts/office_name_check.sh" "$BASE" 2>/dev/null || true)"
if [ -n "$office_line" ]; then
  printf '\n%s\n' "$office_line"
fi

printf '\nPreflight complete.\n'
printf 'Continue with:\n'
printf '  1. %s\n' "$BASE/START_HERE.md"
printf '  2. %s\n' "$BASE/MISSION_BOARD.md"
printf '  3. %s\n' "$BASE/SESSION_USAGE_STATUS.md"
printf '  4. one brief under %s\n\n' "$BASE/projects"

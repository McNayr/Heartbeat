#!/usr/bin/env bash
set -euo pipefail

BASE="${HEARTBEAT_HOME:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"

printf '\nHeartbeat Monthly OS Review\n'
printf '===========================\n\n'

printf 'Open:\n'
printf '  - %s\n' "$BASE/MONTHLY_OS_REVIEW.md"
printf '  - %s\n' "$BASE/CURRENT_STATE.md"
printf '  - %s\n' "$BASE/IMPROVEMENTS.md"
printf '  - %s\n' "$BASE/AGENT_MAINTENANCE.md"
printf '  - %s\n\n' "$BASE/HEARTBEAT_EVAL_PACK.md"

printf 'Suggested commands:\n'
printf '  %s\n' "$BASE/scripts/self_test.sh"
printf '  %s\n' "$BASE/scripts/agent_upstream_check.sh"
printf '  %s\n' "$BASE/scripts/heartbeat_eval_pack.sh"
printf '  %s\n\n' "$BASE/scripts/install_runtime_links.sh --check"

printf 'Close with: review date, files changed, eval scenarios run, compatibility result, and next three Heartbeat improvements. Log it in logs/OS_REVIEW_LOG.md.\n'

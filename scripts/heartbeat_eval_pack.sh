#!/usr/bin/env bash
set -euo pipefail

BASE="${HEARTBEAT_HOME:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"

printf '\nHeartbeat Eval Pack\n'
printf '===================\n\n'

printf 'Open:\n'
printf '  - %s\n' "$BASE/HEARTBEAT_EVAL_PACK.md"
printf '  - %s\n' "$BASE/CURRENT_STATE.md"
printf '  - %s\n\n' "$BASE/IMPROVEMENTS.md"

printf 'Core scenarios:\n'
printf '  1. startup orientation\n'
printf '  2. Heartbeat resume\n'
printf '  3. project selection\n'
printf '  4. clean resume\n'
printf '  5. drift checkpoint\n'
printf '  6. rate-limit handoff\n'
printf '  7. shutdown\n'
printf '  8. agent upkeep\n'
printf '  9. cross-runtime resume\n\n'

printf 'Record pass, partial, or fail for each scenario.\n'
printf 'Log results in %s; failures become IMPROVEMENTS.md items or doc fixes.\n' "$BASE/logs/EVAL_RESULTS.md"

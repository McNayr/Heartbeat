#!/usr/bin/env bash
set -euo pipefail

BASE="${HEARTBEAT_HOME:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"
STATUS="${HEARTBEAT_USAGE_STATUS_FILE:-$BASE/SESSION_USAGE_STATUS.md}"

start_epoch="$(date +%s)"
start_human="$(date '+%Y-%m-%d %H:%M:%S %Z')"
t25_epoch="$((start_epoch + 13500))"
t10_epoch="$((start_epoch + 16200))"
t5_epoch="$((start_epoch + 17100))"

# GNU date, else BSD date (macOS)
human_at() { date -d "@$1" '+%Y-%m-%d %H:%M:%S %Z' 2>/dev/null || date -r "$1" '+%Y-%m-%d %H:%M:%S %Z'; }
t25_human="$(human_at "$t25_epoch")"
t10_human="$(human_at "$t10_epoch")"
t5_human="$(human_at "$t5_epoch")"

cat >"$STATUS" <<EOF
# Session Usage Status

Last updated: $(date '+%Y-%m-%d')

This file is overwritten by preflight to track the current session's 5-hour
usage checkpoints.

## Current Session

- session started: $start_human
- 25% threshold: $t25_human
- 10% threshold: $t10_human
- 5% threshold: $t5_human
- current phase: normal
- notes: 5-hour tracking is time-based from preflight/startup. Weekly threshold behavior still depends on platform warning signals.
EOF

printf 'Session usage tracker initialized.\n'
printf '  session started: %s\n' "$start_human"
printf '  25%% threshold:   %s\n' "$t25_human"
printf '  10%% threshold:   %s\n' "$t10_human"
printf '  5%% threshold:    %s\n' "$t5_human"

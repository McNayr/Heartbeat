#!/usr/bin/env bash
set -euo pipefail

BASE="${HEARTBEAT_HOME:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"
STATUS="$BASE/SESSION_USAGE_STATUS.md"

if [ $# -lt 1 ]; then
  printf 'Usage: %s <25%% left|10%% left|5%% left> [note]\n' "$0"
  exit 1
fi

phase="$1"
shift || true
note="${*:-platform or user-reported status override}"

case "$phase" in
  "25% left"|"10% left"|"5% left") ;;
  *)
    printf 'Invalid phase: %s\n' "$phase"
    printf 'Expected one of: 25%% left, 10%% left, 5%% left\n'
    exit 1
    ;;
esac

if [ ! -f "$STATUS" ]; then
  printf 'No session usage tracker found.\n'
  printf 'Run preflight or session_usage_init.sh first.\n'
  exit 1
fi

tmp_status="$(mktemp)"
awk -v phase="$phase" -v note="$note" '
  /^- current phase:/ { print "- current phase: " phase; next }
  /^- notes:/ { print "- notes: " note; next }
  { print }
' "$STATUS" >"$tmp_status"
mv "$tmp_status" "$STATUS"

printf 'Session usage override applied.\n'
printf '  current phase: %s\n' "$phase"
printf '  note: %s\n' "$note"


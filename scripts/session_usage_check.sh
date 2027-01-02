#!/usr/bin/env bash
set -euo pipefail

BASE="${HEARTBEAT_HOME:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"
STATUS="$BASE/SESSION_USAGE_STATUS.md"

if [ ! -f "$STATUS" ]; then
  printf 'No session usage tracker found.\n'
  printf 'Run: %s\n' "$BASE/scripts/session_usage_init.sh"
  exit 1
fi

extract_epoch() {
  local label="$1"
  local raw
  raw="$(sed -n "s/^- ${label}: //p" "$STATUS" | head -n1)"
  # BSD date (macOS) first, as its -d is not GNU's; GNU date refuses -j. The stamp is local time with a zone name at the end
  date -j -f '%Y-%m-%d %H:%M:%S' "${raw% *}" +%s 2>/dev/null || date -d "$raw" +%s
}

now_epoch="$(date +%s)"
t25_epoch="$(extract_epoch '25% threshold')"
t10_epoch="$(extract_epoch '10% threshold')"
t5_epoch="$(extract_epoch '5% threshold')"

phase="normal"
message="Normal operating mode."
stage_note=""

if [ "$now_epoch" -ge "$t5_epoch" ]; then
  phase="5% left"
  message="Immediate handoff mode. Stop new work and update save/state docs now."
  stage_note="Handoff mode. Preferred fallback: close out and switch runtime. Staging local Hermes as last resort."
elif [ "$now_epoch" -ge "$t10_epoch" ]; then
  phase="10% left"
  message="Stop expanding scope. Finish the smallest safe unit and prepare handoff."
  stage_note="If the warning is weekly, plan the fallback: switch runtime first (USAGE_AND_LIMITS.md)."
elif [ "$now_epoch" -ge "$t25_epoch" ]; then
  phase="25% left"
  message="Tighten scope. Avoid broad new workstreams and keep work bounded."
fi

tmp_status="$(mktemp)"
sed "s/^- current phase: .*/- current phase: $phase/" "$STATUS" >"$tmp_status"
mv "$tmp_status" "$STATUS"

printf 'Session usage phase: %s\n' "$phase"
printf '%s\n' "$message"
if [ -n "$stage_note" ]; then
  printf '%s\n' "$stage_note"
fi


printf '\nReference:\n'
printf '  %s\n' "$BASE/USAGE_AND_LIMITS.md"
printf '  %s\n' "$BASE/SESSION_USAGE_STATUS.md"

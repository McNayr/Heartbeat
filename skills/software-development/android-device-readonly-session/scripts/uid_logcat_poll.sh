#!/usr/bin/env bash
# Bounded logcat capture of our own app over wireless adb, for a frame log or a playtest log.
# Every INTERVAL s it dumps the new lines of APP_UID only (never other apps' data) since the last
# line kept, and appends them to OUT. When a dump fails (the phone restarted Wireless debugging on
# a new port, or slept), it finds the phone's new IP:PORT through mdns and connects again. Notes go
# to OUT.meta. It stops by itself after ROUNDS rounds and never kills anything, so run it in the
# background and read OUT whenever you like.
# Usage: uid_logcat_poll.sh OUT APP_UID PHONE_IP [ROUNDS] [INTERVAL]
#   APP_UID:  adb shell dumpsys package <pkg> | grep -o 'appId=[0-9]*'
#   PHONE_IP: the IP part of the phone's _adb-tls-connect service (adb mdns services)
# Lines compare by their `-v time` stamp (MM-DD hh:mm:ss.mmm, the phone's clock), so a capture must
# not span New Year.
set -u
ADB="${ADB:-${ANDROID_HOME:-$HOME/.local/share/android-sdk}/platform-tools/adb}"
OUT=$1
APP_UID=$2
IP=$3
ROUNDS=${4:-180}
INTERVAL=${5:-20}
find_serial() {
  "$ADB" devices | awk -v ip="$IP" 'NR>1 && $2=="device" && index($1, ip":")==1 {print $1}' | head -1
}
phone_clock() {
  "$ADB" -s "$1" shell date "'+%m-%d %H:%M:%S.000'" 2>/dev/null | tr -d '\r'
}
S=$(find_serial)
since=""
[ -n "$S" ] && since=$(phone_clock "$S")
echo "# start $(date '+%Y-%m-%d %H:%M:%S') serial [$S] phone clock [$since] rounds $ROUNDS" >> "$OUT.meta"
for _ in $(seq 1 "$ROUNDS"); do
  tmp=$(mktemp)
  if [ -n "$S" ] && [ -n "$since" ] && timeout 15 "$ADB" -s "$S" logcat -d -v time --uid="$APP_UID" -T "$since" > "$tmp" 2>/dev/null; then
    awk -v s="$since" 'substr($0, 1, 18) > s' "$tmp" >> "$OUT"
    last=$(tail -n 1 "$OUT" 2>/dev/null | cut -c1-18)
    case "$last" in [01][0-9]-[0-3][0-9]\ *) since="$last" ;; esac
  else
    echo "# $(date '+%H:%M:%S') dump failed on [$S]; looking for the phone" >> "$OUT.meta"
    n=$("$ADB" mdns services | awk -v ip="$IP" '/_adb-tls-connect/ && index($NF, ip":")==1 {print $NF}' | head -1)
    if [ -n "$n" ]; then
      "$ADB" connect "$n" > /dev/null 2>&1
      S=$n
      [ -z "$since" ] && since=$(phone_clock "$S")
      echo "# $(date '+%H:%M:%S') now [$S]" >> "$OUT.meta"
    fi
  fi
  rm -f "$tmp"
  sleep "$INTERVAL"
done
echo "# end $(date '+%Y-%m-%d %H:%M:%S')" >> "$OUT.meta"

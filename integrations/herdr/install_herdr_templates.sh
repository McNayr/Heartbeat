#!/usr/bin/env bash
# Install (or check) the Heartbeat herdr-core templates:
#   integrations/herdr/templates/heartbeat-*.md  ->  ~/.config/herdr-core/templates/
#
#   install_herdr_templates.sh            copy every heartbeat-*.md (additive; only those names)
#   install_herdr_templates.sh --check    exit 1 when any installed copy is missing or differs
#
# Only files named heartbeat-*.md are ever written, so templates with other names
# (the operator's own `reviewer.md`, ...) are never touched. Nothing is deleted.
# HERDR_CORE_TEMPLATES_DIR overrides the destination (tests).
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/templates"
DEST="${HERDR_CORE_TEMPLATES_DIR:-$HOME/.config/herdr-core/templates}"
CHECK=0
[ "${1:-}" = "--check" ] && CHECK=1

shopt -s nullglob
sources=("$SRC"/heartbeat-*.md)
[ "${#sources[@]}" -gt 0 ] || { printf 'No heartbeat-*.md templates in %s\n' "$SRC" >&2; exit 1; }

if [ "$CHECK" = 1 ]; then
  rc=0
  for f in "${sources[@]}"; do
    n="$(basename "$f")"
    if [ ! -f "$DEST/$n" ]; then
      printf 'herdr template missing: %s/%s\n' "$DEST" "$n" >&2; rc=1
    elif ! cmp -s "$f" "$DEST/$n"; then
      printf 'herdr template drift: %s/%s differs from %s/%s\n' "$DEST" "$n" "$SRC" "$n" >&2; rc=1
    fi
  done
  [ "$rc" = 0 ] && printf 'herdr templates in sync (%d): %s\n' "${#sources[@]}" "$DEST"
  exit "$rc"
fi

mkdir -p "$DEST"
for f in "${sources[@]}"; do
  n="$(basename "$f")"
  case "$n" in heartbeat-*.md) ;; *) continue ;; esac   # belt and braces: never another name
  cp "$f" "$DEST/$n"
  printf 'installed %s\n' "$DEST/$n"
done

# When hc is around, let it parse what we installed (an `error` field means a bad file).
if command -v hc >/dev/null 2>&1 && [ -z "${HERDR_CORE_TEMPLATES_DIR:-}" ]; then
  hc templates --json 2>/dev/null | python3 -c '
import json, sys
try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(0)
for t in data.get("templates", []):
    if str(t.get("name", "")).startswith("heartbeat-"):
        print(("hc: " + t["name"] + (" ERROR " + str(t["error"]) if t.get("error") else " ok")))
' || true
fi
printf 'Run one with: hc run --bg --name <slug>-<lane> --cwd <repo> heartbeat-worker-a "<task>"\n'

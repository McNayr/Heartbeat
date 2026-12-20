#!/usr/bin/env bash
set -euo pipefail

SRC="${HEARTBEAT_HOME:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)}/integrations/hermes/skills/heartbeat"
DEST="${HERMES_SKILL_DEST:-$HOME/.hermes/skills/workflow/heartbeat}"

if [ ! -f "$SRC/SKILL.md" ]; then
  printf 'Missing source skill: %s/SKILL.md\n' "$SRC" >&2
  exit 1
fi

if [ "${1:-}" = "--check" ]; then
  if [ ! -f "$DEST/SKILL.md" ]; then
    printf 'Hermes skill missing at destination: %s/SKILL.md\n' "$DEST" >&2
    exit 1
  fi
  if ! cmp -s "$SRC/SKILL.md" "$DEST/SKILL.md"; then
    printf 'Hermes skill drift detected between %s/SKILL.md and %s/SKILL.md\n' "$SRC" "$DEST" >&2
    exit 1
  fi
  printf 'Hermes skill in sync: %s/SKILL.md\n' "$DEST"
  exit 0
fi

mkdir -p "$DEST"
cp "$SRC/SKILL.md" "$DEST/SKILL.md"
if [ -d "$SRC/references" ]; then
  mkdir -p "$DEST/references"
  cp -a "$SRC/references/." "$DEST/references/"
  # Prune references that no longer exist in the source (consolidated or
  # archived in Heartbeat) so the installed skill stays slim; never delete —
  # park them under the skills archive with a date stamp.
  PRUNE_DIR="$(dirname "$(dirname "$DEST")")/.archive/heartbeat-references-$(date +%Y-%m-%d)"
  for f in "$DEST"/references/*; do
    [ -e "$f" ] || continue
    if [ ! -e "$SRC/references/$(basename "$f")" ]; then
      mkdir -p "$PRUNE_DIR"
      mv "$f" "$PRUNE_DIR/"
      printf 'Pruned stale reference to %s/%s\n' "$PRUNE_DIR" "$(basename "$f")"
    fi
  done
fi

printf 'Installed Heartbeat Hermes skill to: %s\n' "$DEST"
printf 'Restart Hermes or load with: hermes -s heartbeat\n'
printf 'Startup phrase: Open Heartbeat\n'

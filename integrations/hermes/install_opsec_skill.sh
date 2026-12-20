#!/usr/bin/env bash
# Install (or verify) the Hermes `opsec` skill from this repo into the default
# Hermes profile. Mirrors install_heartbeat_skill.sh.
#   install_opsec_skill.sh           copy SKILL.md, references/, scripts/, templates/, .opsec-allowlist
#   install_opsec_skill.sh --check   verify the installed copy is identical (non-zero exit on drift)
set -euo pipefail

SRC="${HEARTBEAT_HOME:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)}/integrations/hermes/skills/opsec"
DEST="${HERMES_OPSEC_SKILL_DEST:-$HOME/.hermes/skills/security/opsec}"

if [ ! -f "$SRC/SKILL.md" ]; then
  printf 'Missing source skill: %s/SKILL.md\n' "$SRC" >&2
  exit 1
fi

if [ "${1:-}" = "--check" ]; then
  if [ ! -f "$DEST/SKILL.md" ]; then
    printf 'Hermes skill missing at destination: %s/SKILL.md\n' "$DEST" >&2
    exit 1
  fi
  if ! diff -rq "$SRC" "$DEST" >/dev/null; then
    printf 'Hermes skill drift detected between %s and %s:\n' "$SRC" "$DEST" >&2
    diff -rq "$SRC" "$DEST" >&2 || true
    exit 1
  fi
  printf 'Hermes skill in sync: %s\n' "$DEST"
  exit 0
fi

mkdir -p "$DEST"
cp -a "$SRC/." "$DEST/"

# Park files that no longer exist in the source under the skills archive with a
# date stamp (never delete) so the installed skill stays identical to the repo.
PRUNE_DIR="$(dirname "$(dirname "$DEST")")/.archive/opsec-stale-$(date +%Y-%m-%d)"
while IFS= read -r -d '' f; do
  rel="${f#"$DEST"/}"
  if [ ! -e "$SRC/$rel" ]; then
    mkdir -p "$PRUNE_DIR/$(dirname "$rel")"
    mv "$f" "$PRUNE_DIR/$rel"
    printf 'Pruned stale file to %s/%s\n' "$PRUNE_DIR" "$rel"
  fi
done < <(find "$DEST" -type f -print0)
find "$DEST" -type d -empty -not -path "$DEST" -delete 2>/dev/null || true

printf 'Installed opsec Hermes skill to: %s\n' "$DEST"
printf 'Load with: skill_view(name=%s) or hermes -s opsec\n' "'opsec'"
printf 'Self-test: bash %s/scripts/selftest.sh\n' "$DEST"
printf 'Opt-in pre-push hook: cp %s/templates/pre-push <repo>/.git/hooks/pre-push && chmod +x <repo>/.git/hooks/pre-push\n' "$DEST"

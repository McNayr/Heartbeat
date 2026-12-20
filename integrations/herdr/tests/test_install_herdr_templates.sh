#!/usr/bin/env bash
# Tests for integrations/herdr/install_herdr_templates.sh (temp template dir via HERDR_CORE_TEMPLATES_DIR).
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALLER="$HERE/../install_herdr_templates.sh"
SRC="$HERE/../templates"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/hermes-verify-herdr-templates.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT
FAIL=0
ok()  { printf 'PASS: %s\n' "$1"; }
bad() { printf 'FAIL: %s\n' "$1"; FAIL=1; }
DEST="$TMP/templates"

# 0. every source template is heartbeat-prefixed and has the frontmatter hc needs
for f in "$SRC"/*.md; do
  n="$(basename "$f")"
  case "$n" in heartbeat-*.md) ;; *) bad "template without heartbeat- prefix: $n" ;; esac
  head -1 "$f" | grep -qx -- '---' || bad "$n does not start with frontmatter"
  for key in name description command; do grep -Eq "^$key: " "$f" || bad "$n lacks '$key:'"; done
  grep -Eq "^name: ${n%.md}\$" "$f" || bad "$n: name must equal the file name"
done
ok "source templates checked"

# 1. --check before install fails
HERDR_CORE_TEMPLATES_DIR="$DEST" bash "$INSTALLER" --check >/dev/null 2>&1 && bad "--check passed before install" || ok "--check fails before install"

# 2. install copies every heartbeat-*.md and nothing else; a foreign file survives
mkdir -p "$DEST"; printf 'mine\n' > "$DEST/reviewer.md"; printf 'old\n' > "$DEST/heartbeat-worker-a.md"
HERDR_CORE_TEMPLATES_DIR="$DEST" bash "$INSTALLER" >/dev/null 2>&1 || bad "installer exited non-zero"
for f in "$SRC"/*.md; do cmp -s "$f" "$DEST/$(basename "$f")" || bad "not installed or differs: $(basename "$f")"; done
[ "$(cat "$DEST/reviewer.md")" = "mine" ] && ok "foreign template untouched" || bad "foreign template overwritten"
[ "$(ls "$DEST" | grep -vc '^heartbeat-')" = 1 ] && ok "only heartbeat- files added" || bad "unexpected files in dest: $(ls "$DEST")"

# 3. --check after install passes; drift fails it again
HERDR_CORE_TEMPLATES_DIR="$DEST" bash "$INSTALLER" --check >/dev/null 2>&1 && ok "--check passes after install" || bad "--check fails after install"
printf 'drift\n' >> "$DEST/heartbeat-worker-b.md"
HERDR_CORE_TEMPLATES_DIR="$DEST" bash "$INSTALLER" --check >/dev/null 2>&1 && bad "--check ignores drift" || ok "--check detects drift"

bash -n "$INSTALLER" && ok "bash -n clean" || bad "bash -n failed"
exit $FAIL

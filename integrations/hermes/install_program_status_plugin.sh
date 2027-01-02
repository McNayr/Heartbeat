#!/usr/bin/env bash
# Install (or check) the `program-status` Hermes plugin — OSC 7501 Program Status
# reports that give Hermes sessions a real working/blocked/done status in
# herdr-core (`hc get <t>`), Ghostty and other OSC-7501 terminals.
#
#   install_program_status_plugin.sh [--profile NAME] [--check]
#
# Copies __init__.py + plugin.yaml (never the tests) into
#   $HERMES_HOME/plugins/program-status/                 (default profile)
#   $HERMES_HOME/profiles/NAME/plugins/program-status/   (--profile NAME)
# Additive: only those two files are written; anything else in the target
# directory is left alone. It never edits config.yaml — it prints the two
# config changes the operator has to approve (plugins.enabled and
# terminal.client_env_passthrough). --check exits 1 when the installed copy is
# missing or differs from the repo copy.
set -euo pipefail

SRC="${HEARTBEAT_HOME:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)}/integrations/hermes/plugins/program-status"
HOME_DIR="${HERMES_HOME:-$HOME/.hermes}"
PROFILE=""
CHECK=0

while [ $# -gt 0 ]; do
  case "$1" in
    --profile) PROFILE="${2:-}"; shift 2 ;;
    --profile=*) PROFILE="${1#--profile=}"; shift ;;
    --check) CHECK=1; shift ;;
    -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
    *) printf 'unknown argument: %s\n' "$1" >&2; exit 2 ;;
  esac
done

if [ -n "$PROFILE" ]; then
  DEST="$HOME_DIR/profiles/$PROFILE/plugins/program-status"
  CONFIG="$HOME_DIR/profiles/$PROFILE/config.yaml"
else
  DEST="$HOME_DIR/plugins/program-status"
  CONFIG="$HOME_DIR/config.yaml"
fi

for f in __init__.py plugin.yaml; do
  [ -f "$SRC/$f" ] || { printf 'Missing source file: %s/%s\n' "$SRC" "$f" >&2; exit 1; }
done

if [ "$CHECK" = 1 ]; then
  rc=0
  for f in __init__.py plugin.yaml; do
    if [ ! -f "$DEST/$f" ]; then
      printf 'program-status plugin missing: %s/%s\n' "$DEST" "$f" >&2; rc=1
    elif ! cmp -s "$SRC/$f" "$DEST/$f"; then
      printf 'program-status plugin drift: %s/%s differs from %s/%s\n' "$DEST" "$f" "$SRC" "$f" >&2; rc=1
    fi
  done
  [ "$rc" = 0 ] && printf 'program-status plugin in sync: %s\n' "$DEST"
  exit "$rc"
fi

mkdir -p "$DEST"
for f in __init__.py plugin.yaml; do
  cp "$SRC/$f" "$DEST/$f"
done
printf 'Installed program-status plugin to: %s\n' "$DEST"

enabled=no; passthrough=no
if [ -f "$CONFIG" ]; then
  grep -Eq '^[[:space:]]*-[[:space:]]*program-status[[:space:]]*$' "$CONFIG" && enabled=yes
  grep -Eq 'client_env_passthrough:.*PROGRAM_STATUS_TTY|^[[:space:]]*-[[:space:]]*PROGRAM_STATUS_TTY[[:space:]]*$' "$CONFIG" && passthrough=yes
fi
cat <<EOF

Config ($CONFIG) — not edited by this script:
  plugins.enabled contains program-status ........ $enabled
  terminal.client_env_passthrough has PROGRAM_STATUS_TTY ... $passthrough

If either says "no", add (operator approval for the default profile):

plugins:
  enabled:
    - program-status
terminal:
  client_env_passthrough:
    - PROGRAM_STATUS_TTY
    - HC_TERMINAL_ID

Interactive CLI sessions already work without the passthrough entries (the
plugin finds the terminal through the CLI's own breadcrumb); the entries add
one-shot runs (\`hermes -z\`, \`chat -q --oneshot\`) and \`hermes-hb\`-launched
sessions. A running gateway for the profile loads plugins at start: restart it
(\`hermes --profile NAME gateway restart\`) or let an auto-started one exit.
EOF

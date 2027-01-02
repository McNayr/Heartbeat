#!/usr/bin/env bash
# Install (or verify) the eight thinking skills into the default Hermes profile. The whole folder goes
# together: LICENSE-LifeOS.txt, the MIT notice for the LifeOS skills, is copied with the skills.
#   install_thinking_skills.sh           copy the folder to ~/.hermes/skills/thinking
#   install_thinking_skills.sh --check   report only; exit 1 when it is missing or differs
#   install_thinking_skills.sh --force   also replace a copy that differs (the old one is moved, never deleted)
# HERMES_THINKING_SKILLS_DEST overrides the destination (another profile's skills/thinking folder).
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$here/skills/thinking"
DEST="${HERMES_THINKING_SKILLS_DEST:-$HOME/.hermes/skills/thinking}"
check=0 force=0
for a in "$@"; do
  case "$a" in
    --check) check=1 ;;
    --force) force=1 ;;
    -h|--help) sed -n '2,6p' "$0"; exit 0 ;;
    *) echo "unknown option: $a" >&2; exit 2 ;;
  esac
done

if [ ! -f "$SRC/LICENSE-LifeOS.txt" ]; then
  printf 'Missing source folder (no LICENSE-LifeOS.txt): %s\n' "$SRC" >&2
  exit 1
fi

backup="${XDG_STATE_HOME:-$HOME/.local/state}/heartbeat-kit/skill-backups/$(date +%Y%m%d-%H%M%S)"
# same files with the same bytes, ignoring __pycache__, *.pyc and dotfiles
# (find and cmp only: works with the macOS, Linux and BusyBox tools)
list_files() { (cd "$1" && find . -type f ! -path '*/__pycache__/*' ! -name '*.pyc' ! -name '.*' | LC_ALL=C sort); }
same_tree() {
  local f
  [ "$(list_files "$1")" = "$(list_files "$2")" ] || return 1
  while IFS= read -r f; do cmp -s "$1/$f" "$2/$f" || return 1; done < <(list_files "$1")
}

if [ ! -e "$DEST" ]; then
  if [ "$check" = 1 ]; then
    printf 'Thinking skills not installed: %s is missing\n' "$DEST"
    exit 1
  fi
  mkdir -p "$(dirname "$DEST")"
  cp -R "$SRC" "$DEST"
  printf 'Installed thinking skills to: %s\n' "$DEST"
elif same_tree "$SRC" "$DEST"; then
  printf 'Thinking skills up to date: %s\n' "$DEST"
elif [ "$check" = 0 ] && [ "$force" = 1 ]; then
  mkdir -p "$backup"
  mv "$DEST" "$backup/thinking"
  cp -R "$SRC" "$DEST"
  printf 'Replaced thinking skills at %s (old copy in %s/thinking)\n' "$DEST" "$backup"
else
  printf 'Thinking skills differ from this kit: %s (yours stays; --force replaces it, old copy kept)\n' "$DEST"
  [ "$check" = 1 ] && exit 1
fi

printf 'Check one in a new Hermes session: skill_view(name=%s)\n' "'first-principles'"

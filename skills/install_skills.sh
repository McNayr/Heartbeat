#!/usr/bin/env bash
# Install this kit's Hermes skills into ~/.hermes/skills (HERMES_SKILLS_DIR overrides it).
#   --check   report only; exit 1 when a skill is missing or differs
#   --force   also replace skills that differ (old copies go to ~/.local/state/heartbeat-kit/)
# The Heartbeat and opsec skills have their own installers in integrations/hermes/.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
dest="${HERMES_SKILLS_DIR:-$HOME/.hermes/skills}"
check=0 force=0
for a in "$@"; do
  case "$a" in
    --check) check=1 ;;
    --force) force=1 ;;
    -h|--help) sed -n '2,5p' "$0"; exit 0 ;;
    *) echo "unknown option: $a" >&2; exit 2 ;;
  esac
done
backup="${XDG_STATE_HOME:-$HOME/.local/state}/heartbeat-kit/skill-backups/$(date +%Y%m%d-%H%M%S)"
# same files with the same bytes, ignoring __pycache__, *.pyc and dotfiles
# (find and cmp only: works with the macOS, Linux and BusyBox tools)
list_files() { (cd "$1" && find . -type f ! -path '*/__pycache__/*' ! -name '*.pyc' ! -name '.*' | LC_ALL=C sort); }
same_tree() {
  local f
  [ "$(list_files "$1")" = "$(list_files "$2")" ] || return 1
  while IFS= read -r f; do cmp -s "$1/$f" "$2/$f" || return 1; done < <(list_files "$1")
}
new=0 same=0 differ=0
while IFS= read -r md; do
  rel="${md#"$here"/}"
  rel="${rel%/SKILL.md}"
  if [ ! -e "$dest/$rel" ]; then
    new=$((new + 1))
    echo "new: $rel"
    if [ "$check" = 0 ]; then
      mkdir -p "$dest/$(dirname "$rel")"
      cp -R "$here/$rel" "$dest/$rel"
    fi
  elif same_tree "$here/$rel" "$dest/$rel"; then
    same=$((same + 1))
  elif [ "$check" = 0 ] && [ "$force" = 1 ]; then
    differ=$((differ + 1))
    mkdir -p "$backup/$(dirname "$rel")"
    mv "$dest/$rel" "$backup/$rel"
    cp -R "$here/$rel" "$dest/$rel"
    echo "replaced: $rel (old copy in $backup)"
  else
    differ=$((differ + 1))
    echo "differs: $rel (yours stays; --force replaces it)"
  fi
done < <(find "$here" -mindepth 3 -maxdepth 3 -name SKILL.md | sort)
echo "skills: $new new, $same up to date, $differ differ ($dest)"
if [ "$check" = 1 ] && [ $((new + differ)) -gt 0 ]; then exit 1; fi
exit 0

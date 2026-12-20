#!/usr/bin/env bash
# Install the agent catalogs: claude-code/*.md into ~/.claude/agents and codex/*.toml
# into ~/.codex/agents (CLAUDE_AGENTS_DIR and CODEX_AGENTS_DIR override them).
#   --check            report only; exit 1 when a file is missing or differs
#   --force            also replace files that differ (old copies go to ~/.local/state/heartbeat-kit/)
#   --claude, --codex  only that catalog
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
check=0 force=0 only=""
for a in "$@"; do
  case "$a" in
    --check) check=1 ;;
    --force) force=1 ;;
    --claude) only=claude ;;
    --codex) only=codex ;;
    -h|--help) sed -n '2,6p' "$0"; exit 0 ;;
    *) echo "unknown option: $a" >&2; exit 2 ;;
  esac
done
backup="${XDG_STATE_HOME:-$HOME/.local/state}/heartbeat-kit/agent-backups/$(date +%Y%m%d-%H%M%S)"
left=0
install_set() {  # name, source folder, file pattern, destination
  local name="$1" src="$2" pat="$3" dest="$4" new=0 same=0 differ=0 f base
  [ "$check" = 1 ] || mkdir -p "$dest"
  for f in "$src"/$pat; do
    base="$(basename "$f")"
    if [ ! -e "$dest/$base" ]; then
      new=$((new + 1))
      [ "$check" = 1 ] || cp "$f" "$dest/$base"
    elif cmp -s "$f" "$dest/$base"; then
      same=$((same + 1))
    else
      differ=$((differ + 1))
      if [ "$check" = 0 ] && [ "$force" = 1 ]; then
        mkdir -p "$backup/$name"
        cp "$dest/$base" "$backup/$name/$base"
        cp "$f" "$dest/$base"
        echo "replaced: $dest/$base (old copy in $backup/$name)"
      else
        echo "differs: $dest/$base"
      fi
    fi
  done
  echo "$name: $new new, $same up to date, $differ differ ($dest)"
  left=$((left + new + differ))
}
[ "$only" = codex ] || install_set claude-code "$here/claude-code" '*.md' "${CLAUDE_AGENTS_DIR:-$HOME/.claude/agents}"
[ "$only" = claude ] || install_set codex "$here/codex" '*.toml' "${CODEX_AGENTS_DIR:-$HOME/.codex/agents}"
if [ "$check" = 1 ] && [ "$left" -gt 0 ]; then exit 1; fi
exit 0

#!/usr/bin/env bash
# Link the runtime-neutral Heartbeat skill into every agent runtime's skill
# directory, and verify the Hermes skill copy. Idempotent.
#   install_runtime_links.sh          create or repair links
#   install_runtime_links.sh --check  verify only (non-zero exit on drift)
set -euo pipefail

BASE="${HEARTBEAT_HOME:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"
SKILL_SRC="$BASE/integrations/skills/heartbeat"
CHECK=0
[ "${1:-}" = "--check" ] && CHECK=1

# runtime label | skills directory | link name | commands that show it is installed
TARGETS=(
  "Claude Code|$HOME/.claude/skills|heartbeat|claude"
  "Codex CLI|$HOME/.codex/skills|heartbeat|codex"
  "Antigravity + Gemini CLI|$HOME/.agents/skills|heartbeat|agy antigravity gemini"
)

status=0
[ -f "$SKILL_SRC/SKILL.md" ] || { printf 'FAIL: missing %s/SKILL.md\n' "$SKILL_SRC" >&2; exit 1; }

for entry in "${TARGETS[@]}"; do
  IFS='|' read -r label dir name cmds <<<"$entry"
  link="$dir/$name"
  if [ -L "$link" ] && [ "$(readlink -f "$link")" = "$(readlink -f "$SKILL_SRC")" ]; then
    printf 'OK:   %-26s %s\n' "$label" "$link"
    continue
  fi
  # A newly installed agent may have no skills folder yet: make it, only for an
  # installed agent. If that fails, the missing-folder handling below applies.
  if [ "$CHECK" = "0" ] && [ ! -d "$dir" ]; then
    for cmd in $cmds; do
      if command -v "$cmd" >/dev/null 2>&1; then
        mkdir -p "$dir" 2>/dev/null || true
        break
      fi
    done
  fi
  if [ ! -d "$dir" ]; then
    printf 'SKIP: %-26s %s does not exist (runtime not installed?)\n' "$label" "$dir"
    continue
  fi
  if [ "$CHECK" = "1" ]; then
    printf 'DRIFT: %-25s %s is not a link to %s\n' "$label" "$link" "$SKILL_SRC"
    status=1
    continue
  fi
  if [ -e "$link" ] && [ ! -L "$link" ]; then
    printf 'FAIL: %-26s %s exists and is not a symlink; move it aside first\n' "$label" "$link" >&2
    status=1
    continue
  fi
  ln -sfn "$SKILL_SRC" "$link"
  printf 'LINK: %-26s %s -> %s\n' "$label" "$link" "$SKILL_SRC"
done

# Retired skill name from the 2026-10-28 Antigravity pass; two Heartbeat skills
# would compete for the same trigger.
if [ -e "$HOME/.agents/skills/heartbeat-os" ]; then
  printf 'DRIFT: legacy %s still present (superseded by heartbeat)\n' "$HOME/.agents/skills/heartbeat-os"
  status=1
fi

# Hermes keeps its own adapter skill; verify the installed copy matches.
if [ ! -d "$HOME/.hermes" ]; then
  printf 'SKIP: %-26s %s\n' "Hermes" "not installed"
elif "$BASE/integrations/hermes/install_heartbeat_skill.sh" --check >/dev/null 2>&1; then
  printf 'OK:   %-26s %s\n' "Hermes" "$HOME/.hermes/skills/workflow/heartbeat"
else
  printf 'DRIFT: %-25s run integrations/hermes/install_heartbeat_skill.sh\n' "Hermes"
  status=1
fi

# The opsec publish/push gate is installed the same way; same parity contract.
if [ ! -d "$HOME/.hermes" ]; then
  printf 'SKIP: %-26s %s\n' "Hermes opsec" "not installed"
elif "$BASE/integrations/hermes/install_opsec_skill.sh" --check >/dev/null 2>&1; then
  printf 'OK:   %-26s %s\n' "Hermes opsec" "$HOME/.hermes/skills/security/opsec"
else
  printf 'DRIFT: %-25s run integrations/hermes/install_opsec_skill.sh\n' "Hermes opsec"
  status=1
fi

exit "$status"

#!/usr/bin/env bash
set -euo pipefail

REPO_URL="https://github.com/VoltAgent/awesome-codex-subagents.git"
LOCAL_DIR="$HOME/.codex/agents"
WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/heartbeat-agent-upstream-check.XXXXXX")"
REPO_DIR="$WORK_DIR/awesome-codex-subagents"

git clone --depth 1 "$REPO_URL" "$REPO_DIR" >/dev/null

upstream_list="$WORK_DIR/upstream.txt"
local_list="$WORK_DIR/local.txt"
changed_list="$WORK_DIR/changed.txt"

find "$REPO_DIR/categories" -type f -name '*.toml' | sed 's|.*/||' | sort > "$upstream_list"
find "$LOCAL_DIR" -maxdepth 1 -type f -name '*.toml' | sed 's|.*/||' | sort > "$local_list"

: > "$changed_list"
while IFS= read -r name; do
  upstream_file="$(find "$REPO_DIR/categories" -type f -name "$name" -print -quit)"
  local_file="$LOCAL_DIR/$name"
  if [ -n "$upstream_file" ] && [ -f "$local_file" ] && ! cmp -s "$local_file" "$upstream_file"; then
    printf '%s\n' "$name" >> "$changed_list"
  fi
done < "$local_list"

commit_hash="$(git -C "$REPO_DIR" log -1 --format='%H')"
commit_date="$(git -C "$REPO_DIR" log -1 --format='%ci')"
commit_subject="$(git -C "$REPO_DIR" log -1 --format='%s')"
upstream_count="$(wc -l < "$upstream_list" | tr -d ' ')"
local_count="$(wc -l < "$local_list" | tr -d ' ')"
missing_count="$(comm -13 "$local_list" "$upstream_list" | wc -l | tr -d ' ')"
local_only_count="$(comm -23 "$local_list" "$upstream_list" | wc -l | tr -d ' ')"
changed_count="$(wc -l < "$changed_list" | tr -d ' ')"

printf 'Agent upstream check\n'
printf '====================\n\n'
printf 'source: %s\n' "$REPO_URL"
printf 'commit: %s\n' "$commit_hash"
printf 'commit_date: %s\n' "$commit_date"
printf 'commit_subject: %s\n\n' "$commit_subject"

printf 'upstream_count: %s\n' "$upstream_count"
printf 'local_count: %s\n' "$local_count"
printf 'missing_upstream_files: %s\n' "$missing_count"
printf 'local_only_files: %s\n' "$local_only_count"
printf 'changed_overlapping_files: %s\n\n' "$changed_count"

printf 'model_defaults:\n'
grep -R '^model = ' -h "$LOCAL_DIR"/*.toml | sort | uniq -c | sed 's/^/  /'

if [ "$missing_count" -gt 0 ]; then
  printf '\nmissing files:\n'
  comm -13 "$local_list" "$upstream_list" | sed 's/^/  /'
fi

if [ "$local_only_count" -gt 0 ]; then
  printf '\nlocal-only files:\n'
  comm -23 "$local_list" "$upstream_list" | sed 's/^/  /'
fi

if [ "$changed_count" -gt 0 ]; then
  printf '\nchanged overlapping files:\n'
  sed 's/^/  /' "$changed_list"
fi

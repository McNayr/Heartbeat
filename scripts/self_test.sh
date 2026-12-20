#!/usr/bin/env bash
# Heartbeat self-test. Data-driven: expectations come from the registry and the
# disk at run time, so the test does not need editing when docs move.
# Exit 0 = pass (warnings allowed), 1 = at least one failure.
set -uo pipefail

# sha256sum on Linux, shasum on macOS
sha256_of() { if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1"; else shasum -a 256 "$1"; fi | awk '{print $1}'; }

BASE="${HEARTBEAT_HOME:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"
ROOT_DOC_BUDGET=35          # tracked root *.md files (excl. SESSION_USAGE_STATUS.md)
STALE_DAYS=120              # warn when a canonical doc's "Last updated" is older
FAIL=0
WARN=0

pass() { printf 'PASS: %s\n' "$1"; }
fail() { printf 'FAIL: %s\n' "$1"; FAIL=1; }
warn() { printf 'WARN: %s\n' "$1"; WARN=$((WARN + 1)); }
section() { printf '\n== %s ==\n' "$1"; }

cd "$BASE" || { echo "FAIL: cannot cd to $BASE"; exit 1; }

section "Canonical files"
# Names read by external tools (skills, cron prompts) or by the
# startup ladder. Renaming any of these requires updating those consumers.
CANONICAL=(
  README.md AGENTS.md CLAUDE.md GEMINI.md START_HERE.md RUNTIMES.md
  PROJECTS.md MISSION_BOARD.md CURRENT_STATE.md CHRONOLOGY.md IMPROVEMENTS.md
  SESSION_STARTUP.md PREFLIGHT.md MID_SESSION_CHECK.md SESSION_SHUTDOWN.md
  WORKFLOW_RULES.md ACTIVE_CONTEXT_POLICY.md TOKEN_EFFICIENCY.md USAGE_AND_LIMITS.md
  AUTONOMY.md AGENT_STRATEGY.md TEAM_EXECUTION_CONTRACT.md AGENT_MAINTENANCE.md
  AGENT_CATALOG_INDEX.md KNOWLEDGE_SYSTEM.md SESSION_LEARNINGS.md PATTERN_LIBRARY.md
  RECURRING_PROBLEMS.md PROJECT_LIFECYCLE.md SELF_TEST.md HEARTBEAT_EVAL_PACK.md
  MONTHLY_OS_REVIEW.md logs/EVAL_RESULTS.md logs/OS_REVIEW_LOG.md
  bin/heartbeat.sh integrations/skills/heartbeat/SKILL.md
  integrations/hermes/skills/heartbeat/SKILL.md integrations/hermes/install_heartbeat_skill.sh
  templates/PROJECT_BRIEF_TEMPLATE.md
)
missing=0
for f in "${CANONICAL[@]}"; do [ -e "$f" ] || { fail "missing canonical file: $f"; missing=1; }; done
[ "$missing" = 0 ] && pass "all ${#CANONICAL[@]} canonical files present"

section "Size budgets"
root_count="$(git ls-files -- '*.md' 2>/dev/null | grep -vc '/' || true)"
[ "$root_count" -le "$ROOT_DOC_BUDGET" ] \
  && pass "root doc count $root_count <= budget $ROOT_DOC_BUDGET" \
  || fail "root doc count $root_count exceeds budget $ROOT_DOC_BUDGET (edit an existing doc instead of adding one)"
check_size() { # file max_bytes reason
  local sz; sz="$(wc -c <"$1")"
  [ "$sz" -le "$2" ] && pass "$1 is ${sz}B (<= $2B)" || fail "$1 is ${sz}B (> $2B): $3"
}
check_size AGENTS.md 6000 "auto-loaded every turn by Codex/Antigravity"
check_size GEMINI.md 1000 "Antigravity loads it alongside AGENTS.md"
check_size CLAUDE.md 2000 "auto-loaded by Claude Code"
check_size integrations/skills/heartbeat/SKILL.md 8000 "loaded on every Heartbeat trigger in 4 runtimes"
check_size integrations/hermes/skills/heartbeat/SKILL.md 16000 "loaded on every Hermes Heartbeat startup; move detail to references/"

section "Runtime entry files"
grep -q 'START_HERE.md' AGENTS.md && pass "AGENTS.md points to START_HERE.md" || fail "AGENTS.md does not point to START_HERE.md"
head -1 CLAUDE.md | grep -qx '@AGENTS.md' && pass "CLAUDE.md imports AGENTS.md" || fail "CLAUDE.md must start with @AGENTS.md"
grep -q 'AGENTS.md' GEMINI.md && pass "GEMINI.md points to AGENTS.md" || fail "GEMINI.md does not point to AGENTS.md"

section "Registry consistency"
BRIEFS=()
while IFS= read -r b; do BRIEFS+=("$b"); done < <(find projects -maxdepth 1 -name '*.md' ! -name '_*' | sed 's|.*/||' | sort)
for b in ${BRIEFS[@]+"${BRIEFS[@]}"}; do
  grep -q "projects/$b" PROJECTS.md || fail "PROJECTS.md does not register projects/$b"
  grep -q "projects/$b" MISSION_BOARD.md || fail "MISSION_BOARD.md has no entry for projects/$b"
  grep -qE '^## (Current State|Current Summary|Current Situation)' "projects/$b" || warn "projects/$b has no Current State heading"
done
pass "checked ${#BRIEFS[@]} briefs against PROJECTS.md and MISSION_BOARD.md"
while read -r rel; do
  [ -f "$rel" ] || fail "PROJECTS.md links missing brief: $rel"
done < <(grep -Eo '\./projects/[A-Za-z0-9._-]+\.md' PROJECTS.md | sed 's|^\./||' | sort -u)

section "Project handoff packs"
has_any() { local d="$1"; shift; for p in "$@"; do [ -f "$d/$p" ] && return 0; done; return 1; }
while IFS= read -r home; do
  [ -n "$home" ] || continue
  if [ ! -d "$home" ]; then fail "registered project home missing: $home"; continue; fi
  has_any "$home" README.md || fail "README.md missing: $home"
  has_any "$home" CURRENT_STATE.md docs/CURRENT_STATE.md RESUME.md docs/RESUME.md || fail "CURRENT_STATE.md missing: $home"
  has_any "$home" SESSION_SAVE.md RESUME.md docs/SESSION_SAVE.md docs/RESUME.md || fail "SESSION_SAVE.md/RESUME.md missing: $home"
  has_any "$home" TODO.md docs/TODO.md todo/TODO.md || fail "TODO.md missing: $home"
  has_any "$home" CHRONOLOGY.md docs/CHRONOLOGY.md chronology/CHRONOLOGY.md || fail "CHRONOLOGY.md missing: $home"
done < <(sed -n 's/^- Home: `\([^`]*\)`/\1/p' PROJECTS.md)
pass "handoff pack check complete for registered homes"

section "Links, stale references, hard-coded counts, freshness"
py_out="$(python3 - "$BASE" "$STALE_DAYS" <<'PY'
import re, sys, datetime
from pathlib import Path

base = Path(sys.argv[1]); stale_days = int(sys.argv[2])
fails, warns = [], []

def docs():
    for p in sorted(base.glob("*.md")):
        if p.name != "SESSION_USAGE_STATUS.md":
            yield p
    for d in ("projects", "templates", "integrations/skills", "integrations/hermes"):
        for p in sorted((base / d).rglob("*.md")):
            if "references" not in p.parts:      # Hermes skill refs are dated session logs
                yield p

# 1. every local markdown link resolves
link_re = re.compile(r'\[[^\]]*\]\(([^)\s]+)\)')
code_re = re.compile(r'```.*?```', re.S)
checked = 0
for doc in docs():
    text = code_re.sub("", doc.read_text(encoding="utf-8", errors="replace"))
    for raw in link_re.findall(text):
        target = raw.split("#", 1)[0].replace("%20", " ")
        if not target or re.match(r'^[a-zA-Z][a-zA-Z0-9+.-]*:', target):
            continue
        resolved = Path(target) if target.startswith("/") else (doc.parent / target)
        checked += 1
        if not resolved.exists():
            fails.append(f"broken link {doc.relative_to(base)} -> {raw}")
print(f"PASS: resolved {checked} local links" if not any(f.startswith("broken") for f in fails) else "", end="")

# 2. no references to retired docs outside history
retired = """AGENT_DECISION_TREE AGENT_ESCALATION_MATRIX AGENT_TOP_10 AGENT_QUICK_REFERENCE
AGENT_TEAM_PLAYBOOKS AGENT_PROMPT_CONTRACTS AGENT_SESSION_ROUTER AGENT_OPERATIONS
REVIEW_TRIGGER_CHECKLIST AGENT_COMPATIBILITY AGENT_UPSTREAM_STATUS CUSTOM_AGENT_RUNTIME_TEST
USAGE_BUDGET_STRATEGY USAGE_THRESHOLD_SYSTEM RATE_LIMIT_PLAYBOOK SESSION_CHECKPOINTS
DRIFT_DETECTION_SYSTEM AUTONOMY_LEVELS AUTONOMY_REGISTER LEVEL_UP_SYSTEM KNOWLEDGE_MEMORY_MODEL
KNOWLEDGE_CAPTURE_CHECKLIST PROBLEM_MEMORY_SYSTEM FEEDBACK_LOOP IDENTITY_CHANGE_WARNING
BROWSING_POLICY TERMINAL_OPERATIONS FOUNDATIONS NEW_PROJECT_WORKFLOW EXTRACTION_WORKFLOW
DOCUMENTATION_WORKFLOW CLEAN_RESUME_TEST ANTIGRAVITY_INTEGRATION DOC_CLASSIFICATION
HEARTBEAT_EVAL_RESULTS RECURRING_OPERATIONS_CATALOG HERMES_PROVIDER_STRATEGY
HERMES_TEAM_ARCHITECTURE HERMES_ROLLOUT_PLAN HERMES_AGENT_LINKING HERMES_FALLBACK_OPERATIONS
HERMES_AGENT_PORTABILITY HERMES_AGENT_CATALOG_ASSESSMENT PROJECT_INDEX""".split()
retired_re = re.compile(r'\b(' + "|".join(retired) + r')\.md\b')
history = {"CHRONOLOGY.md", "SESSION_LEARNINGS.md"}
targets = [p for p in docs() if p.name not in history]
targets += sorted((base / "scripts").glob("*")) + sorted((base / "bin").glob("*"))
for p in targets:
    if p.is_dir() or p.name == "self_test.sh":
        continue
    for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        m = retired_re.search(line)
        if m:
            fails.append(f"reference to retired {m.group(0)} in {p.relative_to(base)}:{i}")

# 3. no hard-coded project counts (they drift; link to PROJECTS.md instead)
count_re = re.compile(r'`?\b\d+\b`?\s+(?:active|registered)\s+(?:project|brief)', re.I)
for p in docs():
    if p.name in history:
        continue
    for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if count_re.search(line):
            fails.append(f"hard-coded project count in {p.relative_to(base)}:{i}: {line.strip()[:80]}")

# 4. freshness of canonical root docs
today = datetime.date.today()
for p in sorted(base.glob("*.md")):
    m = re.search(r'Last (?:updated|reviewed): `?(\d{4}-\d{2}-\d{2})', p.read_text(encoding="utf-8", errors="replace"))
    if m:
        age = (today - datetime.date.fromisoformat(m.group(1))).days
        if age > stale_days:
            warns.append(f"{p.name} last updated {age} days ago")

print()
for f in fails: print("FAIL:", f)
for w in warns: print("WARN:", w)
if not [f for f in fails if not f.startswith("broken")]:
    print("PASS: no retired-doc references or hard-coded project counts")
sys.exit(1 if fails else 0)
PY
)"
rc=$?
printf '%s\n' "$py_out" | sed '/^$/d'
[ "$rc" != 0 ] && FAIL=1
WARN=$((WARN + $(printf '%s\n' "$py_out" | grep -c '^WARN:' || true)))

section "Scripts"
syntax_ok=1
for s in bin/*.sh scripts/*.sh integrations/hermes/*.sh; do
  bash -n "$s" 2>/dev/null || { fail "bash syntax error: $s"; syntax_ok=0; }
done
python3 -m py_compile scripts/hermes_agent_catalog_index.py 2>/dev/null || { fail "python syntax error: scripts/hermes_agent_catalog_index.py"; syntax_ok=0; }
[ "$syntax_ok" = 1 ] && pass "all scripts parse"
launcher="$(bin/heartbeat.sh 2>&1)" && pass "bin/heartbeat.sh runs" || fail "bin/heartbeat.sh failed"
for b in ${BRIEFS[@]+"${BRIEFS[@]}"}; do
  printf '%s\n' "$launcher" | grep -Fq "projects/$b" || fail "launcher does not list projects/$b"
done
scripts/heartbeat-home.sh >/dev/null 2>&1 && pass "scripts/heartbeat-home.sh (compat) runs" || fail "scripts/heartbeat-home.sh failed"

section "Runtime detection"
clean_env=(env -u HERMES_SESSION_ID -u HERMES_INTERACTIVE -u HERMES_TUI_DIR -u ANTIGRAVITY_CLI
  -u ANTIGRAVITY_AGENT -u AGY_SESSION_ID -u CLAUDECODE -u CLAUDE_CODE_ENTRYPOINT -u GEMINI_CLI -u HEARTBEAT_RUNTIME)
expect_runtime() { # label expected-label-text command...
  local label="$1" want="$2" out; shift 2
  # Capture first: under pipefail, `cmd | grep -q` fails (SIGPIPE, 141) when cmd
  # writes after the match, which happened under load on 2026-11-09.
  out=$("$@" 2>/dev/null)
  if grep -q "Runtime: $want" <<<"$out"; then pass "detects $label"; else fail "does not detect $label"; fi
}
for r in claude:Claude codex:Codex antigravity:Google gemini:Gemini hermes:Hermes generic:generic; do
  expect_runtime "HEARTBEAT_RUNTIME=${r%%:*}" "${r#*:}" env HEARTBEAT_RUNTIME="${r%%:*}" scripts/heartbeat_runtime.sh
done
expect_runtime "CLAUDECODE=1 env" "Claude Code" "${clean_env[@]}" CLAUDECODE=1 scripts/heartbeat_runtime.sh
expect_runtime "agy process ancestry" "Google Antigravity" "${clean_env[@]}" HEARTBEAT_TEST_ANCESTRY="100 1 agy $HOME/.local/bin/agy" scripts/heartbeat_runtime.sh
expect_runtime "codex process ancestry" "Codex CLI" "${clean_env[@]}" HEARTBEAT_TEST_ANCESTRY="100 1 codex $HOME/.local/bin/codex" scripts/heartbeat_runtime.sh

section "Runtime skill links"
if scripts/install_runtime_links.sh --check >/dev/null 2>&1; then
  pass "universal skill linked into Claude Code, Codex, Antigravity/Gemini; Hermes skill in sync"
else
  fail "runtime links drifted: run scripts/install_runtime_links.sh (details: --check)"
fi

section "Side effects"
usage="$BASE/SESSION_USAGE_STATUS.md"
before="$( [ -f "$usage" ] && sha256_of "$usage" )"
tmp_usage="$(mktemp)"
HEARTBEAT_USAGE_STATUS_FILE="$tmp_usage" scripts/session_usage_init.sh >/dev/null 2>&1 && [ -s "$tmp_usage" ] \
  && pass "session_usage_init.sh honors HEARTBEAT_USAGE_STATUS_FILE" \
  || fail "session_usage_init.sh isolated-file mode failed"
rm -f "$tmp_usage"
if [ "${HEARTBEAT_IN_PREFLIGHT:-0}" != "1" ]; then
  scripts/preflight.sh --check-only >/dev/null 2>&1 && pass "preflight.sh --check-only runs" || fail "preflight.sh --check-only failed"
fi
after="$( [ -f "$usage" ] && sha256_of "$usage" )"
[ "$before" = "$after" ] && pass "SESSION_USAGE_STATUS.md untouched by self-test" || fail "self-test mutated SESSION_USAGE_STATUS.md"

printf '\n'
if [ "$FAIL" -ne 0 ]; then
  printf 'Heartbeat self-test: FAILED (%s warning(s))\n' "$WARN"
  exit 1
fi
printf 'Heartbeat self-test: PASSED (%s warning(s))\n' "$WARN"

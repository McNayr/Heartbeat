#!/usr/bin/env bash
# selftest.sh — proves scripts/opsec-scan.sh still catches what it must and
# stays quiet on what it must ignore.  Builds throwaway git repos under
# $TMPDIR (the Hermes scratch dir — never /tmp) using FAKE identifiers only,
# scans them with a temporary identifiers file, and removes everything on exit.
# It never reads ~/.hermes/opsec/identifiers.txt and never touches a real repo.
#
#   bash scripts/selftest.sh            # exit 0 = PASS, 1 = FAIL
#
# Cases:
#   planted      fake home path, hostname, e-mail and Matrix ID in a tracked
#                file; commit, commit message and annotated tag carry a fake
#                NON-noreply identity  -> exit 1, pii>0, sysid>0, private>0,
#                head>0, <meta-author>/<meta-message>/<meta-tag> flagged,
#                raw e-mail masked in the output.
#   sanitized    the same repo after a sanitize-in-place commit -> HEAD clean
#                (head=0) but history>0 and exit 1  (why history rewrites exist).
#   clean        placeholders only (example.com, /home/<user>, <matrix-id>,
#                secret-token fixture), GitHub noreply identity -> exit 0, total=0.
#   tree         --tree mode on a plain directory (no git): planted -> exit 1,
#                clean -> exit 0.
#   usage        no args / non-repo path -> exit 2.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCAN="$HERE/opsec-scan.sh"
SCRATCH="${TMPDIR:-$HOME/.hermes/cache/scratch}"
mkdir -p "$SCRATCH"
WORK="$(mktemp -d "$SCRATCH/opsec-selftest.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

FAIL=0
pass() { printf 'PASS: %s\n' "$1"; }
fail() { printf 'FAIL: %s\n' "$1"; FAIL=1; }
field() { # <scan-output> <field>  -> numeric value from the SUMMARY line
  printf '%s\n' "$1" | sed -n 's/^OPSEC-SCAN SUMMARY .* '"$2"'=\([0-9][0-9]*\).*$/\1/p' | tail -1
}
expect_num() { # <label> <value> <op> <bound>
  if [[ -n "$2" ]] && [ "$2" "$3" "$4" ]; then pass "$1 ($2 $3 $4)"; else fail "$1 (got '${2:-<none>}', want $3 $4)"; fi
}
expect_line() { # <label> <output> <fixed-string> (must appear)
  if printf '%s\n' "$2" | grep -Fq -- "$3"; then pass "$1"; else fail "$1 — '$3' not in output"; fi
}
reject_line() { # <label> <output> <fixed-string> (must NOT appear)
  if printf '%s\n' "$2" | grep -Fq -- "$3"; then fail "$1 — '$3' leaked into output"; else pass "$1"; fi
}

[[ -r "$SCAN" ]] || { echo "FAIL: scanner not found: $SCAN"; exit 1; }
command -v rg >/dev/null 2>&1 || { echo "FAIL: ripgrep (rg) required"; exit 1; }

# Isolate from the operator's git config (identity, hooks path, signing).
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export OPSEC_IDENTIFIERS_FILE="$WORK/identifiers.txt"
unset OPSEC_ALLOWLIST_FILE OPSEC_MASK OPSEC_HISTORY

# Temporary identifiers file — every pattern below is invented for this test.
cat >"$OPSEC_IDENTIFIERS_FILE" <<'EOF'
# selftest identifiers (fake)
fakeuser
planted-host-01
planted-domain\.test
Planted Person
EOF

PLANTED_ID=(-c user.name="Planted Person" -c user.email="planted.person@planted-domain.test")
CLEAN_ID=(-c user.name="fakelogin" -c user.email="12345678+fakelogin@users.noreply.github.com")

PLANTED_NOTE='# planted fixture (all fake)
Operator home: /home/fakeuser/Projects/planted-project
Host: planted-host-01.planted-domain.test
Contact: planted.person@planted-domain.test
Matrix: @planted:chat.planted-domain.test'

CLEAN_NOTE='# clean fixture
Paths are written as /home/<user>/Projects/<project>; hosts by role (vps, laptop);
contact: operator@example.com; chat: <matrix-id> or @operator:example.test.
Config: MATRIX_ACCESS_TOKEN=secret-token (fixture placeholder).'

# ---------------------------------------------------------------- planted
P="$WORK/planted"
mkdir -p "$P" && git -C "$P" init -q --initial-branch=main
printf '%s\n' "$PLANTED_NOTE" >"$P/notes.md"
git -C "$P" add notes.md
git -C "$P" "${PLANTED_ID[@]}" commit -q -m "planted commit mentioning /home/fakeuser/Projects/planted-project"
git -C "$P" "${PLANTED_ID[@]}" tag -a v0.0.1 -m "planted tag"

out="$(bash "$SCAN" "$P" 2>&1)"; rc=$?
expect_num  "planted: exit status is 1"            "$rc" -eq 1
expect_num  "planted: pii > 0"                     "$(field "$out" pii)" -gt 0
expect_num  "planted: sysid > 0"                   "$(field "$out" sysid)" -gt 0
expect_num  "planted: private > 0"                 "$(field "$out" private)" -gt 0
expect_num  "planted: head > 0"                    "$(field "$out" head)" -gt 0
expect_line "planted: commit author flagged"       "$out" "<meta-author>"
expect_line "planted: commit message flagged"      "$out" "<meta-message>"
expect_line "planted: annotated tag flagged"       "$out" "<meta-tag>"
reject_line "planted: raw e-mail masked by default" "$out" "planted.person@planted-domain.test"

# ------------------------------------------------------------- sanitized
printf '%s\n' "$CLEAN_NOTE" >"$P/notes.md"
git -C "$P" add notes.md
git -C "$P" "${CLEAN_ID[@]}" commit -q -m "sanitize in place"
out="$(bash "$SCAN" "$P" 2>&1)"; rc=$?
expect_num  "sanitized: exit status still 1"       "$rc" -eq 1
expect_num  "sanitized: head = 0 (content clean)"  "$(field "$out" head)" -eq 0
expect_num  "sanitized: history > 0 (leak remains)" "$(field "$out" history)" -gt 0
expect_line "sanitized: old author still flagged"  "$out" "<meta-author>"

# ------------------------------------------------------------------ bare
# A --mirror clone (what the remediation playbook rewrites) has no work tree;
# the scan must still cover its history + metadata instead of crashing.
B="$WORK/planted-mirror.git"
git clone -q --mirror "$P" "$B"
out="$(bash "$SCAN" "$B" 2>&1)"; rc=$?
expect_num  "bare mirror: exit status is 1"        "$rc" -eq 1
expect_num  "bare mirror: history > 0"             "$(field "$out" history)" -gt 0
expect_line "bare mirror: old author flagged"      "$out" "<meta-author>"

# ----------------------------------------------------------------- clean
C="$WORK/clean"
mkdir -p "$C" && git -C "$C" init -q --initial-branch=main
printf '%s\n' "$CLEAN_NOTE" >"$C/README.md"
git -C "$C" add README.md
git -C "$C" "${CLEAN_ID[@]}" commit -q -m "clean commit"
git -C "$C" "${CLEAN_ID[@]}" tag -a v0.0.1 -m "clean tag"
out="$(bash "$SCAN" "$C" 2>&1)"; rc=$?
expect_num  "clean: exit status is 0"              "$rc" -eq 0
expect_num  "clean: total = 0"                     "$(field "$out" total)" -eq 0
[[ $rc -ne 0 ]] && printf '%s\n' "$out" | sed 's/^/  | /'

# ------------------------------------------------------------------ tree
T="$WORK/tree-planted"; mkdir -p "$T"; printf '%s\n' "$PLANTED_NOTE" >"$T/notes.md"
out="$(bash "$SCAN" --tree "$T" 2>&1)"; rc=$?
expect_num  "tree planted: exit status is 1"       "$rc" -eq 1
expect_num  "tree planted: sysid > 0"              "$(field "$out" sysid)" -gt 0
expect_num  "tree planted: private > 0"            "$(field "$out" private)" -gt 0
expect_line "tree planted: file labelled TREE"     "$out" ":TREE:"

U="$WORK/tree-clean"; mkdir -p "$U"; printf '%s\n' "$CLEAN_NOTE" >"$U/README.md"
out="$(bash "$SCAN" --tree "$U" 2>&1)"; rc=$?
expect_num  "tree clean: exit status is 0"         "$rc" -eq 0
expect_num  "tree clean: total = 0"                "$(field "$out" total)" -eq 0

# ------------------------------------------------------- hostname heuristics
# Config-style hostname lines are sysid; English prose with the word "host" is not.
V="$WORK/tree-hosts"; mkdir -p "$V"
printf '%s\n' 'HOSTNAME=planted-box' 'HostName planted-box.lan' 'Host planted-alias' 'Host: planted-box' >"$V/config.txt"
printf '%s\n' 'the host fields are empty' 'that host retired last year' 'hostname of the vps' >"$V/prose.md"
out="$(bash "$SCAN" --tree "$V" 2>&1)"
expect_num  "hostnames: 4 config-style lines flagged" "$(printf '%s\n' "$out" | grep -c '^config.txt:TREE:sysid:')" -ge 4
expect_num  "hostnames: prose not flagged"            "$(printf '%s\n' "$out" | grep -c '^prose.md:')" -eq 0

# RFC 5737/3849 documentation addresses and the audit's dict-key idiom are allowlisted.
W="$WORK/tree-allow"; mkdir -p "$W"
printf '%s\n' 'router 192.0.2.1 net 203.0.113.0/24 v6 2001:db8::1' 'payload = {"access_token": access_token}' >"$W/doc.md"
out="$(bash "$SCAN" --tree "$W" 2>&1)"; rc=$?
expect_num  "allowlist: doc IPs + dict idiom -> exit 0" "$rc" -eq 0

# ----------------------------------------------------------------- usage
bash "$SCAN" >/dev/null 2>&1; rc=$?
expect_num  "usage: no arguments -> 2"             "$rc" -eq 2
bash "$SCAN" "$U" >/dev/null 2>&1; rc=$?
expect_num  "usage: non-repo path -> 2"            "$rc" -eq 2

printf '\n'
if [[ "$FAIL" -ne 0 ]]; then printf 'opsec selftest: FAILED\n'; exit 1; fi
printf 'opsec selftest: PASSED (scratch dir removed)\n'

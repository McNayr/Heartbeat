#!/usr/bin/env bash
# opsec-scan.sh — READ-ONLY secret / PII / system-identifier scan of a git repo.
#
# Scans: working tree (tracked + untracked), full history (all refs, reflog,
# stash; added AND removed diff lines), commit metadata (author/committer,
# subject, body), annotated tag objects and unreachable blobs. Never writes to
# the repo, never touches the network. Only temp files under $TMPDIR are
# created and removed.
#
# Usage:
#   opsec-scan.sh <repo-path> [identifiers-file]      # full repo scan
#   opsec-scan.sh --tree <path> [<path>...]           # plain files/dirs, no git
#                                                     # (a promotion slice, a skill
#                                                     # dir, an export) — identifiers
#                                                     # file via the env var only
#
# Environment:
#   OPSEC_IDENTIFIERS_FILE  private identifier patterns, one ERE per line
#                           ('#' comments, blank lines ignored); same as arg 2.
#                           Keep this file OUTSIDE any repo (chmod 600).
#   OPSEC_ALLOWLIST_FILE    extra benign substrings, one per line (case-insensitive).
#   OPSEC_MASK=0            print matches unmasked (default: masked after 3 chars).
#   OPSEC_HISTORY=0         skip history scan (working tree + metadata only).
#
# Output lines:  <file>:<commit>:<category>:<masked-match>
#   <commit> is HEAD (tracked working tree incl. index), UNTRACKED, TREE
#            (--tree mode), DANGLING, tag=<name> (annotated tag object) or a
#            short sha.
#   <file>   is the path, or "<meta-author>" / "<meta-message>" / "<meta-tag>"
#            for commit/tag metadata, "<blob-sha>" for unreachable blobs.
# Categories: secret > pii > sysid > private > url (url is informational).
# Last line:    OPSEC-SCAN SUMMARY repo=... total=N secret=N pii=N sysid=N private=N url=N head=N history=N untracked=N
#               (repo= shows $HOME as ~ so the line can be pasted into reports;
#                head= counts HEAD and TREE lines, history= everything else)
# Exit status:  1 if any secret/pii/sysid/private finding, else 0 (2 on usage error).
#
# The generic patterns below are REDACTED-SAFE: no real hostnames, users,
# domains or customers. Private identifiers come only from the identifiers file.
set -euo pipefail

usage() {
  echo "usage: $0 <repo-path> [identifiers-file]" >&2
  echo "       $0 --tree <path> [<path>...]" >&2
  exit 2
}

MODE=repo
if [[ "${1:-}" == "--tree" ]]; then MODE=tree; shift; fi
[[ $# -ge 1 ]] || usage
REPO="$1"
MASK="${OPSEC_MASK:-1}"
DO_HISTORY="${OPSEC_HISTORY:-1}"

if [[ "$MODE" == "tree" ]]; then
  TREE_PATHS=("$@")
  IDENT_FILE="${OPSEC_IDENTIFIERS_FILE:-}"
  for p in "${TREE_PATHS[@]}"; do
    [[ -e "$p" ]] || { echo "error: no such path: $p" >&2; exit 2; }
  done
else
  IDENT_FILE="${2:-${OPSEC_IDENTIFIERS_FILE:-}}"
  [[ -d "$REPO" ]] || { echo "error: not a directory: $REPO" >&2; exit 2; }
  git -C "$REPO" rev-parse --git-dir >/dev/null 2>&1 || { echo "error: not a git repo: $REPO" >&2; exit 2; }
fi
command -v rg >/dev/null 2>&1 || { echo "error: ripgrep (rg) is required" >&2; exit 2; }
if [[ -n "$IDENT_FILE" && ! -r "$IDENT_FILE" ]]; then
  echo "error: identifiers file not readable: $IDENT_FILE" >&2; exit 2
fi

WORK="$(mktemp -d "${TMPDIR:-/tmp}/opsec-scan.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

# ---------------------------------------------------------------------------
# Generic, redacted-safe patterns.  Format: <category> <ERE>   (first space splits)
# ---------------------------------------------------------------------------
cat >"$WORK/patterns.txt" <<'EOF'
secret \bsk-(ant-|proj-|or-v1-)?[A-Za-z0-9_-]{16,}
secret \bgh[pousr]_[A-Za-z0-9]{20,}
secret \bgithub_pat_[A-Za-z0-9_]{20,}
secret \bxox[baprs]-[A-Za-z0-9-]{10,}
secret \bsyt_[A-Za-z0-9_]{10,}
secret \bAKIA[0-9A-Z]{16}\b
secret \bAIza[0-9A-Za-z_-]{30,}
secret \bhf_[A-Za-z0-9]{24,}
secret \bnpm_[A-Za-z0-9]{24,}
secret \bglpat-[A-Za-z0-9_-]{20,}
secret \beyJ[A-Za-z0-9_-]{20,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}
secret -----BEGIN [A-Z ]*(PRIVATE KEY|CERTIFICATE)-----
secret \bssh-(rsa|ed25519|dss) AAAA[0-9A-Za-z+/]{20,}
secret (password|passwd|pwd|secret|api[_-]?key|access[_-]?key|auth[_-]?token|access[_-]?token|bearer|client[_-]?secret|private[_-]?key|session[_-]?token|cookie)["']?\s*[:=]\s*["']?[A-Za-z0-9_\-/+.=]{8,}
secret \bBearer [A-Za-z0-9_\-.=+/]{16,}
secret https?://[^/\s:@]+:[^/\s:@]+@[A-Za-z0-9.-]+
pii [A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}
pii @[A-Za-z0-9._=/-]+:[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}
pii ![A-Za-z0-9]{8,}:[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}
pii (\+1[ .-]?)?\(?[2-9][0-9]{2}\)?[ .-][0-9]{3}[ .-][0-9]{4}\b
sysid /home/[A-Za-z0-9._-]+
sysid (?-i)/Users/[A-Za-z0-9._-]+
sysid (?-i)[A-Za-z]:\\+Users\\+[A-Za-z0-9._-]+
sysid \b([0-9]{1,3}\.){3}[0-9]{1,3}(/[0-9]{1,2})?\b
sysid \b[0-9a-fA-F]{1,4}(:[0-9a-fA-F]{1,4}){7}\b
sysid \b([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b
sysid \b[a-z0-9-]+\.(local|lan|home|internal|intranet)\b
sysid \bssh +(-[A-Za-z]+ +\S+ +)*[A-Za-z0-9._-]+@[A-Za-z0-9.-]+
sysid \bhostname\s*[=:]\s*[A-Za-z0-9._-]{3,}
sysid (?-i)\bHostName +[A-Za-z0-9._-]{3,}
sysid (?-i)\bHost[ =:]+[A-Za-z0-9._-]{3,}
url https?://[^ )>"'`\]\\]+
EOF

if [[ -n "$IDENT_FILE" ]]; then
  # strip CR, comments, blank lines; everything becomes category "private"
  sed -e 's/\r$//' -e '/^[[:space:]]*#/d' -e '/^[[:space:]]*$/d' "$IDENT_FILE" \
    | sed -e 's/^/private /' >>"$WORK/patterns.txt"
fi

# Benign substrings (case-insensitive) never reported.
# users.noreply.github.com / noreply@github.com: the pseudonymous identities this
# skill tells you to commit with — they reveal only the GitHub login, which the
# repo URL already does. Without this line the scanner would block its own fix.
# 192.0.2. / 198.51.100. / 203.0.113. / 2001:db8: are the RFC 5737 / RFC 3849
# documentation ranges — never routable, the right placeholder for any IP.
# access_token": access_token is the dict-key/variable idiom from the audit.
cat >"$WORK/allow.txt" <<'EOF'
example.com
example.org
example.net
example.test
example.invalid
localhost
127.0.0.1
0.0.0.0
255.255.255.255
::1
yourname
your-name
<user>
<username>
<host>
<domain>
$home
${home}
~/
secret-token
claude.local
changeme
placeholder
redacted
xxxx
users.noreply.github.com
noreply@github.com
192.0.2.
198.51.100.
203.0.113.
2001:db8:
access_token": access_token
EOF
if [[ -n "${OPSEC_ALLOWLIST_FILE:-}" && -r "${OPSEC_ALLOWLIST_FILE}" ]]; then
  sed -e 's/\r$//' -e '/^[[:space:]]*#/d' -e '/^[[:space:]]*$/d' "$OPSEC_ALLOWLIST_FILE" >>"$WORK/allow.txt"
fi

# ---------------------------------------------------------------------------
# Annotated line streams:  <commit>\t<file>\t<text>
# ---------------------------------------------------------------------------
: >"$WORK/stream.txt"

emit_file() { # <path-on-disk> <label-for-file-column> <commit-column>
  local p="$1" f="$2" c="$3"
  [[ -f "$p" ]] || return 0
  # Skip binary files. rg cannot match a NUL (rg 15 refuses the pattern and exits 2), so this test used to pass
  # every binary file into the stream, and one NUL there made rg read the whole stream as binary: total=0.
  if ! LC_ALL=C grep -qI . "$p" 2>/dev/null; then return 0; fi
  awk -v f="$f" -v c="$c" 'BEGIN{OFS="\t"} {print c, f, $0}' "$p"
}

if [[ "$MODE" == "tree" ]]; then
  # 0) plain files / directories, no git involved (label TREE); .git dirs skipped
  for root in "${TREE_PATHS[@]}"; do
    if [[ -f "$root" ]]; then
      emit_file "$root" "$(basename "$root")" TREE
    else
      root="${root%/}"
      find "$root" -type f -not -path '*/.git/*' -print0 | while IFS= read -r -d '' p; do
        emit_file "$p" "${p#"$root"/}" TREE
      done
    fi
  done >>"$WORK/stream.txt"
  DO_HISTORY=0
else

if [[ "$(git -C "$REPO" rev-parse --is-bare-repository 2>/dev/null)" == "true" ]]; then
  # bare / --mirror clone (e.g. a rewrite candidate): no work tree to walk;
  # history, metadata, tags and dangling blobs below still apply
  :
else
# 1) tracked working tree
git -C "$REPO" ls-files -z | while IFS= read -r -d '' f; do
  emit_file "$REPO/$f" "$f" HEAD
done >>"$WORK/stream.txt"

# 2) untracked (not ignored) files
git -C "$REPO" ls-files -z --others --exclude-standard | while IFS= read -r -d '' f; do
  emit_file "$REPO/$f" "$f" UNTRACKED
done >>"$WORK/stream.txt"
fi

# 3) commit metadata (authors, committers, subject+body) across all refs
git -C "$REPO" log --all --reflog --format='%h%x09<meta-author>%x09%an <%ae> | %cn <%ce>' >>"$WORK/stream.txt"
# -z: one NUL-terminated record per commit; fold multi-line bodies onto one line
git -C "$REPO" log --all --reflog -z --format='%h%x09<meta-message>%x09%s %b' | tr '\n\r\0' '  \n' >>"$WORK/stream.txt"
# annotated tag objects carry their own tagger identity + message
git -C "$REPO" for-each-ref --format='%(refname:short) %(objecttype)' refs/tags \
  | awk '$2=="tag"{print $1}' \
  | while IFS= read -r t; do
      git -C "$REPO" cat-file -p "refs/tags/$t" | tr '\t' ' ' | awk -v t="$t" 'BEGIN{OFS="\t"} {print "tag=" t, "<meta-tag>", $0}'
    done >>"$WORK/stream.txt" || true

# 4) full history: added AND removed lines of every diff, all refs + reflog + stash
if [[ "$DO_HISTORY" == "1" ]]; then
  git -C "$REPO" log -p --all --reflog --full-history -M -C --no-color --format='%x01COMMIT %h' \
    | awk 'BEGIN{OFS="\t"; c=""; f=""}
      /^\x01COMMIT /{c=$2; f=""; next}
      /^diff --git /{ f=$0; sub(/^diff --git a\/.* b\//,"",f); next}
      /^\+\+\+ b\//{ f=substr($0,7); next}
      /^(---|\+\+\+|index |new file|deleted file|similarity|rename |Binary files)/{next}
      /^[+-]/{ if(c!="" && f!="") print c, f, substr($0,2) }' \
    >>"$WORK/stream.txt"
  # unreachable (dangling) blobs — content that no ref reaches any more
  git -C "$REPO" fsck --unreachable --no-reflogs 2>/dev/null \
    | awk '$2=="blob"{print $3}' \
    | while IFS= read -r sha; do
        git -C "$REPO" cat-file -p "$sha" | awk -v s="${sha:0:7}" 'BEGIN{OFS="\t"} {print "DANGLING", "<blob-" s ">", $0}'
      done >>"$WORK/stream.txt" || true
fi

fi  # MODE == repo

# ---------------------------------------------------------------------------
# Match, allowlist, mask, dedupe
# ---------------------------------------------------------------------------
: >"$WORK/findings.txt"
while IFS= read -r line; do
  [[ -z "$line" ]] && continue
  cat="${line%% *}"
  re="${line#* }"
  # mark every match in-line with \x02 ... \x03, keep the commit/file prefix
  rg -I --no-config -i -N -e "$re" -r $'\x02$0\x03' "$WORK/stream.txt" 2>/dev/null \
    | awk -v cat="$cat" -v mask="$MASK" -v allowfile="$WORK/allow.txt" '
      BEGIN{ FS="\t"; OFS=":"
        while((getline a < allowfile)>0){ a=tolower(a); gsub(/\r$/,"",a); if(a!="") allow[++n]=a } }
      {
        commit=$1; file=$2; text=$0
        sub(/^[^\t]*\t[^\t]*\t/,"",text)
        while(match(text,/\x02[^\x03]*\x03/)){
          m=substr(text,RSTART+1,RLENGTH-2); text=substr(text,RSTART+RLENGTH)
          lm=tolower(m); skip=0
          for(i=1;i<=n;i++) if(index(lm,allow[i])>0){skip=1;break}
          if(skip) continue
          if(mask!="0" && length(m)>3) m=substr(m,1,3) "***(" length(m) ")"
          gsub(/[\x02\x03]/,"",m); gsub(/[\x02\x03]/,"",file); gsub(/[\x02\x03]/,"",commit)
          print file, commit, cat, m
        }
      }' >>"$WORK/findings.txt" || true
done <"$WORK/patterns.txt"

sort -u "$WORK/findings.txt" >"$WORK/findings.sorted"
cat "$WORK/findings.sorted"

count() { awk -F: -v c="$1" '$3==c' "$WORK/findings.sorted" | wc -l | tr -d ' '; }
total_nonurl=$(awk -F: '$3!="url"' "$WORK/findings.sorted" | wc -l | tr -d ' ')
n_secret=$(count secret); n_pii=$(count pii); n_sysid=$(count sysid); n_private=$(count private); n_url=$(count url)
n_head=$(awk -F: '($2=="HEAD" || $2=="TREE") && $3!="url"' "$WORK/findings.sorted" | wc -l | tr -d ' ')
n_untracked=$(awk -F: '$2=="UNTRACKED" && $3!="url"' "$WORK/findings.sorted" | wc -l | tr -d ' ')
n_hist=$(awk -F: '$2!="HEAD" && $2!="TREE" && $2!="UNTRACKED" && $3!="url"' "$WORK/findings.sorted" | wc -l | tr -d ' ')
echo "OPSEC-SCAN SUMMARY repo=${REPO/#"$HOME"/\~} total=$total_nonurl secret=$n_secret pii=$n_pii sysid=$n_sysid private=$n_private url=$n_url head=$n_head history=$n_hist untracked=$n_untracked"
[[ "$total_nonurl" -eq 0 ]]

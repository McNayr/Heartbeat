#!/usr/bin/env bash
# Tests for integrations/hermes/bin/hermes-hb: it must exec `hermes --skills heartbeat "$@"`
# and, on a terminal, export PROGRAM_STATUS_TTY for the program-status plugin.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WRAPPER="$HERE/../bin/hermes-hb"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/hermes-verify-hermes-hb.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT
FAIL=0
ok()  { printf 'PASS: %s\n' "$1"; }
bad() { printf 'FAIL: %s\n' "$1"; FAIL=1; }

# a fake `hermes` that records how it was called
mkdir -p "$TMP/bin"
cat > "$TMP/bin/hermes" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$FAKE_OUT"
printf 'PROGRAM_STATUS_TTY=%s\n' "${PROGRAM_STATUS_TTY-unset}" >> "$FAKE_OUT"
EOF
chmod +x "$TMP/bin/hermes"

# 1. arguments pass through after --skills heartbeat
FAKE_OUT="$TMP/out1" PATH="$TMP/bin:$PATH" bash "$WRAPPER" --profile worker-a -z 'Reply OK' < /dev/null > /dev/null 2>&1
[ "$(head -6 "$TMP/out1" | tr '\n' ' ')" = "--skills heartbeat --profile worker-a -z Reply OK " ] \
  && ok "exec hermes --skills heartbeat + original args" || bad "argv was: $(tr '\n' ' ' < "$TMP/out1")"

# 2. without a terminal PROGRAM_STATUS_TTY stays unset
grep -q '^PROGRAM_STATUS_TTY=unset$' "$TMP/out1" && ok "no tty -> PROGRAM_STATUS_TTY unset" || bad "PROGRAM_STATUS_TTY set without a tty"

# 3. with a pty on stdin, PROGRAM_STATUS_TTY names that device
if command -v script >/dev/null 2>&1; then
  FAKE_OUT="$TMP/out3" PATH="$TMP/bin:$PATH" script -qfec "bash '$WRAPPER' chat" /dev/null > /dev/null 2>&1
  grep -Eq '^PROGRAM_STATUS_TTY=/dev/pts/[0-9]+$' "$TMP/out3" && ok "pty -> PROGRAM_STATUS_TTY=/dev/pts/N" || bad "PROGRAM_STATUS_TTY under a pty was: $(grep PROGRAM_STATUS_TTY "$TMP/out3")"

  # 4. the idle announcement is written to the pty only once hermes reads it in raw mode
  cat > "$TMP/bin/hermes" <<'EOF'
#!/usr/bin/env bash
sleep 1            # startup: still in canonical mode, no idle may be sent yet
stty -icanon -echo # the prompt reader is up
sleep 2
EOF
  PATH="$TMP/bin:$PATH" script -qfec "bash '$WRAPPER' chat" "$TMP/typescript" > /dev/null 2>&1
  if grep -aq $'\e]7501;state=idle:app=hermes\e\\\\' "$TMP/typescript"; then ok "idle announced once the prompt reader is in raw mode"; else bad "no idle record in the pty output"; fi
  cat > "$TMP/bin/hermes" <<'EOF'
#!/usr/bin/env bash
sleep 2            # never leaves canonical mode (a one-shot run)
EOF
  PATH="$TMP/bin:$PATH" script -qfec "bash '$WRAPPER' chat" "$TMP/typescript2" > /dev/null 2>&1
  if grep -aq $'\e]7501' "$TMP/typescript2"; then bad "idle announced although the prompt reader never came up"; else ok "no idle without a raw-mode reader"; fi
else
  printf 'SKIP: script(1) not available for the pty test\n'
fi

exit $FAIL

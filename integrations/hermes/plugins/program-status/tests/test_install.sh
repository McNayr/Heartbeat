#!/usr/bin/env bash
# Tests for integrations/hermes/install_program_status_plugin.sh (run from anywhere).
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALLER="$HERE/../../../install_program_status_plugin.sh"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/hermes-verify-program-status-install.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT
FAIL=0
ok()   { printf 'PASS: %s\n' "$1"; }
bad()  { printf 'FAIL: %s\n' "$1"; FAIL=1; }

# 1. --check before install reports missing (exit 1)
HERMES_HOME="$TMP/home" bash "$INSTALLER" --check >/dev/null 2>&1 && bad "--check passes before install" || ok "--check fails before install"

# 2. install copies __init__.py + plugin.yaml into <home>/plugins/program-status/
out="$(HERMES_HOME="$TMP/home" bash "$INSTALLER" 2>&1)" || bad "installer exited non-zero: $out"
[ -f "$TMP/home/plugins/program-status/__init__.py" ] && [ -f "$TMP/home/plugins/program-status/plugin.yaml" ] \
  && ok "plugin files installed" || bad "plugin files missing after install"
[ -d "$TMP/home/plugins/program-status/tests" ] && bad "tests directory copied into the profile" || ok "tests not copied"

# 3. --check after install passes, and the installer prints the config lines to add
HERMES_HOME="$TMP/home" bash "$INSTALLER" --check >/dev/null 2>&1 && ok "--check passes after install" || bad "--check fails after install"
printf '%s' "$out" | grep -q 'client_env_passthrough' && ok "prints the client_env_passthrough config hint" || bad "no config hint printed"

# 4. --profile NAME installs under <home>/profiles/NAME/plugins/
HERMES_HOME="$TMP/home" bash "$INSTALLER" --profile worker-z >/dev/null 2>&1
[ -f "$TMP/home/profiles/worker-z/plugins/program-status/__init__.py" ] && ok "--profile installs into the profile" || bad "--profile did not install into the profile"

# 5. a foreign file inside the target dir is never overwritten or removed
printf 'keep me\n' > "$TMP/home/plugins/program-status/NOTES.txt"
HERMES_HOME="$TMP/home" bash "$INSTALLER" >/dev/null 2>&1
[ "$(cat "$TMP/home/plugins/program-status/NOTES.txt")" = "keep me" ] && ok "foreign file preserved" || bad "foreign file touched"

exit $FAIL

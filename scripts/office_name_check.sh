#!/usr/bin/env bash
# The Office's startup line (the Heartbeat Console's "Name your business"): with no company/org.json and no
# "not now" marker (company/.name-later, which company.py later leaves), print one line that asks the agent to ask
# the user, once, what their business is called. A file check only: nothing slow, silent when a company exists
# (so a named company's startup output never changes), and it never fails the caller.
#
# Usage: scripts/office_name_check.sh [HEARTBEAT_HOME]
#   The home is the argument, else $HEARTBEAT_HOME, else this script's parent folder. The company folder is
#   $HEARTBEAT_COMPANY_DIR, else $HEARTBEAT_WORKSPACE/company, else <home>/company (company.py's own order).
#   The company script is the kit's <home>/console/scripts/company.py, else <Console checkout>/scripts/company.py
#   ($HEARTBEAT_CONSOLE_REPO, else ~/Projects/heartbeat-console).
set -uo pipefail

here="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
home="${1:-${HEARTBEAT_HOME:-$here}}"
if [ -n "${HEARTBEAT_COMPANY_DIR:-}" ]; then
  company="$HEARTBEAT_COMPANY_DIR"
elif [ -n "${HEARTBEAT_WORKSPACE:-}" ]; then
  company="$HEARTBEAT_WORKSPACE/company"
else
  company="$home/company"
fi

[ -f "$company/org.json" ] && exit 0
[ -e "$company/.name-later" ] && exit 0

if [ -f "$home/console/scripts/company.py" ]; then
  script="$home/console/scripts/company.py"
else
  script="${HEARTBEAT_CONSOLE_REPO:-$HOME/Projects/heartbeat-console}/scripts/company.py"
fi
printf 'Office: no company yet. Ask the user once what their business is called, then run python3 "%s" init --name "<name>"; if they say not now, run python3 "%s" later.\n' "$script" "$script"
exit 0

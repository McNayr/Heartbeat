#!/usr/bin/env bash
# Compatibility entrypoint: older aliases and habits call this name.
# The canonical launcher is bin/heartbeat.sh.
exec "${HEARTBEAT_HOME:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}/bin/heartbeat.sh" "$@"

#!/usr/bin/env python3
"""Restart the Console service without cutting a chat turn off (docs/BACKEND.md → "Restarting the Console").

    python3 scripts/console_restart.py --when-idle --detach    # how agents restart it
    python3 scripts/console_restart.py --when-idle             # from a terminal: wait here, then restart

``--when-idle`` waits until ``GET /api/chat/runs?active=1`` is empty, at most ``--timeout`` seconds, and then restarts
the systemd user unit; on a timeout nothing is restarted (exit 1). ``--detach`` does that in a transient unit of its
own and returns at once: an agent answering in a Console chat is itself an active run, so waiting in the foreground
would wait for itself.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

UNIT = "heartbeat-console"


def active_runs(url: str) -> int:
    """How many chat turns run now. 0 when nothing listens (the Console is down); raises when it cannot be told."""
    try:
        with urllib.request.urlopen(f"{url}/api/chat/runs?active=1", timeout=5) as resp:
            return len(json.load(resp)["runs"])
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, ConnectionRefusedError):
            return 0
        raise


def run_command(command: list[str]) -> int:
    return subprocess.run(command, check=False).returncode


def main(
    argv: list[str] | None = None,
    *,
    count: Callable[[str], int] = active_runs,
    run: Callable[[list[str]], int] = run_command,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> int:
    parser = argparse.ArgumentParser(description="Restart the Heartbeat Console service.")
    parser.add_argument("--when-idle", action="store_true", help="wait until no chat turn is running")
    parser.add_argument("--detach", action="store_true", help="wait and restart in the background, return at once")
    parser.add_argument("--timeout", type=float, default=900.0, help="seconds to wait (default 900)")
    parser.add_argument("--url", default=f"http://127.0.0.1:{os.environ.get('HEARTBEAT_CONSOLE_PORT') or 8787}")
    parser.add_argument("--unit", default=UNIT)
    args = parser.parse_args(argv)

    if args.detach:
        again = [sys.executable, str(Path(__file__).resolve()), "--timeout", str(args.timeout), "--url", args.url,
                 "--unit", args.unit, *(["--when-idle"] if args.when_idle else [])]
        code = run(["systemd-run", "--user", "--collect", "--quiet", *again])
        print(f"{args.unit} will restart in the background (journalctl --user shows how it went)" if code == 0
              else "could not schedule the restart (systemd-run failed)")
        return code

    if args.when_idle:
        deadline = clock() + args.timeout
        while True:
            try:
                busy = count(args.url)
                state = f"{busy} chat turn(s) running"
            except Exception as exc:  # noqa: BLE001 - not knowing is not idle
                busy, state = 1, f"cannot read the active runs ({exc})"
            if not busy:
                break
            if clock() >= deadline:
                print(f"not restarted: {state} after {args.timeout:g} s. If you are answering in a Console chat, use --detach.")
                return 1
            print(f"waiting: {state}", flush=True)
            sleep(2.0)

    code = run(["systemctl", "--user", "restart", args.unit])
    print(f"restarted {args.unit}" if code == 0 else f"systemctl restart {args.unit} failed ({code})")
    return code


if __name__ == "__main__":
    sys.exit(main())

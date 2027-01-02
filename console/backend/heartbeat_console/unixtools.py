"""What `ps` and `lsof` say, for machines without /proc (macOS). Nothing here has run on a Mac.

The programs are taken from where macOS keeps them before PATH is searched: a service may have no /usr/sbin on its PATH,
and a `ps` of someone's own earlier on it must not say who is calling.
"""

from __future__ import annotations

import os
import shutil
import subprocess

TIMEOUT_S = 5.0


def _program(name: str, usual: str) -> str:
    return usual if os.access(usual, os.X_OK) else shutil.which(name) or usual


def ps() -> str:
    return _program("ps", "/bin/ps")


def lsof() -> str:
    return _program("lsof", "/usr/sbin/lsof")


def run(argv: list[str]) -> str | None:
    """What the program printed; None when it could not run, did not finish, or failed and printed nothing. lsof exits 1
    also when only some of what was asked for was found, so output counts whatever the exit code."""
    try:
        done = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=TIMEOUT_S,
                              stdin=subprocess.DEVNULL, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 or done.stdout else None

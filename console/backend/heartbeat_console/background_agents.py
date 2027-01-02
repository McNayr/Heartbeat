"""Background subagents of Hermes panes, for the Office.

Hermes' own terminal status (OSC 7501, `display.program_status`) reports `done` as soon as a turn's reply ends,
even while that turn's background `delegate_task` subagents still run. Hermes records each background
delegation in its state database (`<HERMES_HOME>/state.db`, table `async_delegations`, one row per batch with
`parent_session_id`, `state`, `completed_at`, `owner_pid`). This module joins a Herdr terminal to that record:

    terminal --hc get--> pid --/proc/<pid>/fd/0--> /dev/pts/N
             --<home>/terminal-sessions/tty-dev-pts-N--> Hermes session id
             --state.db async_delegations--> batches still running (and their task count)

Read-only throughout (sqlite opened with mode=ro). Every step fails soft: no answer means "no background work
known", never an error in the Office.
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
import subprocess
from pathlib import Path
from typing import Callable, Iterable

# Rows in any of these states are finished, whatever completed_at says.
FINISHED_STATES = frozenset({"completed", "failed", "cancelled", "canceled", "error", "interrupted", "orphaned",
                             "abandoned", "timed_out", "timeout", "stopped", "superseded"})
HC_TIMEOUT_S = 3.0


def hermes_homes(home: Path) -> list[Path]:
    """The default Hermes home and every profile home under it."""
    homes = [home]
    profiles = home / "profiles"
    if profiles.is_dir():
        homes += sorted(p for p in profiles.iterdir() if p.is_dir())
    return homes


def tty_of_pid(pid: int, proc: Path = Path("/proc")) -> str | None:
    """The controlling pty of a process, from its stdin (/dev/pts/N), or None."""
    try:
        target = os.readlink(proc / str(pid) / "fd" / "0")
    except OSError:
        return None
    return target if target.startswith("/dev/pts/") else None


def session_of_tty(tty: str, homes: Iterable[Path]) -> tuple[Path, str] | None:
    """(home, session id) from the newest Hermes breadcrumb for this tty across homes, or None."""
    name = "tty-" + tty.strip("/").replace("/", "-")  # /dev/pts/12 -> tty-dev-pts-12
    best: tuple[float, Path, str] | None = None
    for home in homes:
        crumb = home / "terminal-sessions" / name
        try:
            data = json.loads(crumb.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):  # RecursionError: nested too deep
            continue
        if not isinstance(data, dict):
            continue
        try:
            ts = float(data.get("ts") or 0)
        except (TypeError, ValueError, OverflowError):  # not a number, or too big for one
            continue
        if not math.isfinite(ts):  # NaN or infinity cannot be ordered against a real time
            continue
        sid = data.get("session_id")
        if isinstance(sid, str) and sid and (best is None or ts > best[0]):
            best = (ts, home, sid)
    return (best[1], best[2]) if best else None


def _pid_alive(pid: object) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return True  # unknown owner: trust the row
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, OverflowError):  # OverflowError: too big to be any process's id
        return False
    except PermissionError:
        return True
    return True


def running_subagents(home: Path, session_id: str) -> int:
    """How many background subagent tasks of this session are still running (0 when none or unknown)."""
    db = home / "state.db"
    if not db.is_file():
        return 0
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=1.0)
    except sqlite3.Error:
        return 0
    try:
        rows = con.execute(
            "SELECT state, owner_pid, task_json FROM async_delegations "
            "WHERE parent_session_id = ? AND completed_at IS NULL", (session_id,)).fetchall()
    except sqlite3.Error:
        return 0
    finally:
        con.close()
    count = 0
    for state, owner_pid, task_json in rows:
        if str(state or "").lower() in FINISHED_STATES or not _pid_alive(owner_pid):
            continue
        count += _task_count(task_json)
    return count


def _task_count(task_json: object) -> int:
    try:
        data = json.loads(task_json) if isinstance(task_json, str) and task_json else None
    except (ValueError, RecursionError):  # RecursionError: nested too deep
        data = None
    if isinstance(data, list) and data:
        return len(data)
    if isinstance(data, dict):
        for key in ("tasks", "task_list"):
            if isinstance(data.get(key), list) and data[key]:
                return len(data[key])
    return 1


def hc_pid(terminal: str) -> int | None:
    """The terminal's process id from `hc get <t> --json`, or None."""
    try:
        done = subprocess.run(["hc", "get", terminal, "--json"], capture_output=True, text=True, timeout=HC_TIMEOUT_S,
                              check=False)
        pid = json.loads(done.stdout).get("pid") if done.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        return None
    return pid if isinstance(pid, int) else None


def background_counts(terminals: Iterable[str], home: Path, *, pid_of: Callable[[str], int | None] = hc_pid,
                      tty_of: Callable[[int], str | None] = tty_of_pid) -> dict[str, int]:
    """Terminal -> running background subagent tasks, for the terminals that have any."""
    homes = hermes_homes(home)
    out: dict[str, int] = {}
    for terminal in terminals:
        pid = pid_of(terminal)
        tty = tty_of(pid) if pid else None
        found = session_of_tty(tty, homes) if tty else None
        if not found:
            continue
        n = running_subagents(*found)
        if n:
            out[terminal] = n
    return out


def background_label(n: int) -> str:
    return f"{n} subagent{'s' if n != 1 else ''} running in the background"

"""Best-effort local process listing via /proc, or ps and lsof without it (no psutil dependency).

Only processes owned by the current user expose ``cwd``; everything else degrades to None. The ps and lsof way has not
run on a Mac.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Iterable

from . import unixtools

PROC = Path("/proc")


def _list_without_proc(wanted: set[str] | None) -> list[dict[str, Any]]:
    """``list_processes`` from ps, with one lsof call for the working folders. The command line is split at spaces, so a
    program whose path holds one is not recognised by name."""
    out: list[dict[str, Any]] = []
    for row in (unixtools.run([unixtools.ps(), "-A", "-ww", "-o", "pid=", "-o", "command="]) or "").splitlines():
        pid, _, cmd = row.strip().partition(" ")
        cmd = cmd.strip()
        if not pid.isdigit() or not cmd:
            continue
        names = [os.path.basename(a) for a in cmd.split()[:2]]
        name = next((n for n in names if wanted is None or n.lower() in wanted), None)
        if name is not None:
            out.append({"pid": int(pid), "name": name, "cmdline": cmd, "cwd": None})
    if not out:
        return out
    folders: dict[int, str] = {}
    current = 0
    asked = ",".join(str(p["pid"]) for p in out)
    for line in (unixtools.run([unixtools.lsof(), "-a", "-d", "cwd", "-Fn", "-p", asked]) or "").splitlines():
        if line.startswith("p") and line[1:].isdigit():
            current = int(line[1:])
        elif line.startswith("n") and current:
            folders[current] = line[1:]
    for process in out:
        process["cwd"] = folders.get(process["pid"])
    return out


def list_processes(names: Iterable[str] | None = None) -> list[dict[str, Any]]:
    """[{pid, name, cmdline, cwd}] for processes whose comm/argv[0] basename matches ``names``.

    ``names=None`` lists every readable process. Never raises.
    """
    wanted = {n.lower() for n in names} if names else None
    out: list[dict[str, Any]] = []
    if not PROC.is_dir():
        return _list_without_proc(wanted)
    try:
        entries = os.listdir(PROC)
    except OSError:
        return out
    for entry in entries:
        if not entry.isdigit():
            continue
        pid = int(entry)
        base = PROC / entry
        try:
            comm = (base / "comm").read_text(errors="replace").strip()
            raw = (base / "cmdline").read_bytes()
        except OSError:
            continue
        argv = [a.decode("utf-8", "replace") for a in raw.split(b"\0") if a]
        argv0 = os.path.basename(argv[0]) if argv else ""
        # Node-based CLIs (claude, codex) show up as `node` with the script path in argv[1].
        argv1 = os.path.basename(argv[1]) if len(argv) > 1 else ""
        candidates = {comm.lower(), argv0.lower(), argv1.lower()}
        if wanted is not None and not (candidates & wanted):
            continue
        try:
            cwd = os.readlink(base / "cwd")
        except OSError:
            cwd = None
        name = next((c for c in (comm, argv0, argv1) if wanted is None or c.lower() in wanted), comm)
        out.append({"pid": pid, "name": name, "cmdline": " ".join(argv), "cwd": cwd})
    return out

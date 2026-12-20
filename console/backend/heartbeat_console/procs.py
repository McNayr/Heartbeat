"""Best-effort local process listing via /proc (no psutil dependency).

Only processes owned by the current user expose ``cwd``; everything else degrades to None.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Iterable

PROC = Path("/proc")


def list_processes(names: Iterable[str] | None = None) -> list[dict[str, Any]]:
    """[{pid, name, cmdline, cwd}] for processes whose comm/argv[0] basename matches ``names``.

    ``names=None`` lists every readable process. Never raises.
    """
    wanted = {n.lower() for n in names} if names else None
    out: list[dict[str, Any]] = []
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

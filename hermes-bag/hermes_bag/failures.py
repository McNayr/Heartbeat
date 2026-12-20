"""Failure ledger: one line per distinct failure, newest first, capped, counted.

Improvement Plan 2026-11, Phase 3d (metric M7: repeated identical failures
across sessions). `checkpoint --failed "..."` records here; the focused packet
surfaces the lane's recent entries so the next session does not rerun a known
failure. Identical messages roll into a counter instead of repeating — the
anti-rut rule (3g) applied to this writer.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Any

FAILURES_REL = Path("docs") / "FAILURES.md"
FAILURES_CAP = 50
_HEADER = (
    "# Failures Ledger\n\n"
    "One line per distinct failure, newest first, capped at "
    f"{FAILURES_CAP}. Identical messages roll into a counter. Written by "
    "`python -m hermes_bag.cli checkpoint --failed \"...\"`; read by the focused packet. "
    "Before retrying something, check it is not already here.\n\n"
)
_ENTRY_RE = re.compile(
    r"^- `(?P<when>[^`]+)`(?: \[(?P<lane>[^\]]+)\])? (?P<message>.*?)(?: \(x(?P<count>\d+), first `(?P<first>[^`]+)`\))?$"
)


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse(text: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for line in text.splitlines():
        match = _ENTRY_RE.match(line)
        if not match:
            continue
        entries.append(
            {
                "when": match.group("when"),
                "lane": match.group("lane") or "",
                "message": match.group("message"),
                "count": int(match.group("count") or 1),
                "first": match.group("first") or match.group("when"),
            }
        )
    return entries


def _render(entries: list[dict[str, Any]]) -> str:
    lines = []
    for entry in entries:
        lane = f" [{entry['lane']}]" if entry["lane"] else ""
        suffix = f" (x{entry['count']}, first `{entry['first']}`)" if entry["count"] > 1 else ""
        lines.append(f"- `{entry['when']}`{lane} {entry['message']}{suffix}")
    return _HEADER + "\n".join(lines) + ("\n" if lines else "")


def _ledger_path(target_dir: str | Path) -> Path:
    return Path(target_dir).expanduser().resolve() / FAILURES_REL


def record_failure(target_dir: str | Path, message: str, lane: str | None = None, when: str | None = None) -> Path:
    """Prepend a failure (or bump its counter if the same lane already logged the same message)."""
    path = _ledger_path(target_dir)
    message = " ".join(str(message).split())
    if not message:
        raise ValueError("failure message must not be empty")
    entries = _parse(path.read_text(encoding="utf-8")) if path.is_file() else []
    stamp = when or _now()
    lane = (lane or "").strip()
    existing = next((e for e in entries if e["message"] == message and e["lane"] == lane), None)
    if existing:
        entries.remove(existing)
        existing.update({"when": stamp, "count": existing["count"] + 1})
        entries.insert(0, existing)
    else:
        entries.insert(0, {"when": stamp, "lane": lane, "message": message, "count": 1, "first": stamp})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_render(entries[:FAILURES_CAP]), encoding="utf-8")
    return path


def recent_failures(target_dir: str | Path, lane: str | None = None, limit: int | None = 5) -> list[dict[str, Any]]:
    """Newest entries first; with `lane`, that lane's entries plus untagged ones."""
    path = _ledger_path(target_dir)
    if not path.is_file():
        return []
    entries = _parse(path.read_text(encoding="utf-8"))
    if lane:
        entries = [e for e in entries if e["lane"] in ("", lane)]
    return entries[:limit] if limit is not None else entries

#!/usr/bin/env python3
"""List the operator's live agent sessions in one call.

The orchestrator answers "list my sessions" with this instead of working out hc's JSON:
it reads the Heartbeat Console's GET /api/agents (Herdr terminals named the way the
operator sees them in herdr-app, "<space> / <tab>") and prints one line per live agent,
the ones that need the operator first, then plain shells on one line.

Usage: scripts/sessions.py [--all] [--url http://127.0.0.1:8787]
  --all   also the five most recent Hermes / Claude Code / Codex session records
Exits 1 with a hint when the Console is down. Read-only; stdlib only.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any, Callable, TextIO

DEFAULT_URL = os.environ.get("HEARTBEAT_CONSOLE_URL", "http://127.0.0.1:8787")
CONSOLE_UP = repr(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "scripts", "console_up.sh"))  # the kit's starter
STATE_ORDER = {"blocked": 0, "error": 1, "working": 2, "idle": 3, "done": 4}
RECENT_PER_RUNTIME = 5
HOME = os.path.expanduser("~")


def fetch_json(url: str, timeout: float) -> dict[str, Any]:
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.load(resp)


def _one_line(text: str) -> str:
    """``text`` as one line: control and direction characters and line ends spelled out (as sandbox_checks.py does). A
    terminal chooses much of what is listed, and could otherwise forge a row."""
    return "".join(ch if ch.isprintable() else ascii(ch)[1:-1] for ch in text)


def _short_cwd(cwd: Any) -> str:
    if not isinstance(cwd, str) or not cwd:
        return ""
    return "~" + cwd[len(HOME):] if cwd == HOME or cwd.startswith(HOME + "/") else cwd


def _label(row: dict[str, Any]) -> str:
    return _one_line(str(row.get("where") or row.get("name") or row.get("id")))  # here too: the column's width


def _recency(row: dict[str, Any]) -> str:
    return str(row.get("last_active_at") or "")


def _herdr_lines(herdr: dict[str, Any]) -> list[str]:
    if not herdr.get("available"):
        lines = [f"Herdr unavailable: {herdr.get('error') or 'no error given'}"]
        for name, backend in sorted((herdr.get("backends") or {}).items()):
            if not backend.get("available"):
                lines.append(f"  {name}: {backend.get('error')}")
        return lines
    rows = [r for r in herdr.get("agents") or [] if isinstance(r, dict)]
    hc = [r for r in rows if r.get("backend") == "hc"]
    live = [r for r in hc if r.get("lifecycle", "live") == "live"]
    finished = len(hc) - len(live)
    agents = [r for r in live if r.get("role") == "agent"]
    shells = [r for r in live if r.get("role") != "agent"]
    # Needing the operator first (blocked, error), then working, then the rest; most recent first within each.
    agents.sort(key=_recency, reverse=True)
    agents.sort(key=lambda r: STATE_ORDER.get(str(r.get("state")), 9))
    counts: dict[str, int] = {}
    for r in agents:
        counts[str(r.get("state"))] = counts.get(str(r.get("state")), 0) + 1
    by_state = ", ".join(f"{n} {s}" for s, n in sorted(counts.items(), key=lambda kv: STATE_ORDER.get(kv[0], 9)))
    lines = [
        f"Herdr terminals: {len(live)} live ({len(agents)} agents: {by_state or 'none'}; {len(shells)} shells)"
        + (f"; {finished} finished (hidden)" if finished else "")
    ]
    width = max((len(_label(r)) for r in agents), default=0)
    for r in agents:
        parts = [f"{r.get('id', ''):<5}", f"{r.get('state', ''):<8}", f"{r.get('kind', ''):<7}", _label(r).ljust(width)]
        cwd = _short_cwd(r.get("cwd"))
        if cwd and cwd != "~":
            parts.append(cwd)
        if r.get("activity"):
            parts.append(f"- {r['activity']}")
        lines.append("  ".join(parts).rstrip())
    if shells:
        lines.append("Shells: " + ", ".join(f"{r.get('id')} {_label(r)}" for r in shells))
    legacy = [r for r in rows if r.get("backend") == "legacy"]
    if legacy:
        lines.append("Old herdr (legacy) panes: " + ", ".join(f"{r.get('id')} {_label(r)} [{r.get('state')}]" for r in legacy))
    return lines


def _recent_lines(payload: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    for key, title, text_key, live_key in (
        ("hermes", "Hermes", "title", "active"),
        ("claude_code", "Claude Code", "first_prompt", "running"),
        ("codex", "Codex", "first_prompt", "running"),
    ):
        src = payload.get(key) or {}
        if not src.get("available"):
            lines.append(f"{title}: unavailable ({src.get('error') or 'no error given'})")
            continue
        recent = sorted((s for s in src.get("sessions") or [] if isinstance(s, dict)), key=_recency, reverse=True)
        lines.append(f"Recent {title} sessions:")
        for s in recent[:RECENT_PER_RUNTIME]:
            text = " ".join(str(s.get(text_key) or "").split())[:70]
            flag = "  running" if s.get(live_key) else ""
            lines.append(f"  {str(s.get('last_active_at') or '')[:16]}  {s.get('id')}  {text}{flag}")
    return lines


def format_sessions(payload: dict[str, Any], show_all: bool = False) -> str:
    lines = _herdr_lines(payload.get("herdr") or {})
    if show_all:
        lines += _recent_lines(payload)
    return "\n".join(map(_one_line, lines))


def main(
    argv: list[str] | None = None,
    fetch: Callable[[str, float], dict[str, Any]] = fetch_json,
    out: TextIO = sys.stdout,
    err: TextIO = sys.stderr,
) -> int:
    parser = argparse.ArgumentParser(description="List the operator's live agent sessions in one call.")
    parser.add_argument("--all", action="store_true", help="also the most recent session records per runtime")
    parser.add_argument("--url", default=DEFAULT_URL, help="Heartbeat Console base URL")
    args = parser.parse_args(argv)
    try:
        payload = fetch(f"{args.url.rstrip('/')}/api/agents", 20.0)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        print(
            _one_line(f"Heartbeat Console not reachable at {args.url} ({exc}). Start it with {CONSOLE_UP}, "
                      "or read herdr-core directly: hc ls (and herdr-app ls for space names)."),
            file=err,
        )
        return 1
    print(format_sessions(payload, show_all=args.all), file=out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""`prime`: one startup command that replaces the four-step ritual.

Improvement Plan 2026-11, Phase 3i. Composes what a session needs to start —
identity, the lane's task and next step, the focused packet's open-first set
and selected brief, then the volatile tail (mode, budget, recent failures,
Recite) — from the same durable sources as `status`, `handoff` and `packet`,
in the Phase 3h band order (nothing above `## Mode` depends on clock, usage or
mode), hard-capped so it never becomes the thing it replaces.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
from typing import Any

from .context_packet import (
    DEFAULT_TOP,
    MODE_TOKEN_BUDGETS,
    VOLATILE_MARKER,
    PortfolioView,
    build_startup_packet,
    portfolio_lanes,
    portfolio_lines,
    portfolio_view,
)
from .handoff import load_lane
from .status import DEFAULT_PRIMARY_RUNTIME, format_agent_caps, runtime_agent_caps
from .usage_budget import profile_for_runtime

PRIME_MAX_BYTES = 6000  # ~1.5K tokens: the plan's default ceiling for the startup read
_TASK_CHARS = 400
_NEXT_CHARS = 600
_FIELD_CHARS = 300
_FAILURES = 3
_TRUNCATED_NOTE = "… (truncated to {cap} B — run `python -m hermes_bag.cli handoff --target {target} --lane {lane} --for new` for the full brief)"


def _clip(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[:limit].rsplit(" ", 1)[0].rstrip(" ,;:/-") + " …"


def _mode_lines(mode: str, packet: dict[str, Any], status: Any | None, primary_runtime: str) -> list[str]:
    lines = [f"- {mode} — {packet.get('read_ceiling', '')}"]
    if status is not None:
        caps = status.runtime_agent_caps or runtime_agent_caps(status.primary_runtime, status.max_parallel_agents, status.mode)
        lines.append(f"- Max parallel agents: {format_agent_caps(caps)}; checkpoint now: {'yes' if status.should_checkpoint else 'no'}; broad research: {'yes' if status.allow_broad_research else 'no'}")
        if status.reasons:
            lines.append(f"- Reasons: {', '.join(status.reasons)}")
    else:
        caps = runtime_agent_caps(primary_runtime, _primary_cap_for(mode, primary_runtime), mode)
        lines.append(f"- Max parallel agents: {format_agent_caps(caps)}; mode given explicitly (no usage/log read)")
    return lines


def _primary_cap_for(mode: str, runtime: str) -> int | None:
    """Mode rails first (safe handoff 0, conserve 1), else the runtime's ceiling (Claude uncapped, Codex 3)."""
    return {"SAFE_HANDOFF": 0, "CONSERVE": 1}.get(mode, profile_for_runtime(runtime).normal_agents)


def build_prime(
    workspace: str | Path,
    project: str,
    *,
    target: str | Path | None = None,
    lane: str | None = None,
    mode: str | None = None,
    status: Any | None = None,
    checkpoints: str | Path | None = None,
    max_bytes: int = PRIME_MAX_BYTES,
    primary_runtime: str = DEFAULT_PRIMARY_RUNTIME,
) -> str:
    """Render the startup brief. `status` (a StatusReport) supplies the mode when `mode` is None."""
    resolved_mode = (mode or (status.mode if status is not None else None) or "NORMAL").upper()
    target_path = Path(target).expanduser().resolve() if target else None
    lane_slug = lane or project
    lanes_dir = Path(checkpoints) if checkpoints else (target_path / "checkpoints" if target_path else None)
    packet = build_startup_packet(workspace, project=project, mode=resolved_mode, budget=True, checkpoints=lanes_dir, lane=lane_slug)
    data = load_lane(target_path, lane_slug) if target_path else None
    selected = next((p for p in packet.get("projects", []) if p.get("display_name", "").lower() == project.lower()), None) or (packet.get("projects") or [None])[0]

    # Band 1: identity (stable)
    lines = [f"# Prime: {project}", "", f"Workspace: `{packet['workspace']}`"]
    if target_path:
        lines.append(f"Target: `{target_path}`")
    lines.append(f"Lane: `{data['lane'] if data else lane_slug}`")

    # Band 2: lane task + next step (changes per checkpoint, never per clock)
    lines.extend(["", "## Task"])
    if data:
        lines.append(f"- {_clip(data['active_task'], _TASK_CHARS)}")
        lines.extend(["", "## Next step", f"- {_clip(data['next_step'], _NEXT_CHARS)}"])
        if data["blockers"]:
            lines.append(f"- Blockers: {_clip('; '.join(data['blockers'][:2]), _FIELD_CHARS)}")
    else:
        lines.append(
            f"- no checkpoint for lane `{lane_slug}` yet — start from the brief below and end the session with "
            f"`python -m hermes_bag.cli checkpoint --target {target_path or '<repo>'} --lane {lane_slug} --json <scratch>.json`"
        )
        lines.extend(["", "## Next step", "- see the selected brief's Next below"])

    # Band 3: open-first + selected brief (changes when briefs change)
    lines.extend(["", "## Open first"])
    lines.extend(f"- `{item}`" for item in packet.get("open_first", []))
    if selected:
        lines.extend(["", f"## Brief: {selected['display_name']} (`{selected['source_file']}`)"])
        for label, key in (("Summary", "current_summary"), ("Resume", "resume_from"), ("Next", "next_moves")):
            value = selected.get(key) or ""
            if value:
                lines.append(f"- {label}: {_clip(value, _FIELD_CHARS)}")

    # Band 4: volatile tail, rising importance, Recite last
    lines.extend(["", VOLATILE_MARKER])
    lines.extend(_mode_lines(resolved_mode, packet, status, primary_runtime))
    budget = packet.get("budget")
    if budget:
        verdict = "over budget" if budget["over_budget"] else "within budget"
        lines.append(f"- Budget: {verdict} — {budget['total_tokens']} est. tokens of {budget['limit']} for {budget['mode']} (open-first set)")
    failures = packet.get("failures") or []
    if failures:
        lines.extend(["", "## Recent failures"])
        for entry in failures[:_FAILURES]:
            count = f" (x{entry['count']})" if entry.get("count", 1) > 1 else ""
            lines.append(f"- `{entry['when']}` {entry['message']}{count} — do not retry blind")
    recite = packet.get("recite")
    if recite:
        lines.extend(["", "## Recite"])
        lines.extend(f"STALE: `{path}` changed after this checkpoint" for path in recite.get("stale", []))
        lines.append(recite["text"].strip())
    text = "\n".join(lines).rstrip() + "\n"
    return _fit(text, max_bytes, target_path or "<repo>", data["lane"] if data else lane_slug)


def build_portfolio_prime(
    workspace: str | Path,
    *,
    target: str | Path | None = None,
    checkpoints: str | Path | None = None,
    mode: str | None = None,
    status: Any | None = None,
    top: int = DEFAULT_TOP,
    now: datetime | None = None,
    max_bytes: int = PRIME_MAX_BYTES,
    primary_runtime: str = DEFAULT_PRIMARY_RUNTIME,
) -> str:
    """Portfolio startup read (`prime` without --project), in the same 3h band order as the focused prime."""
    resolved_mode = (mode or (status.mode if status is not None else None) or "NORMAL").upper()
    target_path = Path(target).expanduser().resolve() if target else None
    lanes_dir = Path(checkpoints).expanduser() if checkpoints else (target_path / "checkpoints" if target_path else None)
    packet = build_startup_packet(workspace, mode=resolved_mode)
    view = portfolio_view(packet, portfolio_lanes(lanes_dir) if lanes_dir else [], top=top, now=now)

    # Band 1: identity (stable)
    head = ["# Prime: Heartbeat portfolio", "", f"Workspace: `{packet['workspace']}`"]
    if target_path:
        head.append(f"Target: `{target_path}`")
    # Band 2 (between head and tail, rendered by _fit_portfolio): one line per active project, other lanes,
    # the rest by name — changes per checkpoint or brief, never per mode.
    # Band 3: volatile tail
    tail = ["", VOLATILE_MARKER, *_mode_lines(resolved_mode, packet, status, primary_runtime)]
    return _fit_portfolio(head, view, tail, max_bytes)


_PORTFOLIO_TRIMMED_NOTE = "… (trimmed {n} lines to fit {cap} B — every project: `python -m hermes_bag.cli packet --compact`; every lane: SESSION_CONTEXT_CHECKPOINT.md)"


def _fit_portfolio(head: list[str], view: PortfolioView, tail: list[str], cap: int) -> str:
    """Least important first: the names-only line, then other lanes (oldest first), then active projects (lowest priority first)."""
    def render(trimmed_view: PortfolioView, note: str = "") -> str:
        return "\n".join([*head, *portfolio_lines(trimmed_view), *tail, *([note] if note else [])]).rstrip() + "\n"

    active, other_lanes, also = list(view.active), list(view.other_lanes), list(view.also)
    text, note, trimmed = render(view), "", 0
    while _size(text) > cap and (also or other_lanes or active):
        if also:
            also = []
        elif other_lanes:
            other_lanes.pop()
        else:
            active.pop()
        trimmed += 1
        note = _PORTFOLIO_TRIMMED_NOTE.format(n=trimmed, cap=cap)
        text = render(PortfolioView(active=active, other_lanes=other_lanes, also=also), note)
    if _size(text) > cap:
        note = note or _PORTFOLIO_TRIMMED_NOTE.format(n=trimmed, cap=cap)
        text = _cut(render(PortfolioView(active=active, other_lanes=other_lanes, also=also)), cap, note)
    return text


_TODO_HEADER_RE = re.compile(r"^- Open TODO \((?P<shown>\d+) shown of (?P<total>\d+)\):$")
_MIN_TODO = 3


def _size(text: str) -> int:
    return len(text.encode("utf-8"))


def _trim_open_todo(text: str, cap: int) -> str:
    """Drop Open TODO items from the end of Recite (keeping `_MIN_TODO`) until under cap."""
    lines = text.split("\n")
    header = next((i for i, line in enumerate(lines) if _TODO_HEADER_RE.match(line)), None)
    if header is None:
        return text
    match = _TODO_HEADER_RE.match(lines[header])
    assert match is not None
    total = int(match.group("total"))
    items_end = header + 1
    while items_end < len(lines) and lines[items_end].startswith("  - "):
        items_end += 1
    while _size("\n".join(lines)) > cap and items_end - header - 1 > _MIN_TODO:
        del lines[items_end - 1]
        items_end -= 1
        lines[header] = f"- Open TODO ({items_end - header - 1} shown of {total}):"
    return "\n".join(lines)


def _drop_brief_summary(text: str) -> str:
    return "\n".join(line for line in text.split("\n") if not line.startswith("- Summary: "))


def _fit(text: str, cap: int, target: Any, lane: str) -> str:
    """Least important content goes first: Open TODO tail, then the brief's Summary; a blind cut is the last resort."""
    if _size(text) <= cap:
        return text
    text = _trim_open_todo(text, cap)
    if _size(text) <= cap:
        return text
    text = _drop_brief_summary(text)
    if _size(text) <= cap:
        return text
    return _cut(text, cap, _TRUNCATED_NOTE.format(cap=cap, target=target, lane=lane))


def _cut(text: str, cap: int, note: str) -> str:
    """Last resort: cut at a line boundary so the text plus `note` fits the cap."""
    note += "\n"
    budget = cap - len(note.encode("utf-8"))
    cut = text.encode("utf-8")[:max(budget, 0)].decode("utf-8", errors="ignore")
    cut = cut.rsplit("\n", 1)[0] if "\n" in cut else cut
    return cut.rstrip() + "\n" + note


def mode_budget(mode: str) -> int:
    return MODE_TOKEN_BUDGETS.get(mode.upper(), MODE_TOKEN_BUDGETS.get("NORMAL", 15000))

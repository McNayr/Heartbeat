from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .checkpoint import DEFAULT_LANES_DIR, LaneEntry, list_lanes, read_recite, slugify_lane
from .failures import recent_failures

CANONICAL_OPEN_FIRST = [
    "MISSION_BOARD.md",
    "PROJECTS.md",
    "projects/hermes-bag.md",
]

# Upper bound on resume candidates in one packet. Keep this above the size of
# the active portfolio: a cap below it silently hides real projects (30 dropped
# the last-ranked brief when the registry reached 31 on 2026-11-19).
MAX_PROJECTS = 100

# Files under projects/ that are indexes or backlogs, not project briefs.
NON_BRIEF_STEMS = {"project_index", "index", "readme"}

READ_CEILINGS = {
    "SAFE_HANDOFF": "status + checkpoint + focused packet + one targeted window only",
    "CONSERVE": "status + checkpoint + focused packet + selected brief",
    "CAUTION": "status + checkpoint + focused packet + selected brief; root docs only if needed",
    "NORMAL": "packet-first; expand only the selected lane",
}


def _slug_from_path(path: Path) -> str:
    return path.stem.lower().replace(" ", "-")


def _read(path: Path, limit_chars: int = 20000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:limit_chars]
    except FileNotFoundError:
        return ""


def _section(text: str, heading: str, max_chars: int = 500) -> str:
    pattern = re.compile(
        rf"^##\s+{re.escape(heading)}\s*$\n(?P<body>.*?)(?=^##\s+|\Z)",
        re.IGNORECASE | re.MULTILINE | re.DOTALL,
    )
    match = pattern.search(text)
    if not match:
        return ""
    body = re.sub(r"\n{3,}", "\n\n", match.group("body").strip())
    return body[:max_chars].strip()


def _first_heading(text: str) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return ""


def _is_brief(path: Path) -> bool:
    stem = path.stem
    return not stem.startswith(("_", ".")) and stem.lower() not in NON_BRIEF_STEMS


def _registry_order(root: Path) -> list[str]:
    """Brief filenames in the order PROJECTS.md first links them (priority order)."""
    text = _read(root / "PROJECTS.md")
    order: list[str] = []
    for match in re.finditer(r"projects/([^)\s`]+?\.md)", text):
        name = match.group(1)
        if name not in order:
            order.append(name)
    return order


def _ordered_briefs(root: Path, projects_dir: Path) -> list[Path]:
    briefs = [p for p in sorted(projects_dir.glob("*.md")) if _is_brief(p)]
    rank = {name: i for i, name in enumerate(_registry_order(root))}
    return sorted(briefs, key=lambda p: (rank.get(p.name, len(rank)), p.name.lower()))


# Briefs written by different runtimes use different heading names for the
# same field. Accept the variants seen in real briefs, first match wins.
MISSION_HEADINGS = ("Mission", "Brief")
STATE_HEADINGS = ("Current Summary", "Current State", "Current Situation")
RESUME_HEADINGS = (
    "Resume From",
    "Best Resume Path",
    "Resume Path",
    "Resume Cue",
    "Where To Work",
    "Current Source Of Truth",
)
NEXT_HEADINGS = (
    "Next Moves",
    "Current Likely Next Moves",
    "Current Likely Next Move",
    "Next Action",
    "Next",
    "Best Next Improvement",
)


def _first_section(text: str, headings: tuple[str, ...], max_chars: int) -> str:
    for heading in headings:
        body = _section(text, heading, max_chars)
        if body:
            return body
    return ""


def _inline_field(text: str, label: str, max_chars: int) -> str:
    """Value of a `**Label:** value` line, as used by the brief template."""
    match = re.search(rf"^\*\*{re.escape(label)}:\*\*\s*(.+)$", text, re.IGNORECASE | re.MULTILINE)
    return match.group(1).strip()[:max_chars] if match else ""


def _extract_project(path: Path) -> dict[str, Any]:
    text = _read(path)
    title = _first_heading(text) or path.stem
    name = title
    if name.lower().endswith(" brief"):
        name = name[:-6]
    current_summary = _section(text, "Current Summary", 700)
    current_state = current_summary or _first_section(text, STATE_HEADINGS[1:], 500)
    return {
        "name": _slug_from_path(path),
        "title": title,
        "display_name": name,
        "source_file": str(path),
        "mission": _first_section(text, MISSION_HEADINGS, 350) or _inline_field(text, "Mission", 350),
        "current_summary": current_summary,
        "current_state": current_state,
        "resume_from": _first_section(text, RESUME_HEADINGS, 500),
        "next_moves": _first_section(text, NEXT_HEADINGS, 500),
    }


def build_startup_packet(
    workspace: str | Path,
    project: str | None = None,
    mode: str | None = None,
    budget: bool = False,
    checkpoints: str | Path | None = None,
    lane: str | None = None,
) -> dict[str, Any]:
    root = Path(workspace).expanduser().resolve()
    mission_board = root / "MISSION_BOARD.md"
    projects_dir = root / "projects"
    project_files = _ordered_briefs(root, projects_dir) if projects_dir.exists() else []
    projects = [_extract_project(path) for path in project_files]

    if project:
        needle = project.lower().replace(" ", "-")
        projects = [p for p in projects if needle in p["name"] or needle in p["display_name"].lower().replace(" ", "-")]

    open_first = [rel for rel in CANONICAL_OPEN_FIRST if (root / rel).exists()]
    if project and projects:
        rel = str(Path(projects[0]["source_file"]).relative_to(root))
        if rel not in open_first:
            open_first.append(rel)

    normalized_mode = mode.upper() if mode else None
    packet = {
        "kind": "hermes_bag_context_packet",
        "workspace": str(root),
        "mode": normalized_mode,
        "read_ceiling": READ_CEILINGS.get(normalized_mode or "", "packet-first; open root docs only when compact evidence conflicts"),
        "mission_board_excerpt": _read(mission_board, 1500),
        "projects": projects[:MAX_PROJECTS],
        "open_first": open_first,
        "why_files": [
            "Open-first files are registry/policy pointers used to choose a lane, not a request to reread the whole workspace.",
            "Focused project packets should open the selected brief before selected project docs.",
        ],
        "notes": [
            "Use this packet first to avoid rereading all Heartbeat docs.",
            "Open source files only when detail is needed; Heartbeat files remain source of truth.",
        ],
        "recite": lane_recite(checkpoints, str(lane or project)) if (lane or project) else None,
        "failures": lane_failures(checkpoints, str(lane or project)) if (lane or project) else [],
    }
    if budget:
        packet["budget"] = compute_budget(packet, root)
    return packet


# Lane checkpoints live beside this package by default (`<repo>/checkpoints/`),
# where `checkpoint --lane` writes them; `packet --checkpoints DIR` overrides.
DEFAULT_CHECKPOINTS_DIR = Path(__file__).resolve().parents[1] / DEFAULT_LANES_DIR


def lane_recite(checkpoints: str | Path | None, lane: str) -> dict[str, Any] | None:
    """The selected lane's `## Recite` block (or None when that lane has no checkpoint)."""
    try:
        slug = slugify_lane(lane)
    except ValueError:
        return None
    lanes_dir = Path(checkpoints).expanduser() if checkpoints else DEFAULT_CHECKPOINTS_DIR
    return read_recite(lanes_dir / f"{slug}.md")


RECENT_FAILURES = 5


def lane_failures(checkpoints: str | Path | None, lane: str, limit: int = RECENT_FAILURES) -> list[dict[str, Any]]:
    """Recent entries from the failure ledger that lives beside the lane checkpoints (`<target>/docs/FAILURES.md`)."""
    try:
        slug = slugify_lane(lane)
    except ValueError:
        return []
    lanes_dir = Path(checkpoints).expanduser() if checkpoints else DEFAULT_CHECKPOINTS_DIR
    return recent_failures(lanes_dir.parent, lane=slug, limit=limit)


# Token budget for the startup read set per mode (Improvement Plan 2026-11, M1/M3:
# <= 15K tokens until the next action is clear for a lane, <= 8K for a portfolio
# open; the scarce modes tighten further). Estimate: 1 token per 4 bytes.
MODE_TOKEN_BUDGETS = {"SAFE_HANDOFF": 4000, "CONSERVE": 8000, "CAUTION": 12000, "NORMAL": 15000}
BYTES_PER_TOKEN = 4


def estimate_tokens(size_bytes: int) -> int:
    return -(-int(size_bytes) // BYTES_PER_TOKEN)


def compute_budget(packet: dict[str, Any], root: Path) -> dict[str, Any]:
    """Estimated tokens of the packet body plus its open-first files versus the mode budget."""
    files = []
    for rel in packet.get("open_first", []):
        path = root / rel
        size = path.stat().st_size if path.exists() else 0
        files.append({"path": rel, "bytes": size, "tokens": estimate_tokens(size)})
    body = packet_to_markdown({key: value for key, value in packet.items() if key != "budget"})
    packet_tokens = estimate_tokens(len(body.encode("utf-8")))
    mode = packet.get("mode") or "NORMAL"
    limit = MODE_TOKEN_BUDGETS.get(mode, MODE_TOKEN_BUDGETS["NORMAL"])
    total = packet_tokens + sum(row["tokens"] for row in files)
    return {
        "mode": mode,
        "limit": limit,
        "files": files,
        "packet_tokens": packet_tokens,
        "total_tokens": total,
        "over_budget": total > limit,
    }


# Markdown view caps per field; the JSON packet keeps the full extracted text.
MARKDOWN_FIELD_LIMITS = {"Mission": 180, "Summary": 300, "State": 300, "Resume": 220, "Next": 260}


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:/-")
    return cut + " …"


def _compact_block(label: str, value: str) -> list[str]:
    if not value:
        return []
    flat = " / ".join(line.strip() for line in value.splitlines() if line.strip())
    return [f"  - {label}: {_clip(flat, MARKDOWN_FIELD_LIMITS.get(label, 300))}"]


VOLATILE_MARKER = "## Mode"  # Phase 3h: everything from here down may change between renders; everything above is cache-stable


def packet_to_markdown(packet: dict[str, Any], *, projects_block: list[str] | None = None) -> str:
    """Packet markdown; `projects_block` replaces the per-project Resume candidates (see packet_to_compact_markdown)."""
    lines = [
        "# Hermes bag Context Packet",
        "",
        f"Workspace: `{packet['workspace']}`",
        "",
        "## Open first",
    ]
    lines.extend(f"- `{item}`" for item in packet.get("open_first", []))
    if packet.get("why_files"):
        lines.extend(["", "## Why these files"])
        lines.extend(f"- {item}" for item in packet.get("why_files", []))
    if projects_block is not None:
        lines.extend(projects_block)
    else:
        lines.extend(["", "## Resume candidates"])
        for project in packet.get("projects", []):
            lines.append(f"- {project['display_name']} (`{project['source_file']}`)")
            for label, key in [
                ("Mission", "mission"),
                ("Summary", "current_summary"),
                ("State", "current_state"),
                ("Resume", "resume_from"),
                ("Next", "next_moves"),
            ]:
                if key == "current_state" and project.get("current_summary"):
                    continue
                lines.extend(_compact_block(label, project.get(key, "")))
    lines.extend(["", "## Operating notes"])
    lines.extend(f"- {note}" for note in packet.get("notes", []))
    # Volatile tail (3h): mode/read ceiling, budget, failures, recite — in rising order of importance, Recite last.
    lines.extend(["", VOLATILE_MARKER, f"- {packet.get('mode') or 'packet-first'} — {packet.get('read_ceiling', '')}"])
    budget = packet.get("budget")
    if budget:
        lines.extend(["", "## Budget"])
        verdict = (
            f"WARNING: over budget — {budget['total_tokens']} est. tokens > {budget['limit']} for {budget['mode']}; open the brief only, skip the rest"
            if budget["over_budget"]
            else f"within budget — {budget['total_tokens']} est. tokens of {budget['limit']} for {budget['mode']}"
        )
        lines.append(f"- {verdict}")
        lines.append(f"- packet body: {budget['packet_tokens']} tokens")
        lines.extend(f"- `{row['path']}`: {row['tokens']} tokens ({row['bytes']} bytes)" for row in budget["files"])
    recite = packet.get("recite")
    failures = packet.get("failures") or []
    if failures and recite:
        lines.extend(["", f"## Recent failures (lane `{recite['lane']}`)", ""])
        for entry in failures:
            count = f" (x{entry['count']})" if entry.get("count", 1) > 1 else ""
            lines.append(f"- `{entry['when']}` {entry['message']}{count} — do not retry blind")
    if recite:
        lines.extend(["", f"## Recite (lane `{recite['lane']}`)", ""])
        lines.extend(f"STALE: `{path}` changed after this checkpoint" for path in recite.get("stale", []))
        if recite.get("stale"):
            lines.append("")
        lines.append(recite["text"])
    return "\n".join(lines).strip() + "\n"


# Portfolio view (startup-speed lane, 2026-11-09): one line per active project —
# the top N of PROJECTS.md `## Priority Order` plus every project with a lane
# checkpoint from the last RECENT_LANE_DAYS — then the remaining names only.
DEFAULT_TOP = 6
RECENT_LANE_DAYS = 7


@dataclass(frozen=True)
class PortfolioView:
    active: list[str]
    other_lanes: list[str]
    also: list[str]

    @property
    def also_line(self) -> str:
        return f"Also registered ({len(self.also)}): {', '.join(self.also)}" if self.also else ""


def _priority_ranks(root: Path) -> dict[str, int]:
    """Brief filename -> 1-based position in the numbered list under PROJECTS.md `## Priority Order`."""
    ranks: dict[str, int] = {}
    for line in _section(_read(root / "PROJECTS.md"), "Priority Order", 20000).splitlines():
        match = re.match(r"\s*\d+[.)]\s.*?projects/([^)\s`]+?\.md)", line)
        if match and match.group(1) not in ranks:
            ranks[match.group(1)] = len(ranks) + 1
    return ranks


def portfolio_lanes(lanes_dir: str | Path | None) -> list[LaneEntry]:
    """Lane checkpoints in `lanes_dir` (default: this repo's checkpoints/), newest first."""
    path = Path(lanes_dir).expanduser() if lanes_dir else DEFAULT_CHECKPOINTS_DIR
    return list_lanes(path.parent, path.name)


def _project_slugs(project: dict[str, Any]) -> set[str]:
    """Lane slugs that name this project: the brief filename stem and the display name, slugified."""
    slugs = {project["name"].lower()}
    for value in (Path(project["source_file"]).stem, project["display_name"]):
        try:
            slugs.add(slugify_lane(value))
        except ValueError:
            pass
    return slugs


def _match_lanes(projects: list[dict[str, Any]], lanes: list[LaneEntry]) -> tuple[list[LaneEntry | None], list[LaneEntry]]:
    """Newest matching lane per project (lanes arrive newest first), plus the lanes that match no project."""
    slugs = [_project_slugs(project) for project in projects]
    matched: list[LaneEntry | None] = [None] * len(projects)
    orphans: list[LaneEntry] = []
    for lane in lanes:
        index = next((i for i, names in enumerate(slugs) if lane.lane.lower() in names), None)
        if index is None:
            orphans.append(lane)
        elif matched[index] is None:
            matched[index] = lane
    return matched, orphans


def _utc(stamp: str) -> datetime | None:
    try:
        when = datetime.fromisoformat(stamp.strip())
    except ValueError:
        return None
    return when.astimezone(timezone.utc) if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _is_recent(lane: LaneEntry, now: datetime) -> bool:
    when = _utc(lane.created_at)
    return when is not None and now - when <= timedelta(days=RECENT_LANE_DAYS)


_LANE_NEXT_CHARS = 200
_OTHER_NEXT_CHARS = 160
_STATE_CHARS = 140
_MOVE_CHARS = 140
_LIST_MARKER_RE = re.compile(r"^(?:[-*+]|\d+[.)])\s+")
_LEADING_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[ T]\d{1,2}:\d{2}(?::\d{2})?)?(?:\s*[A-Z]{2,5})?\s*:\s+")


def _clip_to(text: str, limit: int) -> str:
    """Whitespace-flattened text in at most `limit` chars, cut at a word boundary with ` …` when longer."""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else _clip(flat, limit - 2)


def _plain(line: str) -> str:
    """A brief line without its list marker, bold markers or a leading `2026-11-09 07:54 EST:` date."""
    text = _LIST_MARKER_RE.sub("", line.strip()).replace("**", "").strip()
    return _LEADING_DATE_RE.sub("", text)


def _brief_text(text: str) -> str:
    lines = (_plain(line) for line in text.splitlines())
    return " ".join(line for line in lines if line and not line.lower().startswith("last reviewed:"))


def _first_move(text: str) -> str:
    """First item (or first paragraph) of a Next Moves body, wrapped continuation lines included."""
    move: list[str] = []
    for line in text.splitlines():
        if move and (not line.strip() or _LIST_MARKER_RE.match(line)):
            break
        if line.strip():
            move.append(line)
    return _brief_text("\n".join(move))


def _lane_stamp(lane: LaneEntry) -> str:
    when = _utc(lane.created_at)
    return when.strftime("%m-%d %H:%MZ") if when else lane.created_at


def _project_line(number: int, project: dict[str, Any], lane: LaneEntry | None) -> str:
    line = f"{number}. {project['display_name']}"
    if lane is not None:
        line += f" [lane {lane.lane}, {_lane_stamp(lane)}]"
        next_step = _clip_to(lane.next_step, _LANE_NEXT_CHARS)
        return line + (f" — next: {next_step}" if next_step else "")
    state = _clip_to(_brief_text(project.get("current_state") or ""), _STATE_CHARS)
    move = _clip_to(_first_move(project.get("next_moves") or ""), _MOVE_CHARS)
    if state:
        line += f" — {state}"
    if move:
        line += f" → next: {move}" if state else f" — next: {move}"
    return line


def _other_lane_line(lane: LaneEntry) -> str:
    next_step = _clip_to(lane.next_step, _OTHER_NEXT_CHARS)
    return f"- `{lane.lane}` ({_lane_stamp(lane)})" + (f" — next: {next_step}" if next_step else "")


def portfolio_view(packet: dict[str, Any], lanes: list[LaneEntry], *, top: int = DEFAULT_TOP, now: datetime | None = None) -> PortfolioView:
    """Ranked projects in priority order, then the unranked rest in PROJECTS.md order; numbers continue past the ranks."""
    now = now or datetime.now(timezone.utc)
    now = now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
    ranks = _priority_ranks(Path(packet["workspace"]))
    projects = packet.get("projects", [])
    brief = lambda project: Path(project["source_file"]).name  # noqa: E731
    ranked = sorted((p for p in projects if brief(p) in ranks), key=lambda p: ranks[brief(p)])
    rest = [p for p in projects if brief(p) not in ranks]
    numbered = [(ranks[brief(p)], p) for p in ranked] + [(len(ranks) + i, p) for i, p in enumerate(rest, 1)]
    matched, orphans = _match_lanes([p for _, p in numbered], lanes)
    active: list[str] = []
    also: list[str] = []
    for (number, project), lane in zip(numbered, matched):
        if (brief(project) in ranks and number <= top) or (lane is not None and _is_recent(lane, now)):
            active.append(_project_line(number, project, lane))
        else:
            also.append(project["display_name"])
    other_lanes = [_other_lane_line(lane) for lane in orphans if not lane.active_task.startswith("Superseded")]
    return PortfolioView(active=active, other_lanes=other_lanes, also=also)


def portfolio_lines(view: PortfolioView, *, other_lanes: bool = True) -> list[str]:
    """`## Active`, `## Other lanes` (when any, and wanted), then the `Also registered` line."""
    lines = ["", "## Active", *view.active]
    if other_lanes and view.other_lanes:
        lines.extend(["", "## Other lanes", *view.other_lanes])
    if view.also:
        lines.extend(["", view.also_line])
    return lines


def packet_to_compact_markdown(
    packet: dict[str, Any],
    lanes: list[LaneEntry] | None = None,
    *,
    top: int = DEFAULT_TOP,
    now: datetime | None = None,
) -> str:
    """Portfolio packet markdown with the portfolio prime's `## Active` lines and `Also registered` line
    instead of one block per project; a Budget section then counts this compact body, not the full one."""
    block = portfolio_lines(portfolio_view(packet, lanes or [], top=top, now=now), other_lanes=False)
    budget = packet.get("budget")
    if budget:
        body = packet_to_markdown({key: value for key, value in packet.items() if key != "budget"}, projects_block=block)
        packet_tokens = estimate_tokens(len(body.encode("utf-8")))
        total = packet_tokens + sum(row["tokens"] for row in budget["files"])
        packet = {**packet, "budget": {**budget, "packet_tokens": packet_tokens, "total_tokens": total, "over_budget": total > budget["limit"]}}
    return packet_to_markdown(packet, projects_block=block)

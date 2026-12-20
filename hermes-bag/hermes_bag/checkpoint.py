from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Any, Iterable

DEFAULT_CHECKPOINT_NAME = "SESSION_CONTEXT_CHECKPOINT.md"
DEFAULT_LANES_DIR = "checkpoints"
DEFAULT_LANE = "default"
INDEX_FIELD_CHARS = 220
# Recitation (Improvement Plan 2026-11, 3c): the last block of a checkpoint restates
# the task, the exact next step and the open TODO so the freshest text an agent
# reads is the goal, not history. Kept small on purpose.
RECITE_MAX_TODO = 10
RECITE_LINE_CHARS = 140
TODO_CANDIDATES = ("docs/TODO.md", "TODO.md")

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_OPEN_TODO_RE = re.compile(r"^\s*- \[ \]\s+(?P<text>.+?)\s*$")


def _list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, Iterable):
        return [str(item).strip() for item in value if str(item).strip()]
    return [str(value).strip()]


def slugify_lane(name: str) -> str:
    """Normalize a lane name to a file-safe slug (`Heartbeat Console` -> `heartbeat-console`)."""
    slug = _SLUG_RE.sub("-", str(name).strip().lower()).strip("-")
    if not slug:
        raise ValueError(f"lane name must contain at least one letter or digit: {name!r}")
    return slug


@dataclass
class Checkpoint:
    active_task: str = ""
    completed: list[str] = field(default_factory=list)
    modified_files: list[str] = field(default_factory=list)
    verification: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    next_files: list[str] = field(default_factory=list)
    next_step: str = ""
    created_at: str = ""
    lane: str = ""
    open_todo: list[str] = field(default_factory=list)
    open_todo_total: int = 0

    @classmethod
    def from_mapping(cls, data: dict[str, Any]) -> "Checkpoint":
        return cls(
            active_task=str(data.get("active_task", "")).strip(),
            completed=_list(data.get("completed")),
            modified_files=_list(data.get("modified_files")),
            verification=_list(data.get("verification")),
            blockers=_list(data.get("blockers")),
            next_files=_list(data.get("next_files")),
            next_step=str(data.get("next_step", "")).strip(),
            created_at=str(data.get("created_at", "")).strip(),
            lane=str(data.get("lane", "")).strip(),
        )


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _now_section(text: str) -> str:
    """Body of the first `## Now...` section, or the whole text when there is none."""
    match = re.search(r"^## Now\b.*?$\n(?P<body>.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    return match.group("body") if match else text


def open_todo_lines(target_dir: str | Path, limit: int = RECITE_MAX_TODO) -> list[str]:
    """Unchecked `- [ ]` lines from the target's TODO `## Now` section, clipped, at most `limit`."""
    return _open_todo(target_dir)[0][:limit]


def _open_todo(target_dir: str | Path) -> tuple[list[str], int]:
    root = Path(target_dir).expanduser().resolve()
    for rel in TODO_CANDIDATES:
        path = root / rel
        if path.is_file():
            body = _now_section(path.read_text(encoding="utf-8", errors="replace"))
            items = [_clip(match.group("text"), RECITE_LINE_CHARS) for match in map(_OPEN_TODO_RE.match, body.splitlines()) if match]
            return items, len(items)
    return [], 0


def _recite(checkpoint: Checkpoint) -> list[str]:
    lines = [
        "## Recite",
        "",
        f"- Task: {checkpoint.active_task or 'None'}",
        f"- Next: {checkpoint.next_step or 'None'}",
    ]
    if checkpoint.open_todo:
        shown = checkpoint.open_todo[:RECITE_MAX_TODO]
        total = max(checkpoint.open_todo_total, len(shown))
        lines.append(f"- Open TODO ({len(shown)} shown of {total}):")
        lines.extend(f"  - {item}" for item in shown)
    lines.append("")
    return lines


def _section(title: str, items: list[str], empty: str = "None") -> list[str]:
    lines = [f"## {title}", ""]
    if items:
        lines.extend(f"- {item}" for item in items)
    else:
        lines.append(empty)
    lines.append("")
    return lines


def render_checkpoint(checkpoint: Checkpoint) -> str:
    created_at = checkpoint.created_at or _now()
    lines = [
        "# Session Context Checkpoint",
        "",
        f"Created: `{created_at}`",
    ]
    if checkpoint.lane:
        lines.append(f"Lane: `{checkpoint.lane}`")
    lines.extend([
        "",
        "Purpose: compact file-backed handoff for Hermes when chat context compression is risky or has failed. Treat this as a pointer to durable source files, not a replacement for project docs.",
        "",
        "## Active Task",
        "",
        checkpoint.active_task or "None",
        "",
    ])
    lines.extend(_section("Completed", checkpoint.completed))
    lines.extend(_section("Modified Files", checkpoint.modified_files))
    lines.extend(_section("Verification", checkpoint.verification))
    lines.extend(_section("Blockers", checkpoint.blockers))
    lines.extend(_section("Next Files To Open", checkpoint.next_files))
    lines.extend([
        "## Next Step",
        "",
        checkpoint.next_step or "None",
        "",
        "## Resume Rule",
        "",
        "Open the files above first, then continue from the next step. Do not infer project truth from this checkpoint if source docs disagree.",
        "",
    ])
    lines.extend(_recite(checkpoint))
    return "\n".join(lines)


@dataclass(frozen=True)
class LaneEntry:
    """One row of the lane index, parsed back from a lane checkpoint file."""

    lane: str
    path: Path
    created_at: str
    active_task: str
    next_step: str


def _first_paragraph_after(lines: list[str], heading: str) -> str:
    for index, line in enumerate(lines):
        if line.strip() == heading:
            for candidate in lines[index + 1:]:
                text = candidate.strip()
                if text.startswith("## "):
                    break
                if text:
                    return text
            break
    return ""


def read_lane_entry(path: Path) -> LaneEntry:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    created = ""
    lane = ""
    for line in lines[:8]:
        if line.startswith("Created: `"):
            created = line[len("Created: `"):].rstrip("`")
        elif line.startswith("Lane: `"):
            lane = line[len("Lane: `"):].rstrip("`")
    if not created:
        created = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return LaneEntry(
        lane=lane or path.stem,
        path=path,
        created_at=created,
        active_task=_first_paragraph_after(lines, "## Active Task"),
        next_step=_first_paragraph_after(lines, "## Next Step"),
    )


def list_lanes(target_dir: str | Path, lanes_dir: str = DEFAULT_LANES_DIR) -> list[LaneEntry]:
    """Lane checkpoints under `<target>/<lanes_dir>/*.md`, newest first (ISO timestamps sort lexically)."""
    lanes_path = Path(target_dir).expanduser().resolve() / lanes_dir
    if not lanes_path.is_dir():
        return []
    entries = [read_lane_entry(path) for path in sorted(lanes_path.glob("*.md"))]
    return sorted(entries, key=lambda entry: (entry.created_at, entry.lane), reverse=True)


def _clip(text: str, limit: int = INDEX_FIELD_CHARS) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text or "None"
    return text[: limit - 1].rstrip() + "…"


def render_lane_index(entries: list[LaneEntry], lanes_dir: str = DEFAULT_LANES_DIR) -> str:
    """Deterministic index of lanes; no volatile header so the prefix stays stable for caches."""
    lines = [
        "# Session Context Checkpoint",
        "",
        f"Purpose: lane index for concurrent Hermes sessions. Each lane keeps its own full handoff under `{lanes_dir}/<lane>.md`, and a `checkpoint` from one lane never overwrites another. Open only the lane you are resuming; it points at durable source files.",
        "",
        "## Lanes (newest first)",
        "",
    ]
    if not entries:
        lines.append("None")
        lines.append("")
    for entry in entries:
        lines.append(f"- `{entry.lane}` — created `{entry.created_at}` — `{lanes_dir}/{entry.path.name}`")
        lines.append(f"  - Active task: {_clip(entry.active_task)}")
        lines.append(f"  - Next step: {_clip(entry.next_step)}")
    lines.extend([
        "",
        "## Resume Rule",
        "",
        "Open the named lane file first, then the files it lists, then continue from its next step. Do not infer project truth from a checkpoint if source docs disagree.",
        "",
    ])
    return "\n".join(lines)


def write_lane_index(target_dir: str | Path, filename: str = DEFAULT_CHECKPOINT_NAME, lanes_dir: str = DEFAULT_LANES_DIR) -> Path:
    target = Path(target_dir).expanduser().resolve()
    out = target / filename
    out.write_text(render_lane_index(list_lanes(target, lanes_dir), lanes_dir), encoding="utf-8")
    return out


def write_checkpoint(
    target_dir: str | Path,
    checkpoint: Checkpoint,
    filename: str = DEFAULT_CHECKPOINT_NAME,
    lane: str | None = None,
    lanes_dir: str = DEFAULT_LANES_DIR,
) -> Path:
    """Write a checkpoint.

    Without `lane` and without any existing lane files this writes the single
    `<target>/<filename>` as before. With `lane` (or once any lane exists) the
    full checkpoint goes to `<target>/<lanes_dir>/<slug>.md` and `<filename>`
    is regenerated as an index of all lanes, so concurrent sessions cannot
    overwrite each other's handoff. Lane-less writers land in the `default`
    lane in that mode. Returns the file holding the full checkpoint.
    """
    target = Path(target_dir).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    if not checkpoint.open_todo:
        checkpoint.open_todo, checkpoint.open_todo_total = _open_todo(target)
    lanes_path = target / lanes_dir
    if lane is None and not (lanes_path.is_dir() and any(lanes_path.glob("*.md"))):
        out = target / filename
        out.write_text(render_checkpoint(checkpoint), encoding="utf-8")
        return out
    slug = slugify_lane(lane if lane is not None else DEFAULT_LANE)
    checkpoint.lane = slug
    lanes_path.mkdir(parents=True, exist_ok=True)
    out = lanes_path / f"{slug}.md"
    out.write_text(render_checkpoint(checkpoint), encoding="utf-8")
    write_lane_index(target, filename=filename, lanes_dir=lanes_dir)
    return out


_ABS_PATH_RE = re.compile(r"(?<![\w./-])(/[\w./@+-]+)")
POINTER_HEADINGS = ("## Modified Files", "## Next Files To Open")


def _section_body(lines: list[str], heading: str) -> list[str]:
    body: list[str] = []
    capture = False
    for line in lines:
        if line.startswith("## "):
            if capture:
                break
            capture = line.strip() == heading
            continue
        if capture:
            body.append(line)
    return body


def read_recite(path: str | Path) -> dict[str, Any] | None:
    """The `## Recite` block of a lane checkpoint plus the pointed files that changed after it.

    Staleness is judged against the absolute paths the checkpoint itself lists
    under Modified Files / Next Files To Open: if any of them is newer than the
    checkpoint, the recited task may be behind the docs.
    """
    lane_file = Path(path).expanduser()
    if not lane_file.is_file():
        return None
    text = lane_file.read_text(encoding="utf-8", errors="replace")
    if "\n## Recite\n" not in text:
        return None
    lines = text.splitlines()
    recite_body = text.split("\n## Recite\n", 1)[1].strip("\n")
    checkpoint_mtime = lane_file.stat().st_mtime
    pointers: list[str] = []
    for heading in POINTER_HEADINGS:
        for line in _section_body(lines, heading):
            for candidate in _ABS_PATH_RE.findall(line):
                if candidate not in pointers:
                    pointers.append(candidate)
    stale = [p for p in pointers if Path(p).is_file() and Path(p).stat().st_mtime > checkpoint_mtime]
    entry = read_lane_entry(lane_file)
    return {
        "lane": entry.lane,
        "path": str(lane_file),
        "created_at": entry.created_at,
        "text": recite_body,
        "stale": stale,
    }

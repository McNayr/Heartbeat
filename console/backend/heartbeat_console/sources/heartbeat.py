"""Heartbeat portfolio source.

Reads the Heartbeat workspace read-only:

* ``python -m hermes_bag.cli packet --format json`` (run from the hermes-bag checkout)
  for the per-project mission/state/resume/next text — with an internal brief parser
  as fallback when hermes-bag is unavailable;
* ``PROJECTS.md`` for priority order / unranked / paused and registry homes;
* ``AUTONOMY.md`` for certified autonomy levels (``all others`` row = default);
* each brief in ``projects/*.md`` for ``**Root:**``, ``**Last Heartbeat Review:**`` and
  the ``Do Not Assume`` section;
* the handoff pack in each project home (README / CURRENT_STATE|RESUME / SESSION_SAVE /
  TODO / CHRONOLOGY at the root or under ``docs/``, ``todo/``, ``chronology/``);
* ``git -C <home>`` with a short timeout (a failed command reads as null, never as clean or empty).
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .. import util

DEFAULT_MODE = "NORMAL"
NON_BRIEF_STEMS = {"project_index", "index", "readme"}
CANONICAL_OPEN_FIRST = ["MISSION_BOARD.md", "PROJECTS.md"]
CHRONOLOGY_TAIL_LINES = 60
GIT_TIMEOUT = 4.0
HERMES_BAG_TIMEOUT = 30.0

# Heading variants seen in real briefs (mirrors hermes_bag.context_packet).
MISSION_HEADINGS = ("Mission", "Brief")
STATE_HEADINGS = ("Current Summary", "Current State", "Current Situation")
RESUME_HEADINGS = ("Resume From", "Best Resume Path", "Resume Path", "Resume Cue", "Where To Work", "Current Source Of Truth")
NEXT_HEADINGS = ("Next Moves", "Current Likely Next Moves", "Current Likely Next Move", "Next Action", "Next", "Best Next Improvement")
DO_NOT_ASSUME_HEADINGS = ("Do Not Assume", "Don't Assume", "Do-Not-Assume")

HANDOFF_FILES: dict[str, tuple[str, ...]] = {
    "readme": ("README.md",),
    "current_state": ("CURRENT_STATE.md", "RESUME.md"),
    "session_save": ("SESSION_SAVE.md",),
    "todo": ("TODO.md",),
    "chronology": ("CHRONOLOGY.md",),
}
HANDOFF_DIRS = ("", "docs", "todo", "chronology")


# --------------------------------------------------------------------------- helpers
def slugify(name: str) -> str:
    """Lowercase kebab-case of a brief filename (extension dropped)."""
    stem = name[:-3] if name.lower().endswith(".md") else name
    stem = stem.strip().lower()
    stem = re.sub(r"[\s_]+", "-", stem)
    stem = re.sub(r"[^a-z0-9-]+", "-", stem)
    stem = re.sub(r"-{2,}", "-", stem).strip("-")
    return stem


def _section(text: str, heading: str) -> str:
    pattern = re.compile(
        rf"^##\s+{re.escape(heading)}\s*$\n(?P<body>.*?)(?=^##\s+|\Z)",
        re.IGNORECASE | re.MULTILINE | re.DOTALL,
    )
    match = pattern.search(text)
    if not match:
        return ""
    return re.sub(r"\n{3,}", "\n\n", match.group("body").strip())


def _first_section(text: str, headings: tuple[str, ...]) -> str:
    for heading in headings:
        body = _section(text, heading)
        if body:
            return body
    return ""


def _inline_field(text: str, label: str) -> str:
    match = re.search(rf"^\*\*{re.escape(label)}:\*\*\s*(.+?)\s*$", text, re.IGNORECASE | re.MULTILINE)
    return match.group(1).strip() if match else ""


def _strip_code(value: str) -> str:
    return value.strip().strip("`").strip()


_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")


def _bullets(body: str) -> list[str]:
    """Bullet/numbered items of a section body; falls back to markdown links, then non-empty lines."""
    items: list[str] = []
    for line in body.splitlines():
        m = re.match(r"^\s*(?:[-*+]|\d+[.)])\s+(.*\S)\s*$", line)
        if m:
            items.append(m.group(1).strip())
    if items:
        return [_clean_item(i) for i in items]
    links = _LINK_RE.findall(body)
    if links:
        return [_strip_code(l) for l in links]
    return [_clean_item(l) for l in body.splitlines() if l.strip()]


def _clean_item(item: str) -> str:
    item = _LINK_RE.sub(lambda m: m.group(1), item)  # [text](url) -> text
    item = re.sub(r"^\[[ xX]\]\s*", "", item)  # checkbox
    item = re.sub(r"`([^`]*)`", r"\1", item)  # inline code spans -> plain text
    return re.sub(r"\s+", " ", item).strip()


# --------------------------------------------------------------------------- PROJECTS.md
@dataclass
class Registry:
    priority: list[str] = field(default_factory=list)  # brief filenames in rank order
    unranked: list[str] = field(default_factory=list)
    paused: list[str] = field(default_factory=list)
    homes: dict[str, str] = field(default_factory=dict)  # registry heading -> home path

    def status_of(self, filename: str) -> tuple[str, int | None]:
        if filename in self.priority:
            return "active", self.priority.index(filename) + 1
        if filename in self.paused:
            return "paused", None
        return "unranked", None


_BRIEF_LINK_RE = re.compile(r"\]\(\./projects/([^)]+?\.md)\)")


def parse_registry(text: str) -> Registry:
    reg = Registry()
    bucket = None
    in_priority_section = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("## "):
            in_priority_section = line[3:].strip().lower().startswith("priority order")
            bucket = "priority" if in_priority_section else None
            continue
        if line.startswith("### "):
            bucket = None
            continue
        if in_priority_section:
            low = line.lower()
            if low.startswith("active, not yet ranked"):
                bucket = "unranked"
                continue
            if low.startswith("paused"):
                bucket = "paused"
                continue
            m = _BRIEF_LINK_RE.search(line)
            if m and bucket:
                name = m.group(1)
                target = getattr(reg, bucket)
                if name not in target:
                    target.append(name)
    # Registry blocks: "### Name" followed by "- Home: `path`"
    current = None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("### "):
            current = line[4:].strip()
            continue
        if line.startswith("## "):
            current = None
            continue
        if current and re.match(r"^-\s*Home:", line, re.IGNORECASE):
            reg.homes[current] = _strip_code(line.split(":", 1)[1])
    return reg


# --------------------------------------------------------------------------- AUTONOMY.md
@dataclass
class AutonomyLevels:
    levels: dict[str, int] = field(default_factory=dict)  # lowercase project name -> level
    default: int | None = None

    def level_for(self, name: str) -> int | None:
        key = name.strip().lower()
        if key in self.levels:
            return self.levels[key]
        return self.default


def parse_autonomy(text: str) -> AutonomyLevels:
    out = AutonomyLevels()
    register = _section(text, "Register")
    if not register:
        return out
    for line in register.splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2 or cells[0].lower() in {"project", ""} or set(cells[0]) <= {"-", " ", ":"}:
            continue
        name = cells[0].strip("*").strip()
        m = re.match(r"^\d+", cells[1])
        if not m:
            continue
        level = int(m.group(0))
        if name.lower() == "all others":
            out.default = level
        else:
            out.levels[name.lower()] = level
    return out


# --------------------------------------------------------------------------- briefs
@dataclass
class Brief:
    title: str = ""
    display_name: str = ""
    root: str | None = None
    last_review: str | None = None
    mission: str = ""
    state: str = ""
    resume_text: str = ""
    resume_steps: list[str] = field(default_factory=list)
    next_text: str = ""
    next_moves: list[str] = field(default_factory=list)
    do_not_assume: list[str] = field(default_factory=list)


def _first_heading(text: str) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return ""


def parse_brief(text: str) -> Brief:
    title = _first_heading(text)
    display = title[:-6].strip() if title.lower().endswith(" brief") else title
    review = _inline_field(text, "Last Heartbeat Review")
    m = re.search(r"\d{4}-\d{2}-\d{2}", review)
    resume_text = _first_section(text, RESUME_HEADINGS)
    next_text = _first_section(text, NEXT_HEADINGS)
    return Brief(
        title=title,
        display_name=display,
        root=_strip_code(_inline_field(text, "Root")) or None,
        last_review=m.group(0) if m else None,
        mission=_first_section(text, MISSION_HEADINGS) or _inline_field(text, "Mission"),
        state=_section(text, "Current Summary") or _first_section(text, STATE_HEADINGS[1:]),
        resume_text=resume_text,
        resume_steps=_bullets(resume_text) if resume_text else [],
        next_text=next_text,
        next_moves=_bullets(next_text) if next_text else [],
        do_not_assume=_bullets(_first_section(text, DO_NOT_ASSUME_HEADINGS)) if _first_section(text, DO_NOT_ASSUME_HEADINGS) else [],
    )


def _is_brief(path: Path) -> bool:
    return path.suffix == ".md" and not path.stem.startswith(("_", ".")) and path.stem.lower() not in NON_BRIEF_STEMS


def ordered_briefs(workspace: Path) -> list[Path]:
    projects_dir = workspace / "projects"
    if not projects_dir.is_dir():
        return []
    reg = parse_registry(util.read_text(workspace / "PROJECTS.md") or "")
    order = reg.priority + reg.unranked + reg.paused
    rank = {name: i for i, name in enumerate(order)}
    briefs = [p for p in sorted(projects_dir.glob("*.md")) if _is_brief(p)]
    return sorted(briefs, key=lambda p: (rank.get(p.name, len(rank)), p.name.lower()))


# --------------------------------------------------------------------------- packet
def build_packet_from_briefs(workspace: Path | str) -> dict[str, Any]:
    """Fallback packet with the same shape as ``hermes_bag.cli packet --format json``."""
    root = Path(workspace)
    projects = []
    for path in ordered_briefs(root):
        text = util.read_text(path) or ""
        brief = parse_brief(text)
        projects.append(
            {
                "name": slugify(path.name),
                "title": brief.title or path.stem,
                "display_name": brief.display_name or path.stem,
                "source_file": str(path),
                "mission": brief.mission,
                "current_summary": _section(text, "Current Summary"),
                "current_state": brief.state,
                "resume_from": brief.resume_text,
                "next_moves": brief.next_text,
            }
        )
    return {
        "kind": "hermes_bag_context_packet",
        "workspace": str(root),
        "mode": None,
        "projects": projects,
        "open_first": [rel for rel in CANONICAL_OPEN_FIRST if (root / rel).exists()],
        "notes": ["Built by heartbeat_console's fallback brief parser (hermes-bag unavailable)."],
    }


def load_packet_via_hermes_bag(
    workspace: Path | str,
    hermes_bag_dir: Path | str,
    python: str | None = None,
    mode: str | None = None,
) -> dict[str, Any] | None:
    """Run ``python -m hermes_bag.cli packet --format json`` from the hermes-bag checkout."""
    bag = Path(hermes_bag_dir)
    if not (bag / "hermes_bag" / "cli.py").is_file():
        return None
    cmd = [python or sys.executable, "-m", "hermes_bag.cli", "packet", "--workspace", str(workspace), "--format", "json"]
    if mode:
        cmd += ["--mode", mode]
    out = util.run(cmd, cwd=bag, timeout=HERMES_BAG_TIMEOUT)
    if not out:
        return None
    try:
        packet = json.loads(out)
    except ValueError:
        return None
    if not isinstance(packet, dict) or not isinstance(packet.get("projects"), list):
        return None
    return packet


# --------------------------------------------------------------------------- handoff + git
def find_handoff_pack(home: Path | str | None) -> dict[str, str | None]:
    found: dict[str, str | None] = {k: None for k in HANDOFF_FILES}
    if not home:
        return found
    root = Path(home)
    if not root.is_dir():
        return found
    for key, names in HANDOFF_FILES.items():
        for sub in HANDOFF_DIRS:
            for name in names:
                candidate = root / sub / name if sub else root / name
                if candidate.is_file():
                    found[key] = str(candidate)
                    break
            if found[key]:
                break
    return found


def _git(home: Path, *args: str) -> str | None:
    out = util.run(["git", "-C", str(home), *args], timeout=GIT_TIMEOUT)
    return out.strip() if out is not None else None


def _may_be_repository(root: Path) -> bool:
    """False only when no folder from here up has a ``.git``: git's failure then means there is no repository."""
    here = root.resolve()
    for folder in (here, *here.parents):
        try:
            (folder / ".git").stat()
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            return True  # it cannot be looked at, so nobody can say
        return True
    return False


def _git_base(home: Path | str | None) -> tuple[Path | None, str, bool | None] | None:
    """(folder, branch, dirty), or None without a repository. A repository git could not open has no folder here."""
    if not home:
        return None
    root = Path(home)
    if not root.is_dir():
        return None
    inside = _git(root, "rev-parse", "--is-inside-work-tree")
    if inside is None and _may_be_repository(root):
        return None, "unknown", None
    if inside != "true":
        return None
    # rev-parse fails before the first commit, where symbolic-ref still names the branch
    branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD") or _git(root, "symbolic-ref", "--short", "-q", "HEAD") or "unknown"
    status = _git(root, "status", "--porcelain", "--untracked-files=normal")
    return root, branch, None if status is None else bool(status)


def _has_no_commit_yet(root: Path) -> bool:
    """``git log`` also fails before the first commit: true only if HEAD names a branch that has no ref at all."""
    ref = _git(root, "symbolic-ref", "-q", "HEAD")
    if not ref or _git(root, "for-each-ref", "--format=%(objectname)", ref) != "":
        return False
    path = _git(root, "rev-parse", "--git-path", ref)
    return bool(path) and not (root / path).exists()  # a broken ref has its file and is not listed


def git_info(home: Path | str | None) -> dict[str, Any] | None:
    base = _git_base(home)
    if base is None:
        return None
    root, branch, dirty = base
    last = _git(root, "log", "-1", "--format=%cI") if root else None
    return {"branch": branch, "dirty": dirty, "last_commit_at": util.normalise_iso(last) if last else None}


def _last_commits(root: Path, count: int) -> list[dict[str, str]] | None:
    """The newest commits, or None when they could not be read."""
    log = _git(root, "log", f"-{count}", "--format=%h%x1f%cI%x1f%s")
    if log is None:
        return [] if _has_no_commit_yet(root) else None
    commits = []
    for line in log.splitlines():
        parts = line.split("\x1f")
        if len(parts) == 3:
            commits.append({"hash": parts[0], "date": util.normalise_iso(parts[1]) or parts[1], "subject": parts[2]})
    return commits


def git_context(home: Path | str | None, count: int = 10) -> dict[str, Any] | None:
    base = _git_base(home)
    if base is None:
        return None
    root, branch, dirty = base
    return {"branch": branch, "dirty": dirty, "last_commits": _last_commits(root, count) if root else None}


# --------------------------------------------------------------------------- source
PacketLoader = Callable[[Path], dict[str, Any] | None]


class HeartbeatSource:
    def __init__(
        self,
        workspace: Path | str,
        packet_loader: PacketLoader | None = None,
        mode: str = DEFAULT_MODE,
    ) -> None:
        self.workspace = Path(workspace)
        self.packet_loader: PacketLoader = packet_loader or build_packet_from_briefs
        self.mode = mode

    # -- availability
    def available(self) -> bool:
        return (self.workspace / "projects").is_dir() and (self.workspace / "PROJECTS.md").is_file()

    # -- packet with fallback
    def _packet(self) -> dict[str, Any]:
        packet = None
        try:
            packet = self.packet_loader(self.workspace)
        except Exception:  # noqa: BLE001 — a broken loader must never break the API
            packet = None
        if not packet or not isinstance(packet.get("projects"), list):
            packet = build_packet_from_briefs(self.workspace)
        return packet

    # -- what could not be read
    def _read_check(self) -> tuple[bool, list[str]]:
        """(whether the project list could be read, ``"<what>: <kind of error>"`` for each thing that could not be).
        The readers below take an unreadable folder or file for an empty one, so each is tried here."""
        errors: list[str] = []

        def readable(what: str, read: Callable[[], object], optional: bool = False) -> bool:
            try:
                read()
            except OSError as exc:
                if not (optional and isinstance(exc, FileNotFoundError)):
                    errors.append(f"{what}: {util.safe_reason(exc)}")
                return False
            return True

        projects_dir = self.workspace / "projects"
        names: list[str] = []
        listed = readable("projects folder", lambda: names.extend(os.listdir(projects_dir)))
        readable("PROJECTS.md", (self.workspace / "PROJECTS.md").read_bytes)
        readable("AUTONOMY.md", (self.workspace / "AUTONOMY.md").read_bytes, optional=True)
        for name in sorted(names):
            if _is_brief(projects_dir / name):
                readable(f"projects/{name}", (projects_dir / name).read_bytes)
        return listed and self.available(), errors

    # -- projects
    def _projects(self, packet: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        if not self.available():
            return []
        packet = packet or self._packet()
        reg = parse_registry(util.read_text(self.workspace / "PROJECTS.md") or "")
        autonomy = parse_autonomy(util.read_text(self.workspace / "AUTONOMY.md") or "")
        projects: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in packet["projects"]:
            path = Path(item.get("source_file") or "")
            if not path.name:
                continue
            slug = slugify(path.name)
            if slug in seen:
                continue
            seen.add(slug)
            text = util.read_text(path)
            brief = parse_brief(text or "")
            # Without the brief the project's name is only its file's, which may miss its AUTONOMY.md row.
            level_known = text is not None and (bool(autonomy.levels) or autonomy.default is not None)
            status, priority = reg.status_of(path.name)
            name = item.get("display_name") or brief.display_name or path.stem
            home = brief.root or reg.homes.get(name) or reg.homes.get(brief.title) or None
            # The packet clips every section (hermes_bag: mission 350, state 500/700, resume/next
            # 500 chars), so text fields come from the full brief; the packet is only a fallback
            # for briefs the local parser cannot read (ordering/mode/open_first stay packet-driven).
            resume_text = brief.resume_text or item.get("resume_from") or ""
            next_text = brief.next_text or item.get("next_moves") or ""
            projects.append(
                {
                    "slug": slug,
                    "name": name,
                    "priority": priority,
                    "status": status,
                    "home": home,
                    "brief_path": str(path),
                    "mission": brief.mission or item.get("mission") or "",
                    "state_summary": brief.state or item.get("current_summary") or item.get("current_state") or "",
                    "resume_steps": _bullets(resume_text) if resume_text else [],
                    "next_moves": _bullets(next_text) if next_text else [],
                    "do_not_assume": brief.do_not_assume,
                    "last_review": brief.last_review,
                    "autonomy_level": autonomy.level_for(name) if level_known else None,
                    "git": git_info(home),
                }
            )
        return projects

    def portfolio(self) -> dict[str, Any]:
        listed, errors = self._read_check()
        packet = self._packet() if listed else {}
        return {
            "generated_at": util.now_iso(),
            "workspace": str(self.workspace),
            "mode": (packet.get("mode") or self.mode) if packet else self.mode,
            "open_first": packet.get("open_first", []) if packet else [],
            "projects": self._projects(packet) if listed else [],
            "available": listed,
            "errors": errors,
        }

    def _find(self, slug: str, projects: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
        for project in self._projects() if projects is None else projects:
            if project["slug"] == slug:
                return project
        return None

    def project(self, slug: str) -> dict[str, Any] | None:
        """``errors`` is this reading's own: it can be newer than the portfolio's."""
        _, errors = self._read_check()
        project = self._find(slug)
        if project is None:
            return None
        return {**project, "handoff": find_handoff_pack(project["home"]), "errors": errors}

    def context(self, slug: str, projects: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
        """``projects`` is a portfolio's list already read; without it every project is read."""
        project = self._find(slug, projects)
        if project is None:
            return None
        handoff = find_handoff_pack(project["home"])
        return {
            "slug": slug,
            "brief_md": util.read_text(project["brief_path"]),
            "readme_md": util.read_text(handoff["readme"]),
            "current_state_md": util.read_text(handoff["current_state"]),
            "session_save_md": util.read_text(handoff["session_save"]),
            "todo_md": util.read_text(handoff["todo"]),
            "chronology_tail_md": util.tail_lines(util.read_text(handoff["chronology"]), CHRONOLOGY_TAIL_LINES),
            "git": git_context(project["home"]),
        }

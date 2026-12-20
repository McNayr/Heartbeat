"""`index --manifest`: a navigation table so agents pick one file instead of reading the tree.

Improvement Plan 2026-11, Phase 3a. One line per live markdown doc (size, modified
date, when-to-open hint, top H2 headings); archive directories collapse into a
single line; scratch/build directories are skipped. Volatile fields render last
so the prefix stays stable for prompt caches (plan item 3h).
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Any

from .index import build_index

EXCLUDED_DIRS = {"tmp", "node_modules", "__pycache__", "venv", ".venv", "dist", "build"}
_ARCHIVE_SEGMENT = re.compile(r"archive", re.IGNORECASE)

# First matching rule wins; patterns run against the POSIX relative path.
HINT_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(^|/)[^/]*archive[^/]*(/|$)", re.IGNORECASE), "verbatim archive; open only when history is needed"),
    (re.compile(r"(^|/)research/"), "cited research; open when designing, not on resume"),
    (re.compile(r"(^|/)checkpoints/"), "lane handoff; open only the lane you are resuming"),
    (re.compile(r"(^|/)SESSION_CONTEXT_CHECKPOINT\.md$"), "lane index; open your lane's file from it, not the whole index"),
    (re.compile(r"(^|/)README\.md$"), "mission and map; open first for this project"),
    (re.compile(r"(^|/)START_HERE\.md$"), "entry point; the packet replaces it on normal startup"),
    (re.compile(r"(^|/)CURRENT_STATE\.md$"), "live state; open the top section on resume"),
    (re.compile(r"(^|/)(SESSION_SAVE|RESUME)\.md$"), "latest handoff; open the newest entry only"),
    (re.compile(r"(^|/)TODO\.md$"), "open tasks; open the `## Now` section"),
    (re.compile(r"(^|/)CHRONOLOGY\.md$"), "append-only history; open the latest window only"),
    (re.compile(r"(^|/)DECISIONS\.md$"), "decision records; open when a choice conflicts with the plan"),
    (re.compile(r"(^|/)(MISSION_BOARD|PROJECTS)\.md$"), "registry; open to choose a lane"),
    (re.compile(r"(^|/)projects/[^/]+\.md$"), "project brief; open to resume that project"),
    (re.compile(r"PLAN", re.IGNORECASE), "plan; open the active phase only"),
    (re.compile(r"RUNBOOK", re.IGNORECASE), "runbook; open when executing that procedure"),
    (re.compile(r"(^|/)templates?/"), "template; open when creating that artifact"),
)
TIER_HINTS = {
    "root-policy": "root policy; open only when validating Heartbeat itself",
    "registry": "registry; open to choose a lane",
    "project-brief": "project brief; open to resume that project",
}
DEFAULT_HINT = "reference; open on demand (query first)"


def when_to_open(relative_path: str, tier: str = "reference") -> str:
    rel = relative_path.replace("\\", "/")
    for pattern, hint in HINT_RULES:
        if pattern.search(rel):
            return hint
    return TIER_HINTS.get(tier, DEFAULT_HINT)


def _archive_group(rel: str) -> str | None:
    parts = rel.split("/")
    for depth, part in enumerate(parts[:-1]):
        if _ARCHIVE_SEGMENT.search(part):
            return "/".join(parts[: depth + 1]) + "/"
    return None


def _excluded(rel: str) -> bool:
    return any(part in EXCLUDED_DIRS for part in rel.split("/")[:-1])


def _h2_headings(text: str) -> list[str]:
    headings: list[str] = []
    in_fence = False
    for raw in text.splitlines():
        line = raw.rstrip()
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence and line.startswith("## "):
            headings.append(line[3:].strip())
    return headings


def _modified(mtime: int) -> str:
    return datetime.fromtimestamp(mtime).strftime("%Y-%m-%d")


def build_manifest(workspace: str | Path, *, max_headings: int = 4, index: dict[str, Any] | None = None) -> dict[str, Any]:
    root = Path(workspace).expanduser().resolve()
    index = index or build_index(root)
    files: list[dict[str, Any]] = []
    archives: dict[str, dict[str, Any]] = {}
    for item in index.get("files", []):
        rel = str(item.get("relative_path", "")).replace("\\", "/")
        if not rel or _excluded(rel):
            continue
        group = _archive_group(rel)
        if group:
            bucket = archives.setdefault(group, {"relative_dir": group, "count": 0, "size": 0, "hint": when_to_open(rel)})
            bucket["count"] += 1
            bucket["size"] += int(item.get("size", 0))
            continue
        text = Path(item["path"]).read_text(encoding="utf-8", errors="replace")
        headings = _h2_headings(text)
        files.append(
            {
                "relative_path": rel,
                "title": item.get("title", ""),
                "size": int(item.get("size", 0)),
                "mtime": int(item.get("mtime", 0)),
                "modified": _modified(int(item.get("mtime", 0))),
                "tier": item.get("tier", "reference"),
                "hint": when_to_open(rel, str(item.get("tier", "reference"))),
                "headings": headings[:max_headings],
                "heading_count": len(headings),
            }
        )
    files.sort(key=lambda entry: entry["relative_path"])
    archive_rows = [archives[key] for key in sorted(archives)]
    return {
        "workspace": str(root),
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "files": files,
        "archives": archive_rows,
        "totals": {
            "files": len(files),
            "bytes": sum(entry["size"] for entry in files),
            "archived_files": sum(row["count"] for row in archive_rows),
            "archived_bytes": sum(row["size"] for row in archive_rows),
        },
    }


def _kb(size: int) -> str:
    return f"{size / 1024:.1f} KB"


def render_manifest_markdown(manifest: dict[str, Any]) -> str:
    totals = manifest["totals"]
    # Stable prefix (3h): header carries only identity + the rule; totals and the timestamp are footer-only,
    # so one doc edit changes one row and the footer, never the header.
    lines = [
        "# Context Manifest",
        "",
        f"Workspace: `{manifest['workspace']}`",
        "Rule: pick one file from this list and open only it (or the section its hint names); do not read the tree.",
        "",
        "## Files",
        "",
    ]
    for entry in manifest["files"]:
        heads = "; ".join(entry["headings"])
        extra = entry["heading_count"] - len(entry["headings"])
        if extra > 0:
            heads = f"{heads} (+{extra} more)"
        heading_part = f" — H2: {heads}" if heads else ""
        lines.append(f"- `{entry['relative_path']}` — {_kb(entry['size'])}, {entry['modified']} — {entry['hint']}{heading_part}")
    if manifest["archives"]:
        lines.extend(["", "## Archives (collapsed)", ""])
        for row in manifest["archives"]:
            lines.append(f"- `{row['relative_dir']}` — {row['count']} files, {_kb(row['size'])} — {row['hint']}")
    body = "\n".join(lines) + "\n"
    footer = (
        f"\nDocs: {totals['files']} live files, {_kb(totals['bytes'])}; archives collapsed: {len(manifest['archives'])} dirs, "
        f"{totals['archived_files']} files, {_kb(totals['archived_bytes'])}. Manifest body: {_kb(len(body.encode('utf-8')))} "
        f"for {_kb(totals['bytes'] + totals['archived_bytes'])} of docs. Generated: `{manifest['generated_at']}`\n"
    )
    return body + footer

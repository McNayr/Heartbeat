from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

ROOT_POLICY = {
    "START_HERE.md",
    "SESSION_STARTUP.md",
    "WORKFLOW_RULES.md",
    "ACTIVE_CONTEXT_POLICY.md",
    "TOKEN_EFFICIENCY.md",
    "SELF_TEST.md",
    "SESSION_SHUTDOWN.md",
}
REGISTRY = {"MISSION_BOARD.md", "PROJECTS.md", "CURRENT_STATE.md", "PREFLIGHT.md"}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _title(text: str, path: Path) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return path.stem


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


def _summary(text: str, max_lines: int = 4) -> str:
    current_summary = _section(text, "Current Summary")
    if current_summary:
        return current_summary.replace("\n", " ")[:500]
    useful: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line == "---":
            continue
        useful.append(line)
        if len(useful) >= max_lines:
            break
    return " ".join(useful)[:500]


def _tier(rel: str) -> str:
    if rel in ROOT_POLICY:
        return "root-policy"
    if rel in REGISTRY:
        return "registry"
    if rel.startswith("projects/"):
        return "project-brief"
    return "reference"


def build_index(workspace: str | Path) -> dict[str, Any]:
    root = Path(workspace).expanduser().resolve()
    files = []
    for path in sorted(root.rglob("*.md")):
        if any(part.startswith(".") for part in path.relative_to(root).parts):
            continue
        text = _read(path)
        stat = path.stat()
        rel = str(path.relative_to(root))
        tier = _tier(rel)
        files.append(
            {
                "path": str(path),
                "relative_path": rel,
                "title": _title(text, path),
                "summary": _summary(text),
                "size": stat.st_size,
                "mtime": int(stat.st_mtime),
                "sha256": hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest(),
                "tier": tier,
                "canonical": tier in {"root-policy", "registry", "project-brief"},
            }
        )
    return {"workspace": str(root), "files": files}


def _terms(q: str) -> list[str]:
    return [term for term in re.split(r"[^a-z0-9]+", q.lower()) if term]


def query_index(index: dict[str, Any], q: str, limit: int = 10, tier: str | None = None) -> list[dict[str, Any]]:
    terms = _terms(q)
    scored = []
    for item in index.get("files", []):
        if tier and item.get("tier") != tier:
            continue
        haystack = " ".join(
            [item.get("relative_path", ""), item.get("title", ""), item.get("summary", "")]
        ).lower()
        score = sum(haystack.count(term) for term in terms)
        if score:
            result = dict(item)
            result["score"] = score
            result["project_brief"] = item.get("relative_path", "").startswith("projects/")
            scored.append(result)
    scored.sort(
        key=lambda row: (row["score"], row.get("project_brief", False), row.get("canonical", False)),
        reverse=True,
    )
    return scored[:limit]

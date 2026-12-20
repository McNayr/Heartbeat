"""`handoff`: a paste-ready brief for `/new`, a subagent, or a one-shot Codex/Antigravity run.

Improvement Plan 2026-11, Phase 3e. Built only from durable files — the lane
checkpoint, the failure ledger, the open TODO — so it never depends on chat
history surviving. Hard-capped so it is cheap to paste.
"""
from __future__ import annotations

from pathlib import Path
import re
import sqlite3
from typing import Any

from .checkpoint import DEFAULT_LANES_DIR, open_todo_lines, slugify_lane
from .failures import recent_failures

HANDOFF_MAX_BYTES = 10000  # ~2.5K tokens
AUDIENCES = ("new", "subagent", "codex")
_ITEM_CHARS = 160
_LIST_CAPS = {"completed": 8, "modified": 12, "next_files": 8, "blockers": 6, "failures": 5, "todo": 10}
_HASH_RE = re.compile(r"\b[0-9a-f]{7,40}\b")
_TICK_RE = re.compile(r"`([^`\n]{3,80})`")
_PATHLIKE_RE = re.compile(r"[\w./-]+\.(?:py|md|sh|json|yaml|toml|txt)$|/")

_NON_ACTIONS = (
    "do not commit or push without operator approval",
    "do not edit files outside the ones listed above without saying so first",
    "do not retry anything under Recent failures blind; read its entry first",
    "do not infer project truth from this brief if the source files disagree",
)


def _section_items(lines: list[str], heading: str) -> list[str]:
    items: list[str] = []
    capture = False
    for line in lines:
        if line.startswith("## "):
            if capture:
                break
            capture = line.strip() == heading
            continue
        if capture and line.strip() and line.strip() != "None":
            items.append(line.strip()[2:].strip() if line.strip().startswith("- ") else line.strip())
    return items


def _clip(text: str, limit: int = _ITEM_CHARS) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _cap(items: list[str], key: str) -> list[str]:
    cap = _LIST_CAPS[key]
    shown = [_clip(item) for item in items[:cap]]
    if len(items) > cap:
        shown.append(f"(+{len(items) - cap} more in the checkpoint)")
    return shown


def session_search_anchors(text: str, limit: int = 3) -> list[str]:
    """Distinctive identifiers to recover context with `session_search`: commit hashes first, then paths."""
    anchors: list[str] = []
    for match in _HASH_RE.findall(text):
        if match not in anchors:
            anchors.append(match)
    for match in _TICK_RE.findall(text):
        if match not in anchors and _PATHLIKE_RE.search(match) and not _HASH_RE.fullmatch(match):
            anchors.append(match)
    return anchors[:limit]


def latest_session_id(hermes_home: str | Path, repo: str | Path) -> str | None:
    """Newest `local` Hermes session whose cwd/git root is inside `repo`; else the newest local session; None without a db."""
    db_path = Path(hermes_home).expanduser() / "state.db"
    if not db_path.is_file():
        return None
    repo_str = str(Path(repo).expanduser())
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            rows = conn.execute(
                "SELECT id, cwd, git_repo_root FROM sessions WHERE source = 'local' ORDER BY started_at DESC LIMIT 200"
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    for session_id, cwd, root in rows:
        if any(str(value).startswith(repo_str) for value in (cwd, root) if value):
            return session_id
    return rows[0][0] if rows else None


def load_lane(target_dir: str | Path, lane: str, lanes_dir: str = DEFAULT_LANES_DIR) -> dict[str, Any] | None:
    target = Path(target_dir).expanduser().resolve()
    slug = slugify_lane(lane)
    path = target / lanes_dir / f"{slug}.md"
    if not path.is_file():
        return None
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    first = lambda heading: (_section_items(lines, heading) or [""])[0]  # noqa: E731
    return {
        "lane": slug,
        "path": path,
        "active_task": first("## Active Task"),
        "completed": _section_items(lines, "## Completed"),
        "modified": _section_items(lines, "## Modified Files"),
        "verification": _section_items(lines, "## Verification"),
        "blockers": _section_items(lines, "## Blockers"),
        "next_files": _section_items(lines, "## Next Files To Open"),
        "next_step": first("## Next Step"),
        "text": "\n".join(lines),
    }


def build_handoff(
    target_dir: str | Path,
    lane: str,
    audience: str = "new",
    session_id: str | None = None,
    hermes_home: str | Path = "~/.hermes",
) -> str:
    if audience not in AUDIENCES:
        raise ValueError(f"audience must be one of {AUDIENCES}, got {audience!r}")
    data = load_lane(target_dir, lane)
    if data is None:
        raise FileNotFoundError(f"no checkpoint for lane `{slugify_lane(lane)}` under {Path(target_dir).expanduser().resolve() / DEFAULT_LANES_DIR}")
    target = Path(target_dir).expanduser().resolve()
    failures = recent_failures(target, lane=data["lane"], limit=_LIST_CAPS["failures"])
    todo = open_todo_lines(target, limit=_LIST_CAPS["todo"])

    lines = [f"# Handoff: lane `{data['lane']}`", "", f"Source: `{data['path']}` (durable; reread it if anything here is unclear)", ""]
    lines += ["## Goal", "", _clip(data["active_task"], 400) or "None", ""]
    lines += ["## Done", ""] + [f"- {item}" for item in _cap(data["completed"], "completed")] + [""]
    lines += ["## Files", ""]
    lines += [f"- Modified: `{item}`" if "/" in item and " " not in item else f"- Modified: {item}" for item in _cap(data["modified"], "modified")]
    lines += [f"- Open first: `{item}`" if " " not in item else f"- Open first: {item}" for item in _cap(data["next_files"], "next_files")]
    lines += [""]
    lines += ["## Verified", ""] + ([f"- {item}" for item in _cap(data["verification"], "blockers")] or ["- nothing recorded"]) + [""]
    lines += ["## Next step", "", _clip(data["next_step"], 600) or "None", ""]
    lines += ["## Do not", ""]
    lines += [f"- {item}" for item in _cap(data["blockers"], "blockers")]
    lines += [f"- {item}" for item in _NON_ACTIONS]
    if audience == "codex":
        lines.append("- Treat the files above as the source of truth; this brief is a pointer, not a spec")
    lines.append("")
    if failures:
        lines += ["## Recent failures", ""]
        lines += [f"- `{f['when']}` {_clip(f['message'])}" + (f" (x{f['count']})" if f.get("count", 1) > 1 else "") for f in failures]
        lines.append("")
    if todo:
        lines += ["## Open TODO", ""] + [f"- [ ] {item}" for item in todo] + [""]
    if audience == "subagent":
        lines += [
            "## Report back",
            "",
            "State what you did, what you verified, what you could not verify, what changed in docs or runtime state, and the next action.",
            "",
        ]
    if audience == "new":
        sid = session_id or latest_session_id(hermes_home, target)
        lines += ["## Recover context", ""]
        if sid:
            lines.append(f"Previous session: `{sid}`. Only if a detail above is missing, recover it with:")
            lines += [f"- session_search(query='{anchor}', session_id='{sid}')" for anchor in session_search_anchors(data["text"])]
        else:
            lines.append("Previous session id unknown (no `~/.hermes/state.db` match); pass `--session-id` to add session_search anchors.")
        lines.append("")
    text = "\n".join(lines).rstrip() + "\n"
    if len(text.encode("utf-8")) > HANDOFF_MAX_BYTES:
        cut = text.encode("utf-8")[: HANDOFF_MAX_BYTES - 40].decode("utf-8", errors="ignore")
        text = cut.rsplit("\n", 1)[0] + "\n\n(+ truncated at the handoff cap)\n"
    return text


# Phase 3f: the compaction contract — what any summarizer (Hermes compression,
# Claude Code /compact, Codex) must keep for this lane, generated from the same
# lane data as the handoff so it is never hand-maintained.
COMPACT_MARKDOWN_MAX_BYTES = 1500
COMPACT_FOCUS_MAX_BYTES = 700
COMPACT_FORMATS = ("markdown", "focus")
_DROP_FIRST = "superseded reasoning, raw tool output already reflected in files, and anything restated by the checkpoint"


def _compact_facts(target_dir: str | Path, lane: str) -> dict[str, Any]:
    data = load_lane(target_dir, lane)
    if data is None:
        raise FileNotFoundError(f"no checkpoint for lane `{slugify_lane(lane)}` under {Path(target_dir).expanduser().resolve() / DEFAULT_LANES_DIR}")
    target = Path(target_dir).expanduser().resolve()
    return {
        "lane": data["lane"],
        "checkpoint": str(data["path"]),
        "task": _clip(data["active_task"], 180),
        "next": _clip(data["next_step"], 220),
        "files": [_clip(item, 90) for item in data["modified"][:4]] + ([f"(+{len(data['modified']) - 4} more)"] if len(data["modified"]) > 4 else []),
        "verified": _clip(data["verification"][0], 120) if data["verification"] else "none recorded",
        "blockers": [_clip(item, 100) for item in data["blockers"][:2]],
        "regen": f"python -m hermes_bag.cli handoff --target {target} --lane {data['lane']} --for new",
    }


def build_compact_block(target_dir: str | Path, lane: str, fmt: str = "markdown") -> str:
    if fmt not in COMPACT_FORMATS:
        raise ValueError(f"fmt must be one of {COMPACT_FORMATS}, got {fmt!r}")
    facts = _compact_facts(target_dir, lane)
    if fmt == "focus":
        text = (
            f"Compaction contract for lane {facts['lane']}: preserve verbatim the active task, the exact next step, "
            f"the modified-file paths, the last verification line, open blockers, and the checkpoint path "
            f"{facts['checkpoint']} (regenerate the brief with `{facts['regen']}`); drop {_DROP_FIRST}. "
            f"Task: {facts['task']} Next: {facts['next']}"
        )
        if len(text.encode("utf-8")) > COMPACT_FOCUS_MAX_BYTES - 1:
            budget = COMPACT_FOCUS_MAX_BYTES - 1 - len("…".encode("utf-8"))
            text = text.encode("utf-8")[:budget].decode("utf-8", errors="ignore").rstrip() + "…"
        return text + "\n"
    files = ", ".join(f"`{item}`" if " " not in item else item for item in facts["files"]) or "none"
    blockers = "; ".join(facts["blockers"]) or "none"
    lines = [
        f"## Compaction contract (lane `{facts['lane']}`)",
        "",
        "Always preserve verbatim when summarizing or compacting:",
        f"- active task: {facts['task']}",
        f"- exact next step: {facts['next']}",
        f"- modified files: {files}",
        f"- last verification: {facts['verified']}",
        f"- blockers: {blockers}",
        f"- checkpoint: `{facts['checkpoint']}` — regenerate the brief with `{facts['regen']}`",
        f"- Drop first: {_DROP_FIRST}.",
        "",
    ]
    text = "\n".join(lines)
    while len(text.encode("utf-8")) > COMPACT_MARKDOWN_MAX_BYTES and len(lines) > 4:
        # Trim the longest clipped field rather than cutting mid-line.
        longest = max(range(3, len(lines) - 2), key=lambda i: len(lines[i]))
        lines[longest] = _clip(lines[longest], max(40, len(lines[longest]) // 2))
        text = "\n".join(lines)
    return text

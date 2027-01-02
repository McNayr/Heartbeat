"""``GET /api/goals``: the operator's private goals file, read-only.

The file is Markdown, written by the operator (never by this service)::

    ## A goal
    Projects: a-project-slug, Another Project Name
    Anything else is his own notes.

Privacy: only the goal names and project names leave this module. Nothing is logged (an error's text could quote the
file), nothing is cached or copied, and no other view reads the file. The answer is not to be stored by the browser.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Response

from . import office, tool_calls
from .config import Settings

MAX_BYTES = 64 * 1024  # a short file; a larger one is not read
NAME_MAX = 200
GOAL_RE = re.compile(r"##[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*")
PROJECTS_RE = re.compile(r"([ \t]*)([-*+][ \t]+)?(?:\*\*)?projects?(?:\*\*)?[ \t]*:(?:\*\*)?(.*)", re.IGNORECASE)
BULLET_RE = re.compile(r"([ \t]*)[-*+][ \t]+(.*)")
FENCE_RE = re.compile(r"[ \t]*(`{3,}(?=[^`]*$)|~{3,})")


def _add(goal: dict[str, Any], names: list[str]) -> None:
    for name in (part.strip().strip("`")[:NAME_MAX] for part in names):
        if name and name not in goal["projects"]:
            goal["projects"].append(name)


def _width(indent: str) -> int:
    return len(indent.expandtabs(4))


def parse(text: str) -> list[dict[str, Any]] | None:
    """Each ``##`` heading is a goal; a ``Projects:`` line under it, or the bullets below an empty one, lists what
    serves it. None: a code fence is left open, so what it hides is not known."""
    found: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    fence = ""  # the mark that opened the block we are in
    deeper_than: int | None = None  # reading bullets: how far each must be indented past
    level: int | None = None  # the first of those bullets' indent: only bullets there are names
    for line in text.splitlines():
        if fence:
            mark = line.strip()
            if len(mark) >= len(fence) and not mark.strip(fence[0]):
                fence = ""
            continue
        if deeper_than is not None:
            if level is None and not line.strip():
                continue
            bullet = BULLET_RE.fullmatch(line)
            indent = _width(bullet[1]) if bullet else -1
            if indent > deeper_than and (level is None or indent >= level):
                level = indent if level is None else level
                if indent == level:  # a deeper one is a note on a name
                    _add(current, [bullet[2]])
                continue
            deeper_than = None
        if opened := FENCE_RE.match(line):
            fence = opened[1]
        elif goal := GOAL_RE.fullmatch(line):
            current = {"name": goal[1][:NAME_MAX], "projects": []}
            found.append(current)
        elif line.startswith("# "):
            current = None
        elif current is not None and (listed := PROJECTS_RE.fullmatch(line)):
            if listed[3].strip():
                _add(current, listed[3].split(","))
            else:  # under a bulleted "Projects:", a bullet beside it is a note, not a name
                deeper_than, level = _width(listed[1]) if listed[2] else -1, None
    return None if fence else found


def _shown_path(path: Path) -> str:
    """The file's place as the page says it, without the home folder's name."""
    try:
        return f"~/{path.relative_to(Path.home()).as_posix()}"
    except ValueError:
        return str(path)


def read(path: Path | None) -> dict[str, Any]:
    """``state`` is ``none`` (no goals yet), ``ok`` or ``unread`` (a file is there but gives none; ``error`` says why
    in this module's words, never the file's)."""

    def answer(state: str, found: list[dict[str, Any]] | None = None, error: str | None = None) -> dict[str, Any]:
        return {"state": state, "file": None if path is None else _shown_path(path), "goals": found or [], "error": error}

    if path is None or not office._is_there(path):
        return answer("none")
    opened = office._read_regular(path, MAX_BYTES)
    if opened is None:
        return answer("unread", error="The goals file could not be read: it must be a readable regular file, not a link.")
    if len(opened[0]) > MAX_BYTES:
        return answer("unread", error=f"The goals file is larger than {MAX_BYTES // 1024} KiB and was not read.")
    try:
        text = opened[0].decode("utf-8-sig")
    except UnicodeDecodeError:
        return answer("unread", error="The goals file is not UTF-8 text.")
    found = parse(text)
    if found is None:
        return answer("unread", error="The goals file has a code block that is never closed and was not read.")
    if found:
        return answer("ok", found)
    if [line.rstrip() for line in text.splitlines() if line.strip()] in ([], ["# Goals"]):
        return answer("none")
    return answer("unread", error="The goals file has text but no goal this page can read. Each goal is a “## ” heading.")


def router(settings: Settings) -> APIRouter:
    api = APIRouter()

    @api.get("/api/goals")
    def goals_view(response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        return tool_calls.without_gateway_key(read(settings.goals_file))

    return api

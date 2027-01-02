"""How each project moves (GET /api/progress): one row per ``plans/<folder>/progress.json`` of the workspace.

Read-only. Each file is read up to a size limit and never through a link, so nothing outside the plans folder is
served. A progress.json that cannot be read or is not valid gives its own row an ``error``; ``errors`` names anything
else that could not be read. A state that is not recorded is counted as ``not_recorded``, never guessed. Every time is
in epoch seconds. Secrets in a folder's name are masked in ``errors``, and the row's ``id`` is then a hash.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import stat
import time
from pathlib import Path
from typing import Any, Callable, TypedDict

from . import office, today, tool_calls
from .config import Settings
from .sources.hermes import masked

logger = logging.getLogger(__name__)

PLANS_DIR = "plans"
PROGRESS_FILE = "progress.json"
TICK_LOG = "TICK_LOG.md"
LIVE_MARK = "LIVE:"
STATES = ("merged", "in_review", "building", "not_started")
PROGRESS_CAP = 256 * 1024  # a larger progress.json is not read
TICK_LOG_CAP = 512 * 1024  # only this much of the end of TICK_LOG.md is searched for the LIVE line
COMMIT_RE = re.compile(r"[0-9a-f]{4,40}")


class Item(TypedDict):
    item: str
    state: str | None
    job: str | None
    commit: str | None
    open: str | None


class Phase(TypedDict):
    id: str
    name: str
    counts: dict[str, int] | None
    items: list[Item]


class Latest(TypedDict):
    at: float
    text: str


class Project(TypedDict):
    id: str
    project: str | None
    title: str | None
    updated_at: float | None
    error: str | None
    phases: list[Phase]
    latest: Latest | None


class Progress(TypedDict):
    generated_at: float
    projects: list[Project]
    errors: list[str]


class _BadFile(ValueError):
    """Why a progress.json gives no phases, as a sentence for the page."""


def _clean(value: str) -> str:
    """`value` as text a JSON response can carry (a lone surrogate from a file or a folder name cannot be encoded)."""
    return value.encode("utf-8", "replace").decode("utf-8")


def _whole(value: Any) -> str | None:
    """A non-blank string on one line, not cut; None for anything else. Not masked: to compare, and to check for secrets."""
    return " ".join(_clean(value).split()) or None if isinstance(value, str) else None


def _masked(text: str) -> str:
    """``masked``, but raises tool_calls.KeyUnreadable while the chat gateway's key file cannot be read. The routes
    keep the document for a few seconds: a "withheld" in it would still be shown once the file is back."""
    tool_calls._key_to_hide()
    return masked(text)


def _text(value: Any) -> str | None:
    """A non-blank string on one line with its secrets masked, cut as on the Today page; None for anything else. Masked
    before the cut: the start of a secret alone would no longer look like one. A text that was too long as written ends
    in "…" also when its mask made it short enough."""
    if not isinstance(value, str):
        return None
    written = _clean(value)
    shown = _masked(written.strip())
    return today._line(f"{shown}…" if len(" ".join(written.split())) > today.TEXT_MAX else shown) or None


def _required(record: dict[str, Any], key: str, where: str, read: Callable[[Any], str | None] = _text) -> str:
    text = read(record.get(key))
    if text is None:
        raise _BadFile(f"{PROGRESS_FILE} is not valid: {where} has no {key!r} text.")
    return text


def _records(document: dict[str, Any], key: str) -> list[dict[str, Any]]:
    rows = document.get(key)
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise _BadFile(f"{PROGRESS_FILE} is not valid: {key!r} is not a list of entries.")
    return rows


def _load(folder: int) -> dict[str, Any]:
    """The progress.json of the opened `folder` as a JSON object."""
    found = office._read_regular(PROGRESS_FILE, PROGRESS_CAP, folder=folder)
    if found is None:
        raise _BadFile(f"{PROGRESS_FILE} could not be read: it must be a readable regular file, not a link.")
    raw = found[0]
    if len(raw) > PROGRESS_CAP:
        raise _BadFile(f"{PROGRESS_FILE} is larger than {PROGRESS_CAP // 1024} KiB and was not read.")
    try:
        document = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError) as exc:
        raise _BadFile(f"{PROGRESS_FILE} is not valid JSON.") from exc
    if not isinstance(document, dict):
        raise _BadFile(f"{PROGRESS_FILE} is not valid: it is not a JSON object.")
    return document


def _job_link(dispatch_dir: Path, job: str | None) -> str | None:
    """The link to the report of a job whose folder is still there (a closed job has no desk to open). None for a name
    that looks like a secret: the link would hold it."""
    if job is None or job in (".", "..") or Path(job).name != job or today.hides(job):
        return None
    try:
        mode = os.lstat(dispatch_dir / job).st_mode
    except (OSError, ValueError):
        return None
    return today._link("/office", job=job, report="1") if stat.S_ISDIR(mode) else None


def _item(record: dict[str, Any], dispatch_dir: Path) -> Item:
    state = record.get("state")
    # job and commit are names, so they are not cut or re-spaced like display text
    job, commit = (_clean(v) if isinstance(v := record.get(key), str) and v else None for key in ("job", "commit"))
    return {"item": _required(record, "item", "an item"), "state": state if state in STATES else None,
            "job": _masked(job) if job else None,
            # a hash is no secret, and today_overview.py dates the item by it: it stays when nothing can be masked
            "commit": commit if commit is None or COMMIT_RE.fullmatch(commit) else _masked(commit),
            "open": _job_link(dispatch_dir, job)}


def _phases(document: dict[str, Any], dispatch_dir: Path) -> tuple[list[Phase], int]:
    """The phases with their items and counts, and how many items name a phase that is not listed."""
    names: dict[str, str] = {}  # by the whole id as written: two ids can read the same once masked or cut
    for record in _records(document, "phases"):
        phase_id = _required(record, "id", "a phase", _whole)
        if phase_id in names:
            raise _BadFile(f"{PROGRESS_FILE} is not valid: two phases have the id {_text(phase_id)!r}.")
        names[phase_id] = _required(record, "name", "a phase")
    items: dict[str, list[Item]] = {phase_id: [] for phase_id in names}
    unplaced = 0
    for record in _records(document, "items"):
        phase_id = _whole(record.get("phase"))
        if phase_id in items:
            items[phase_id].append(_item(record, dispatch_dir))
        else:
            unplaced += 1
    phases: list[Phase] = []
    for phase_id, name in names.items():
        mine = items[phase_id]
        counts = None
        if mine:
            counts = {state: sum(i["state"] == state for i in mine) for state in STATES}
            counts["not_recorded"] = sum(i["state"] is None for i in mine)
        # never cut: a secret cut in half is not found, and two long ids could become one
        phases.append({"id": today.shown_key(phase_id), "name": name, "counts": counts, "items": mine})
    return phases, unplaced


def _tail(folder: int, name: str) -> str:
    """The last TICK_LOG_CAP bytes of a regular file in the opened `folder`, from a line's start. Raises OSError."""
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    with os.fdopen(fd, "rb") as fh:
        info = os.fstat(fh.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise OSError(f"{name} is not a regular file")
        start = max(0, info.st_size - TICK_LOG_CAP)
        fh.seek(max(0, start - 1))
        if start and fh.read(1) != b"\n":
            fh.readline(TICK_LOG_CAP)  # the rest of a line that began before the limit
        return fh.read(TICK_LOG_CAP).decode("utf-8", "replace")


def _latest(folder: int) -> Latest | None:
    """The newest ``LIVE:`` line of the folder's TICK_LOG.md; of two with the same time, the later in the file."""
    try:
        text = _tail(folder, TICK_LOG)
    except FileNotFoundError:
        return None
    newest: tuple[float, str] | None = None
    for raw in text.splitlines():
        match = today.TICK_LINE_RE.match(raw)
        if not match or not match[2].startswith(LIVE_MARK):
            continue
        at, said = today._local_time(match[1]), match[2].removeprefix(LIVE_MARK)
        if at is not None and said.strip() and (newest is None or at >= newest[0]):
            newest = (at, said)
    # masked only now: masking every line of a long log is slow
    return {"at": newest[0], "text": _text(newest[1]) or ""} if newest else None


def _project(folder: int, name: str, dispatch_dir: Path, errors: list[str]) -> Project:
    """The row of the opened plan `folder`, which has a progress.json. `name` is the folder's as it may be shown."""
    row: Project = {"id": name, "project": None, "title": None, "updated_at": None, "error": None, "phases": [],
                    "latest": None}
    try:
        row["latest"] = _latest(folder)
    except tool_calls.KeyUnreadable:  # not this row's fault: no text of any row can be shown
        raise
    except Exception:  # noqa: BLE001 - the log is extra: without it the row still shows
        logger.exception("progress: %s/%s could not be read", name, TICK_LOG)
        errors.append(f"{name}/{TICK_LOG} could not be read.")
    try:
        document = _load(folder)
        project, title = (_required(document, key, "the file") for key in ("project", "title"))
        phases, unplaced = _phases(document, dispatch_dir)
        updated = document.get("updated_at")
        row.update(project=project, title=title, phases=phases,
                   updated_at=today._epoch(updated) if isinstance(updated, str) else None)
        if unplaced:
            errors.append(f"{name}/{PROGRESS_FILE}: {unplaced} item(s) name a phase that is not listed and are not shown.")
    except _BadFile as exc:
        row["error"] = str(exc)
    except tool_calls.KeyUnreadable:
        raise
    except Exception:  # noqa: BLE001 - one bad file costs its own row only
        logger.exception("progress: %s/%s could not be read", name, PROGRESS_FILE)
        row["error"] = f"{PROGRESS_FILE} could not be read."
    return row


def _read_folder(path: Path, name: str, dispatch_dir: Path, errors: list[str]) -> Project | None:
    """The row of one plan folder, None when it has no progress.json. Raises OSError when it cannot be opened."""
    folder = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            os.stat(PROGRESS_FILE, dir_fd=folder, follow_symlinks=False)
        except FileNotFoundError:
            return None
        return _project(folder, name, dispatch_dir, errors)
    finally:
        os.close(folder)


def build_progress(settings: Settings, *, now: float | None = None) -> Progress:
    """The progress document, newest ``updated_at`` first (rows without one last). Raises tool_calls.KeyUnreadable
    when it has a text to mask and the chat gateway's key file cannot be read."""
    projects: list[Project] = []
    errors: list[str] = []
    plans = settings.heartbeat_workspace / PLANS_DIR
    try:
        with os.scandir(plans) as found:
            entries = sorted(found, key=lambda e: e.name)
    except FileNotFoundError:
        entries = []
    except OSError:
        logger.exception("progress: the plans folder could not be read")
        entries = []
        errors.append("The plans folder could not be read.")
    for entry in entries:
        plain = _clean(entry.name)
        name = masked(plain)  # alone: inside a sentence some rules would not find the secret
        try:
            if not entry.is_dir():
                continue
            if entry.is_symlink():
                # an alias of another plan folder is already listed under its own name
                if Path(entry.path).resolve().parent != plans.resolve():
                    errors.append(f"{name} is a link and was not read.")
                continue
            row = _read_folder(Path(entry.path), name, settings.dispatch_dir, errors)
        except OSError:
            logger.exception("progress: the plan folder %s could not be read", name)
            errors.append(f"The plan folder {name} could not be read.")
            continue
        if row is not None:
            if name != plain:  # a hash: two names can read the same once masked
                row["id"] = hashlib.sha256(os.fsencode(entry.name)).hexdigest()[:16]
            projects.append(row)
    projects.sort(key=lambda p: (p["updated_at"] is None, -(p["updated_at"] or 0.0)))
    return {"generated_at": time.time() if now is None else now, "projects": projects, "errors": errors}

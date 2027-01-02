"""The one-screen Today page's data (GET /api/today/overview): work by hour, what is new, open questions.

Read-only, on the readers the other views use: ``company.list_jobs`` (dispatch jobs), ``progress.build_progress``
(plan progress files), the workspace's ``scripts/vault_brain.py`` (vault questions) and ``git log`` of the Console's
checkout. Every key of the contract is always present. A source that is missing or was not read in full gives null,
never 0 or an empty list; one that was never set up (today.py) is not missing, and gives 0 or an empty list. "Today"
is the machine's local day. Every time is in epoch seconds.
"""

from __future__ import annotations

import logging
import os
import re
import stat
import subprocess
import time
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, TypedDict, TypeVar

from fastapi import APIRouter

from . import board_jobs, office, progress, runs, today, tool_calls
from .cache import TTLCache
from .config import Settings
from .sources.hermes import masked

logger = logging.getLogger(__name__)

HASH_RE = re.compile(r"[0-9a-f]{4,40}")

T = TypeVar("T")


class Hour(TypedDict):
    hour: float
    finished: int


class NewItem(TypedDict):
    title: str
    at: float | None
    open: str | None


class Questions(TypedDict):
    count: int
    oldest_at: float | None


class Overview(TypedDict):
    generated_at: float
    work_by_hour: list[Hour] | None
    finished_total: int | None
    new_today: list[NewItem] | None
    questions: Questions | None


class _Unread(Exception):
    """A source is missing or was not read in full."""


def _or_none(what: str, read: Callable[[], T]) -> T | None:
    """One source's result, or None when it cannot be read: one bad source must not blank the page. A key file of the
    chat gateway that cannot be read is raised: the route answers 503, and keeps no None for when the file is back."""
    try:
        return read()
    except tool_calls.KeyUnreadable:
        raise
    except _Unread as exc:
        logger.warning("today overview: %s not read: %r", what, masked(str(exc)))
    except Exception as exc:  # noqa: BLE001
        today.log_unread(logger, f"today overview: {what} could not be read", exc)
    return None


def _work_by_hour(settings: Settings, midnight: float, now: float) -> list[Hour]:
    """Staff jobs that finished since `midnight`, by elapsed hour, so a daylight-saving day has 23 or 25 hours.

    A job finished when its exit code was written, else when it was closed.
    """
    root = settings.dispatch_dir
    never_used = runs.dispatch_never_used(root, settings.company_dir)
    if not never_used and not root.is_dir():
        raise _Unread("there is no job folder")
    # list_jobs skips what it cannot read without a word, which would pass for a smaller count
    if unread := board_jobs._unreadable_jobs(root):
        raise _Unread("; ".join(unread))
    hours: list[Hour] = [{"hour": midnight + index * 3600, "finished": 0}
                         for index in range(int((now - midnight) // 3600) + 1)]
    for job in [] if never_used else office.company().list_jobs(root):
        # no address: the job never started
        if not (job.get("employee") and job.get("address") and board_jobs._is_job(job)):
            continue
        finished = runs._epoch(job.get("finished_at"))
        if finished is not None and midnight <= finished <= now:
            hours[int((finished - midnight) // 3600)]["finished"] += 1
    return hours


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(repo), *args, "--"], capture_output=True, text=True, check=True,
                          timeout=today.GIT_TIMEOUT_S, stdin=subprocess.DEVNULL)
    return done.stdout


def _landed_today(repo: Path, midnight: float) -> dict[str, tuple[float, str]]:
    """Full hash -> (when it reached main, the full hash that took it there), for every commit that did so since
    `midnight`. The morning report (briefing.py) passes the time of the last visit instead.

    A branch commit made earlier lands when main's own (first-parent) line takes it in, at that merge's time.
    """
    before = datetime.fromtimestamp(midnight - 1).astimezone().isoformat()
    base = _git(repo, "rev-list", "-1", "--first-parent", f"--before={before}", "main").strip()
    log = _git(repo, "log", "--topo-order", "--format=%H%x1f%P%x1f%ct", "main", *([f"^{base}"] if base else []))
    commits: dict[str, tuple[list[str], float]] = {}
    for line in log.splitlines():
        commit, parents, at = line.split("\x1f")
        commits[commit] = (parents.split(), float(at))
    chain: list[str] = []
    step = next(iter(commits), None)  # main's tip
    while step in commits:
        chain.append(step)
        step = next(iter(commits[step][0]), None)
    landed: dict[str, tuple[float, str]] = {}
    for tip in reversed(chain):
        at, pending = commits[tip][1], [tip]
        while pending:
            commit = pending.pop()
            if commit in commits and commit not in landed:
                landed[commit] = (at, tip)
                pending += commits[commit][0]
    return {commit: how for commit, how in landed.items() if how[0] >= midnight}


def _new_today(settings: Settings, repo: Path, midnight: float) -> list[NewItem]:
    """The progress files' merged items whose commit reached main today, newest first.

    An item with no commit, or one this checkout does not know, cannot be dated and is left out.
    """
    document = progress.build_progress(settings)
    rows = document["projects"]
    unread = [*document["errors"], *(f"{row['id']}: {row['error']}" for row in rows if row["error"])]
    if unread:
        raise _Unread("; ".join(unread))
    # no progress file at all: nothing was set up. A missing workspace or a dangling plans link is a failure.
    workspace = settings.heartbeat_workspace
    plans = workspace / progress.PLANS_DIR
    if not workspace.is_dir() or not (plans.is_dir() or runs.absent(plans)):
        raise _Unread("the plans folder cannot be read")
    # without a plans folder, only an empty workspace or a Heartbeat one is believed: anything else is the wrong folder
    if not plans.is_dir() and not (workspace / "scripts" / "vault_brain.py").is_file() and any(workspace.iterdir()):
        raise _Unread("the workspace folder has no plans and is not a Heartbeat workspace")
    merged = [item for row in rows for phase in row["phases"] for item in phase["items"]
              if item["state"] == "merged" and item["commit"] and HASH_RE.fullmatch(item["commit"])]
    if not merged:
        return []
    landed = _landed_today(repo, midnight)
    found: list[NewItem] = []
    for item in merged:
        matches = [at for commit, (at, _merge) in landed.items() if commit.startswith(item["commit"])]
        if len(matches) == 1:
            found.append({"title": item["item"], "at": matches[0], "open": item["open"]})
    found.sort(key=lambda new: new["at"] or 0.0, reverse=True)
    return found


def _check_question_notes(folder: Path) -> None:
    """Raise unless every note in `folder` is a regular file within today.py's limit that can be read.

    vault_brain.list_questions skips a note it cannot open and returns [] without a folder, which would pass for a
    smaller count. Like that list, this passes over links and dot-folders.
    """
    if not folder.is_dir():
        raise _Unread("there is no questions folder")

    def fail(error: OSError) -> None:
        raise error

    for root, dirs, names in os.walk(folder, onerror=fail):
        dirs[:] = [name for name in dirs if not name.startswith(".")]
        for name in names:
            note = Path(root) / name
            if note.suffix == ".md" and not name.startswith(".") and not stat.S_ISLNK(note.lstat().st_mode):
                today._regular_bytes(note)


def _open_brain(vault: ModuleType, workspace: Path) -> Any:
    """The vault as scripts/vault_brain.py opens it. Raises OSError for a config that today.py refuses, such as a pipe,
    which the script would wait on. briefing.py and wake_budget.py use this and ``_list_questions`` too."""
    today._check_vault_config(workspace)
    return vault.Brain.from_config(today._vault_config(workspace))


def _list_questions(vault: ModuleType, brain: Any, status: str) -> tuple[list[dict[str, Any]], bool]:
    """(vault_brain.list_questions, whether a note was refused and so is not in it). The list opens every note itself
    and would wait on a pipe, so it is given today.py's reader for them."""
    refused: list[bool] = []
    walk = getattr(brain, "iter_notes", None)
    if walk is not None:
        brain.iter_notes = lambda *args, **kwargs: (
            (rel, today._QuestionNote(path, lambda: refused.append(True))) for rel, path in walk(*args, **kwargs))
    return vault.list_questions(brain, status=status), bool(refused)


def _note_text(path: Path) -> str:
    """A listed note's text. Raises OSError when it is gone or refused."""
    return today._decoded(today._regular_bytes(path))


def _questions(settings: Settings) -> Questions:
    """The vault questions waiting for an answer; `oldest_at` is null unless every one says when it was asked."""
    workspace = settings.heartbeat_workspace
    if today.vault_never_set_up(workspace):
        return {"count": 0, "oldest_at": None}
    vault = today._vault_brain(workspace)
    if vault is None:
        raise _Unread("scripts/vault_brain.py is not in the Heartbeat workspace")
    brain = _open_brain(vault, workspace)
    _check_question_notes(brain.path(vault.QUESTIONS))
    waiting, refused = _list_questions(vault, brain, "waiting")
    if refused:
        raise _Unread("a question note was refused")
    asked: list[float] = []
    for question in waiting:
        at = runs._epoch(vault.parse_frontmatter(_note_text(brain.path(question["rel"]))).get("asked"))
        if at is not None:
            asked.append(at)
    oldest = min(asked) if asked and len(asked) == len(waiting) else None
    return {"count": len(waiting), "oldest_at": oldest}


def build_overview(settings: Settings, repo: Path, *, now: float | None = None) -> Overview:
    """The overview document. `repo` is the Console's git checkout."""
    now = time.time() if now is None else now
    midnight = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    hours = _or_none("the jobs", lambda: _work_by_hour(settings, midnight, now))
    return {
        "generated_at": now,
        "work_by_hour": hours,
        "finished_total": None if hours is None else sum(hour["finished"] for hour in hours),
        "new_today": _or_none("what is new", lambda: _new_today(settings, repo, midnight)),
        "questions": _or_none("the questions", lambda: _questions(settings)),
    }


def router(settings: Settings, cache: TTLCache, repo: Path) -> APIRouter:
    """GET /api/today/overview, cached like the other polled documents."""
    api = APIRouter()

    @api.get("/api/today/overview")
    def today_overview_view() -> dict[str, Any]:  # pydantic refuses typing.TypedDict before Python 3.12
        return tool_calls.without_gateway_key(
            cache.get_or_compute("today-overview", lambda: dict(build_overview(settings, repo))))

    return api

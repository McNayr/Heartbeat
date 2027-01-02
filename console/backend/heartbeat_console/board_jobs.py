"""Staff dispatch jobs as read-only cards on GET /api/board, joined when the board is read.

Nothing is written: no kanban card is created for a job, so there is no second copy of the truth and Hermes's
kanban dispatcher cannot start the work twice. Lanes use the kanban payload *before* this join, because they
count dispatch jobs themselves.

Status of a card (the columns of views/BoardView.tsx):

* ``running``  the job is working.
* ``blocked``  its terminal waits on a prompt.
* ``review``   finished and its review is open: waiting for review, accepted by the lead and waiting for the
  final check, sent back for rework, or escalated to the CEO.
* ``done``     its review stage (company.py) is closed, or it is a closed ``ask`` job with no verdict (it needs
  none), or it was sent back and a later ``-fix`` or ``-rework`` round was started. The last two need the whole
  ledger. Closing a build's terminal does not close its review.
* ``triage``   crashed, failed, stopped before it finished, or its state or review cannot be read. Never ``done``.

Finished jobs (everything not running, not blocked and with no live terminal) show for ``KEEP_DAYS``; an escalated
job stays until the CEO's verdict. What could not be read is listed in ``errors``.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Callable

from . import office, runs, titles, util
from .sources.hermes import log_error, masked
from .titles import shown_title  # office.py and today.py take it from here

logger = logging.getLogger(__name__)

BOARD_SLUG = "dispatch"  # not a project slug; the Map and Projects counts leave staff jobs out by ``source``
BOARD_NAME = "Staff jobs"
KEEP_DAYS = 7
TITLE_MAX = 80
PRIORITY = 2  # a job has no priority; 0 and 1 are drawn as urgent


@office.read_once
def join_board(payload: dict[str, Any], company_dir: Path, dispatch_dir: Path, *,
               agents: Callable[[], dict[str, Any]], now: float | None = None) -> dict[str, Any]:
    """The board payload with every staff job added. `payload` (the kanban board) is not changed.

    Args:
        payload: the kanban part of GET /api/board.
        company_dir: the roster and the ledger with the verdicts.
        dispatch_dir: the dispatch job folders.
        agents: the GET /api/agents snapshot (its ``herdr`` block), asked for only when there are staff jobs.
        now: the clock, for tests.

    Returns:
        The payload, each task carrying ``source`` and ``plain_title`` (titles.py: a name or None), its titles and a
        kanban card's summary without their secrets, plus ``errors``: a note for each thing that could not be read.
    """
    tasks = [{**task, "source": "kanban", "title": masked(task.get("title")),
              **({"summary": masked(task["summary"])} if "summary" in task else {}),  # a card without one gets none
              "plain_title": office._shown(titles.plain_title(task.get("title"), ids=(str(task.get("id") or ""),)))}
             for task in payload.get("tasks") or []]
    errors: list[str] = []
    joined = {**payload, "tasks": tasks, "errors": errors}
    try:
        cards = _cards(Path(company_dir), Path(dispatch_dir), agents, time.time() if now is None else now, errors)
    except Exception as exc:  # noqa: BLE001 - the staff jobs never cost the kanban board
        log_error(logger, "board: the staff jobs could not be read", exc)
        errors.append(f"dispatch: the staff jobs could not be read: {util.safe_reason(exc)}")
        return joined
    if not cards:
        return joined
    tasks += cards
    tasks.sort(key=lambda t: t.get("updated_at") or "", reverse=True)
    joined["available"] = True
    joined["boards"] = [*(payload.get("boards") or []), {"slug": BOARD_SLUG, "name": BOARD_NAME}]
    return joined


def _cards(company_dir: Path, dispatch_dir: Path, agents: Callable[[], dict[str, Any]], now: float,
           errors: list[str]) -> list[dict[str, Any]]:
    """The staff jobs' cards; notes on what could not be read are appended to `errors`."""
    co = office.company()
    errors += _unreadable_jobs(dispatch_dir)
    jobs = [job for job in co.list_jobs(dispatch_dir) if job.get("employee") and _is_job(job)]
    if not jobs:
        return []
    ctx = runs._Context(now)
    try:
        snapshot = agents()
    except Exception as exc:  # noqa: BLE001 - without Herdr, open jobs read as unknown
        log_error(logger, "board: the agents snapshot failed", exc)
        snapshot = {}
    runs._read_herdr(ctx, snapshot)
    names = _names(co, company_dir, errors)
    noted = len(errors)
    reviews = _reviews(co, company_dir, errors)
    whole = len(errors) == noted  # _reviews notes whatever it did not read
    if whole and (gone := co.missing_ledger(company_dir, jobs)):
        errors.append(f"ledger: {gone}")
        whole = False
    if co.nothing_recorded(company_dir / "ledger.jsonl"):
        whole = False
    cards = []
    for job in jobs:
        try:
            card = _card(ctx, co, job, jobs, reviews, whole, names)
        except Exception as exc:  # noqa: BLE001 - one odd job costs its own card only
            log_error(logger, f"board: job {masked(str(job['name']))} could not be read", exc)
            errors.append(f"dispatch: skipped {job['name']}: {util.safe_reason(exc)}")
            continue
        if card is not None:
            cards.append(card)
    return cards


def _is_job(job: dict[str, Any]) -> bool:
    """A real folder that its meta.json names (dispatch.py's rule)."""
    folder = Path(job["dir"])
    name = job.get("name")
    return name == folder.name and bool(office.JOB_RE.match(folder.name)) and not folder.is_symlink()


def _unreadable_jobs(root: Path) -> list[str]:
    """A note for each job folder whose meta.json cannot be used: company.list_jobs skips those without a word."""
    try:
        folders = sorted(root.iterdir())
    except FileNotFoundError:
        return []  # no job has been dispatched yet
    except OSError as exc:
        log_error(logger, f"board: the job folders in {masked(str(root))} cannot be read", exc)
        return [f"dispatch: the job folders cannot be read: {util.safe_reason(exc)}"]
    notes = []
    for folder in folders:
        try:
            if folder.is_symlink() or not folder.is_dir():
                continue
            meta = json.loads(office.company().read_text(folder / "meta.json"))
        except FileNotFoundError:
            continue  # not a job, or one that is still being written
        except (OSError, ValueError, RecursionError):  # RecursionError: nested too deep
            meta = None
        if not isinstance(meta, dict) or meta.get("name") != folder.name:
            notes.append(f"dispatch: skipped {folder.name}: its meta.json cannot be read")
    return notes


def _reviews(co: Any, company_dir: Path, errors: list[str]) -> dict[str, dict[str, Any]] | None:
    """job -> the verdict row that set its stage; None when the ledger cannot be read, so no stage is known.

    It reads the ledger as `company.py review` does (scan_ledger), so what that calls damaged never closes a card.
    """
    try:
        events, problem = co.scan_ledger(company_dir)
        if problem:  # company.py's words: the file, and why or how many lines; never a line's content
            logger.warning("board: ledger: %s", masked(problem))
            ledger = Path(company_dir) / "ledger.jsonl"  # company.py names it by its full path
            errors.append(f"ledger: {problem.replace(str(ledger), ledger.name)}")
            if not any(event.get("event") == "reviewed" for event in events):  # the unread line may be the verdict
                return None
        return co.latest_reviews(events)
    except Exception as exc:  # noqa: BLE001 - without the ledger nothing reads as accepted
        log_error(logger, "board: the ledger could not be read", exc)
        errors.append(f"ledger: cannot be read: {util.safe_reason(exc)}")
        return None


def _names(co: Any, company_dir: Path, errors: list[str] | None = None) -> dict[str, str]:
    """slug -> name of everyone on staff or formerly; empty when the roster cannot be read, with a note in `errors`."""
    try:
        org = co.load_org(company_dir)
        if org is None:  # beside a ledger, the roster is gone: a company that does not exist yet has neither
            if errors is not None and not runs.absent(Path(company_dir) / "ledger.jsonl"):
                errors.append("roster: cannot be read: org.json is not there")
            return {}
        people = [*org["alumni"], *(s.get("holder") for s in org["seats"] if isinstance(s, dict))]
        return {str(p["slug"]): str(p.get("name") or p["slug"]) for p in people if isinstance(p, dict) and p.get("slug")}
    except Exception as exc:  # noqa: BLE001 - a broken roster costs the names, not the cards
        log_error(logger, "board: the roster could not be read", exc)
        if errors is not None:
            errors.append(f"roster: cannot be read: {util.safe_reason(exc)}")
        return {}


def _status(ctx: runs._Context, co: Any, job: dict[str, Any], pane: dict[str, Any] | None,
            last: dict[str, Any] | None, jobs: list[dict[str, Any]], ledger_read: bool,
            whole: bool) -> tuple[str, str]:
    """(column, what to say about it). `last` is the verdict row that set the job's review stage."""
    stage = co.review_stage(last) if last else None
    escalated = ", escalated to the CEO" if stage == co.ESCALATED else ""  # a failure must not hide it
    first = job.get("first_message")
    if job.get("mode") == "session" and isinstance(first, dict) and first.get("sent") is False:
        return "triage", "Failed: the task was not delivered" + escalated
    state = runs._job_state(ctx, job, job.get("exit"), pane)
    if state == "working":
        return "running", "Working"
    if state == "blocked":
        return "blocked", "Waiting for an answer to a prompt"
    if state == "unknown":
        return "triage", "State unknown: Herdr could not be read"
    if state == "error":
        code = job.get("exit")
        return "triage", (f"Stopped with exit code {code}" if code else "Failed: it ended without finishing") + escalated
    if job.get("mode") in ("ask", "edit") and job.get("exit") is None and job.get("closed_at"):
        # a one-shot run writes its exit code when it finishes
        return "triage", "Stopped before it finished" + escalated
    if not ledger_read:
        return "triage", "Review state unknown: the ledger could not be read"
    if stage == co.CLOSED:
        return "done", "Accepted" if last["verdict"] == "accept" else "Closed after review"
    rounds = jobs if job.get("mode") == "ask" else [j for j in jobs if j.get("mode") != "ask"]
    if stage == co.SENT_BACK and whole and office._restarted(job, last, rounds):
        return "done", "Sent back for rework; replaced by a later round"
    if last is None and job.get("mode") == "ask" and job.get("closed_at"):  # it finished: failures returned above
        if not whole:
            return "triage", "Review state unknown: the ledger was not read in full"
        return "done", "Closed; read-only, no review verdict needed"
    phrases = {co.AWAITING_AVERY: "Accepted by the lead, waiting for the final check",
               co.SENT_BACK: "Sent back for rework",
               co.ESCALATED: "Escalated to the CEO"}
    return "review", phrases.get(stage, "Finished, waiting for review")


def _card(ctx: runs._Context, co: Any, job: dict[str, Any], jobs: list[dict[str, Any]],
          reviews: dict[str, dict[str, Any]] | None, whole: bool, names: dict[str, str]) -> dict[str, Any] | None:
    """One job's card, or None when it finished more than KEEP_DAYS ago and is not escalated."""
    name, slug = str(job["name"]), str(job["employee"])
    folder = Path(job["dir"])
    pane = runs._job_pane(ctx, job, job.get("exit") is not None)
    last = (reviews or {}).get(name)
    status, phrase = _status(ctx, co, job, pane, last, jobs, reviews is not None, whole)
    escalated = last is not None and co.review_stage(last) == co.ESCALATED
    live = pane is not None and pane.get("lifecycle") != "finished"
    written = (runs._stat_mtime(folder / "report.md"), runs._stat_mtime(folder / "stderr.log"))
    ended = runs._epoch(job.get("finished_at"))
    if ended is None:
        ended = runs._epoch(runs._latest(*written, job.get("started_at")))
    old = ended is not None and ctx.now - ended > KEEP_DAYS * 86400
    if old and not escalated and not live and status not in ("running", "blocked"):
        return None
    title = job.get("task")
    title = " ".join(shown_title(folder, job, title, names).split()) if isinstance(title, str) else ""
    title = masked(title)  # before the cut: the start of a secret alone would no longer look like one
    project = job.get("project")
    project = project if isinstance(project, str) and project else None
    return {
        "id": f"dispatch:{name}",
        "board": BOARD_SLUG,
        "title": util.truncate(title, TITLE_MAX) or f"Job {name}",
        "plain_title": office._shown(titles.job_title(folder, job, people=names.values())),
        "status": status,
        "assignee": names.get(slug, slug),
        "priority": PRIORITY,
        "parents": [],
        "children": [],
        "updated_at": runs._latest(job.get("finished_at"), job.get("started_at"), *written,
                                   pane.get("last_active_at") if pane else None),
        "summary": f"{project} · {phrase}" if project else phrase,
        "project_slug": project,
        "source": "dispatch",
        "open": f"/office?staff={slug}" if office.SLUG_RE.match(slug) else "/office",
    }

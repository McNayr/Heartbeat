"""The Office view's data (GET /api/office) and the CEO's staff buttons.

Read side: `build_office` joins the company's roster and ledger (written only by scripts/company.py), the
dispatch job folders (a staff job's meta.json names its `employee`) and the live agents snapshot into one
document. It writes nothing.

One company from every door: the Office shows the work wherever it started.

* The Chief of Staff (the `chief-of-staff` seat, else the holder running the orchestrator profile) is every
  Hermes the CEO talks to: each Hermes pane he opened in Herdr and each active Console chat run is one of her
  `conversations`, and her desk is busy (one works) or needs him (one waits on him) from them.
* A pane's room: its Herdr space resolves to a lane the way the Lanes page does it (`pane_places` on the lanes
  join: pins first, then names), the lane gives the project, and the project gives the room whose `projects`
  list holds it (`room_for`). Staff and dispatch jobs keep their own `project`.
* Every live agent no staff job explains is still a visitor (the old fields keep their meaning), now with
  `started_by` (you | chief_of_staff | agent), its app, project, room, space and tab, and `conversation_of`
  (her slug for her Hermes panes, which the page draws on her card instead of the lobby).
* A staff job opened as a Herdr tab (dispatch.py records `tab` and the tab's terminal in `address`) is found by
  that terminal, so it stays at its person's desk.

Action side: POST /api/office/staff/{slug}/fire|pause|resume and POST /api/office/jobs/{name}/review run
`scripts/company.py ... --json` in a worker thread, the way approvals run approve.py, as does POST
/api/office/company/record (`found`, for an Office that says `record_missing`). The script makes every
change; this module passes the request on and maps the script's exit code to a status. A review from here is the
CEO's (`--by ceo`). A finished job goes up the review chain (company.py): each desk's job says its `stage` and who it
waits on, and `needs_you` lists only the jobs a reviewer escalated to the CEO. `unread` names the sources that could
not be read; `needs_you` is null, not empty, when the roster or ledger is one and nothing was found. A roster gone
from beside its ledger, and a ledger gone after a staff job closed, count as not read. POST /api/office/show/{terminal} ("Show in Herdr") runs `scripts/lanes.py focus <terminal> --json`
the same way; the page calls it only on his click. `POST /api/lanes/{key}/resume` can move Herdr's focus too.

GET /api/office/jobs/{name}/report (`read_job_report`) serves one job's whole report with its meta and verdicts,
read from its dispatch folder without following links, at most REPORT_CAP bytes. Its `unread` names `ledger` when the
verdicts could not be read in full, or the ledger is gone after a staff job closed, and `roster` when the staff list
could not be read, or is gone from beside its ledger. The route masks secrets on a copy.
"""

from __future__ import annotations

import codecs
import functools
import hashlib
import importlib.util
import json
import logging
import os
import re
import stat
import subprocess
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, Iterable, ParamSpec, TypeVar

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import approval_risks
from .background_agents import background_label
from .lane_actions import output_end, without_key

logger = logging.getLogger(__name__)

P = ParamSpec("P")
R = TypeVar("R")

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "company.py"
LANES_SCRIPT = SCRIPT.with_name("lanes.py")
TIMEOUT_S = 30.0
FIRE_TIMEOUT_S = 300.0  # fire with stop_live: company.py closes the jobs one after the other, each for 60 s at most
FIRE_CUT_OFF = ("They are most likely still on staff but paused, so they get no new jobs; `company.py roster` shows it. Jobs of "
                "theirs may still run. Firing them again is safe and finishes it.")
LANES_TIMEOUT_S = 20.0  # lanes.py: 4 s for herdr-app ls + 15 s for the do call
TERMINAL_RE = re.compile(r"^(?:[A-Za-z0-9_-]{1,32}/)?[A-Za-z0-9_-]{1,40}$")  # t1f, or machine/t1f (lanes.py's rule)
LANES_STATUS_BY_EXIT = {0: 200, 2: 404, 5: 503, 64: 400, 1: 502}
CHIEF_SEAT = "chief-of-staff"
CHIEF_PROFILE = "orchestrator"
CHAT_ACTIVE = ("starting", "running", "waiting_for_approval", "stopping")  # chat_runs.py's ACTIVE_STATUSES
HERMES = "hermes"
ACTIONS = ("fire", "pause", "resume")
VERDICTS = ("accept", "rework", "override")
CEO = "ceo"  # the Office's review buttons are the CEO's: company.py records his verdicts with by=ceo
SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,46}[a-z0-9])?$")
JOB_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
MAX_REASON = 500
STATUS_BY_EXIT = {0: 200, 2: 400, 3: 404, 4: 409}
GRACE_S = 30.0  # a one-shot job's terminal may not be listed yet in its first seconds
# Hermes stamps a running cron job's record with `fire_claim`, refreshes it every 60 s and counts it dead after this
# (cron/constants.py FIRE_CLAIM_TTL_SECONDS); mark_job_run clears it.
TICK_STALE_S = 300.0
TICK_SKEW_S = 60.0  # how far in the future a claim may be stamped and still be believed
TICK_WORKING = "Checking finished work"
TICK_UNKNOWN = "Tick state unknown"
SETUP_HINT = "No company yet. Name your business to open your Office."
MAX_NAME = 60  # company.py's rule too: 1 to 60 characters after trimming, no control characters
NAME_HINT = f"Give your business a name of 1 to {MAX_NAME} characters."
RECORD_HINT = "The record is started only when nothing has been recorded before; otherwise put the old ledger back."
FENCE_RE = re.compile(r"^( {0,3}(?:`{3,}|~{3,})[^\n]*\n?)", re.MULTILINE)  # a line that opens or closes a code block
REPORT_CAP = 200 * 1024  # GET /api/office/jobs/{name}/report serves at most this many bytes of a report
APPROVALS_TAIL = 256 * 1024  # how much of the end of approvals.jsonl is read for the reasons of open prompts
META_CAP = 256 * 1024  # a meta.json larger than this is not a dispatch job's
EVENT_TEXT = {
    "fired": "{name} was let go: {reason}",
    "hired": "{name} joined as {title}",
    "paused": "{name} was paused",
    "resumed": "{name} is back at work",
}
VERDICT_TEXT = {"accept": "{name}'s job was accepted", "rework": "{name}'s job was sent back for rework",
                "override": "{name} was overruled on a job"}
REVIEWER_TEXT = {"accept": "{reviewer} accepted {name}'s job", "rework": "{reviewer} sent {name}'s job back for rework",
                 "override": "{reviewer} overruled {name} on a job"}
ESCALATED_TEXT = "{reviewer} escalated {name}'s job to the CEO: {escalate}"

_company: ModuleType | None = None


def company() -> ModuleType:
    """scripts/company.py as a module: the roster, ledger, job and scorecard readers live there, once."""
    global _company
    if _company is None:
        spec = importlib.util.spec_from_file_location("heartbeat_company", SCRIPT)
        assert spec is not None and spec.loader is not None, SCRIPT
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _company = module
    return _company


def read_once(build: Callable[P, R]) -> Callable[P, R]:
    """For a builder of a page that only reads: each job folder file and the ledger is read once per call
    (company.one_read), however many of the readers below ask."""
    @functools.wraps(build)
    def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
        with company().one_read():
            return build(*args, **kwargs)

    return wrapped


# --------------------------------------------------------------------------- read side

def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def _empty(generated: str, hint: str, *, can_start: bool) -> dict[str, Any]:
    """No company to show. `can_start`: the Office may offer "Start my company" (no org.json at all). Otherwise the
    roster could not be read, so what needs the CEO is unknown."""
    return {"configured": False, "generated_at": generated, "setup_hint": hint, "can_start": can_start, "company": None,
            "rules": {"judge_after": 10, "done_hours": 12}, "rooms": [], "staff": [], "vacancies": [], "alumni": [],
            "visitors": [], "events": [], "needs_you": [] if can_start else None, "chief_of_staff": None,
            "unread": [] if can_start else ["roster"], "record_missing": False}


def _herdr_rows(agents: dict[str, Any]) -> list[dict[str, Any]]:
    block = agents.get("herdr") if isinstance(agents, dict) else None
    rows = block.get("agents") if isinstance(block, dict) else None
    return [r for r in rows if isinstance(r, dict) and r.get("id")] if isinstance(rows, list) else []


def _live(row: dict[str, Any] | None) -> dict[str, Any] | None:
    return row if row is not None and row.get("lifecycle") != "finished" else None


def viewer_terminals(jobs: Iterable[dict[str, Any]], rows: list[dict[str, Any]]) -> set[str]:
    """The Herdr rows that are a session job's viewer tab (`hc attach` on the job's terminal): the same run, not a
    second one. Only while the job is not closed, its own terminal is found (by its name, else, for a Herdr tab, by the
    tab's terminal) and the viewer's address runs hc, as the address may since have gone to another terminal."""
    names = {str(r.get("name")) for r in rows if r.get("name")}
    ids = {str(r["id"]) for r in rows}
    hc = {str(r["id"]) for r in rows if (r.get("program") or r.get("kind")) == "hc"}
    found: set[str] = set()
    for job in jobs:
        viewer = job.get("viewer_tab")
        if job.get("closed_at") or not isinstance(viewer, dict) or str(viewer.get("terminal")) not in hc:
            continue
        if str(job.get("name")) in names or (isinstance(job.get("tab"), dict) and str(job.get("address")) in ids):
            found.add(str(viewer.get("terminal")))
    return found


def _read_regular(name: str | Path, cap: int, *, folder: int | None = None) -> tuple[bytes, os.stat_result] | None:
    """Up to `cap` + 1 bytes of a regular file (`name` inside the opened `folder`, when given), never through a link
    and never waiting on a FIFO; None when it is missing, a link, not a regular file, or reading it fails."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):  # before fdopen, which refuses a folder
            return None
        with os.fdopen(fd, "rb", closefd=False) as fh:
            return fh.read(cap + 1), info
    except OSError:
        return None
    finally:
        os.close(fd)


def _is_there(name: str | Path, folder: int | None = None) -> bool:
    """Whether anything is at `name` (inside the opened `folder`, when given); in doubt it is."""
    try:
        os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def _head_line(text: str, limit: int) -> str | None:
    """The first non-blank line without its heading marks, cut at `limit` characters (with …); None when blank."""
    for line in text.splitlines():
        if line.strip():
            head = line.strip().lstrip("#").strip()
            return head[:limit] + ("…" if len(head) > limit else "")
    return None


def _first_line(path: Path, limit: int = 160) -> str | None:
    """The desk's line from a job file (report.md, last.md, task.md): a link or a FIFO reads as no file."""
    found = _read_regular(path, 8192)
    return _head_line(found[0][:8192].decode("utf-8", "replace"), limit) if found is not None else None


def _report_line(path: Path) -> str | None:
    """`_first_line` of a report with its secrets masked. Masking comes first: a secret cut in half, or parted from the
    next line that gives it away, would no longer be found."""
    from .sources.hermes import masked

    found = _read_regular(path, 8192)
    text = found[0][:8192].decode("utf-8", "replace") if found is not None else ""
    return _head_line(masked(text), 160) if text.strip() else None


def _not_read(path: Path) -> bool:
    """Something is at `path` and it cannot be read."""
    there = _is_there(path)  # asked first, so that a file just written is not one
    return there and _read_regular(path, 0) is None


def _shown(text: str | None, blocked_kind: str | None = None) -> str | None:
    """A text of the Office with secrets masked. Give `blocked_kind` only for a desk's `activity`: a permission prompt
    stays as it is there, because the page sends it back as `expect`, and approve.py answers only the prompt the
    terminal shows."""
    from .sources.hermes import masked

    return masked(text) if text and blocked_kind != "permission" else text


def _task_title(job: dict[str, Any]) -> str:
    title = job.get("task")
    if isinstance(title, str) and title.strip():
        return title.strip()[:200]
    return (_first_line(Path(job.get("dir", "")) / "task.md", 200) or "") if job.get("dir") else ""


def _shown_task(job: dict[str, Any], task: str, names: dict[str, str]) -> str:
    """`task` of `job`, or what stands in for it when it is a person's name (board_jobs.shown_title)."""
    from .board_jobs import shown_title  # board_jobs.py imports this module

    return shown_title(Path(job.get("dir", "")), job, task, names)


def _roster_names(company_dir: Path | None) -> tuple[dict[str, str], bool, str | None]:
    """slug -> name of everyone on staff or formerly, whether the roster could not be read, and the Chief of Staff's
    slug (None when it was not read, or the seat is empty)."""
    if company_dir is None:
        return {}, False, None
    co = company()
    try:
        org = co.load_org(company_dir)
        if org is None:  # beside a ledger, the roster is gone: a company that does not exist yet has neither
            from .runs import absent  # runs.py imports this module

            return {}, not absent(company_dir / "ledger.jsonl"), None
        people = [*org["alumni"], *co.roster(org)["staff"]]
        names = {p["slug"]: p["name"] for p in people if isinstance(p, dict) and p.get("slug") and p.get("name")}
        return names, False, co.chief_slug(org)
    except Exception:  # noqa: BLE001 - a broken roster costs the names, not the report
        logger.warning("office: the roster could not be read", exc_info=True)
        return {}, True, None


def _tick_state(record: dict[str, Any] | None, now: float) -> str | None:
    """Master Control's tick from its cron record (today.read_tick_job): "working" while a run holds a fresh claim,
    "unknown" when the record cannot be read or the claim is dead or malformed, None when nothing is running. A dead
    claim on a paused or disabled job is ignored: no run will come to clear it."""
    if record is None:
        return "unknown"
    claim = record.get("fire_claim")
    if claim is None:
        return None
    at = company().parse_iso(claim.get("at")) if isinstance(claim, dict) else None
    if at is not None and -TICK_SKEW_S <= now - at < TICK_STALE_S:
        return "working"
    return None if not record.get("enabled", True) or record.get("paused_at") else "unknown"


def _restarted(job: dict[str, Any], sent_back: dict[str, Any], jobs: list[dict[str, Any]]) -> bool:
    """A later -fix or -rework round of a sent-back job was started after the send-back. A round that never launched
    (dispatch.py leaves its record with no address, or with an error) does not count."""
    from .today import _generation  # today.py imports this module

    co = company()
    base, round_ = _generation(str(job["name"]))
    since = co.parse_iso(sent_back.get("at"))
    if since is None:
        return False
    for other in jobs:
        other_base, other_round = _generation(str(other["name"]))
        launched = bool(other.get("address")) and not other.get("error")
        if launched and other_base == base and other_round > round_ and (co.parse_iso(other.get("started_at")) or 0.0) >= since:
            return True
    return False


def _shares_worktree(job: dict[str, Any], jobs: list[dict[str, Any]], reviews: dict[str, dict[str, Any]]) -> bool:
    """Another open staff job, not an `ask`, works in this job's folder: one merge cannot vouch for both."""
    co = company()
    cwd = job.get("cwd")
    return bool(cwd) and any(
        other["name"] != job["name"] and other.get("cwd") == cwd and other.get("employee") and other.get("mode") != "ask"
        and not other.get("closed_at")
        and not (other["name"] in reviews and co.review_stage(reviews[other["name"]]) == co.CLOSED)
        for other in jobs)


def _open_job(mine: list[dict[str, Any]], reviews: dict[str, dict[str, Any]], rows: dict[str, dict[str, Any]],
              done_hours: float, now: float, jobs: list[dict[str, Any]],
              merged: Callable[[dict[str, Any]], bool] | None) -> dict[str, Any] | None:
    """The newest job still running or stopped on a prompt; else the newest that still shows: not closed by dispatch
    or by a verdict, not merged, not sent back and since restarted, and not finished (or lost) too long ago. An
    escalated job stays until the CEO's verdict. In a folder another open job shares, a merge frees only a job that
    has its own verdict."""
    co = company()
    unsure = None  # the newest with an unread exit file whose live terminal has not ended its turn: maybe still at work
    for job in reversed(mine):  # a finished job must not hide one still at work
        last = reviews.get(job["name"])
        if job.get("exit") is not None or job.get("closed_at") or (last and co.review_stage(last) == co.CLOSED):
            continue
        view, live = _job_view(job, rows, now)
        if view["state"] in ("working", "blocked"):
            return job
        if view["state"] == "unknown" and live is not None and live.get("state") not in ("done", "idle", "error"):
            unsure = unsure or job
    if unsure is not None:
        return unsure
    for job in reversed(mine):  # list_jobs is oldest first
        last = reviews.get(job["name"])
        stage = co.review_stage(last) if last else None
        if stage == co.ESCALATED:
            return job
        if job.get("closed_at") or stage == co.CLOSED:
            continue
        if stage == co.SENT_BACK:
            if _restarted(job, last, jobs):
                continue
        elif merged is not None and merged(job) and (last or not _shares_worktree(job, jobs, reviews)):
            continue
        if job.get("exit") is not None:
            ended = co.parse_iso(job.get("finished_at"))
            if ended is not None and now - ended > done_hours * 3600:
                continue
            return job
        started = co.parse_iso(job.get("started_at"))
        if _live(rows.get(job["name"])) is None and started is not None and now - started > done_hours * 3600:
            continue
        return job
    return None


def _job_view(job: dict[str, Any], rows: dict[str, dict[str, Any]], now: float) -> tuple[dict[str, Any], dict[str, Any] | None]:
    live = _live(rows.get(job["name"]))
    if job.get("exit") is not None:
        state = "done" if job["exit"] == 0 else "error"
    elif live is not None:
        word = live.get("state")
        state = {"working": "working", "blocked": "blocked", "error": "error", "unknown": "working"}.get(str(word), "")
        if not state:  # idle or done: a session's turn is over; a one-shot run idles only while it starts
            state = "done" if job.get("mode") == "session" else "working"
    else:
        started = company().parse_iso(job.get("started_at"))
        state = "working" if started is not None and now - started < GRACE_S else "error"
    # how it ended is not known; a prompt on a live terminal still waits for an answer
    if job.get("exit") is None and state != "blocked" and _not_read(Path(job.get("dir", "")) / "exit"):
        state = "unknown"
    finished = job.get("finished_at") if (job.get("exit") is not None or job.get("closed_at")) else None
    view = {"name": job["name"], "runtime": job.get("runtime"), "mode": job.get("mode"), "project": job.get("project"),
            "lane": job.get("lane"), "task": _task_title(job), "started_at": job.get("started_at"), "finished_at": finished,
            "state": state, "agent_id": live["id"] if live else None, "terminal": live["id"] if live else None}
    return view, live


def _read_approvals(company_dir: Path) -> tuple[dict[str, dict[str, Any]], bool]:
    """Each job's newest line in approvals.jsonl (scripts/staff_approvals.py), from the end of the file, and whether
    anything there could not be read: the file, or a line of it. No log yet is neither."""
    newest: dict[str, dict[str, Any]] = {}
    try:
        with open(company_dir / "approvals.jsonl", "rb") as fh:
            start = max(0, fh.seek(0, os.SEEK_END) - APPROVALS_TAIL)
            fh.seek(start)
            lines = fh.read(APPROVALS_TAIL).splitlines()
    except FileNotFoundError:
        return newest, False
    except OSError:
        return newest, True
    damaged = False
    for index, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            event = json.loads(line.decode("utf-8"))
        except (ValueError, RecursionError):  # RecursionError: nested too deep
            event = None
        if not isinstance(event, dict):
            damaged = damaged or index > 0 or start == 0  # a tail may begin inside a line
        elif isinstance(event.get("job"), str):
            newest[event["job"]] = event
    return newest, damaged


def _escalations(company_dir: Path) -> dict[str, dict[str, Any]]:
    """Each job's newest readable line in the approvals log (`_read_approvals`)."""
    return _read_approvals(company_dir)[0]


def approvals_log_unread(company_dir: Path) -> bool:
    """approvals.jsonl is there and was not read in full: it cannot be opened, or a line of it is damaged."""
    return _read_approvals(company_dir)[1]


def _escalation(event: dict[str, Any] | None, activity: Any) -> str | None:
    """Why Avery left this very prompt to the CEO; None when her last decision was another one, or another prompt's."""
    if event is None or event.get("verdict") != "escalate" or not isinstance(activity, str) or not isinstance(event.get("reason"), str):
        return None
    return event["reason"] if event.get("prompt_sha256") == hashlib.sha256(activity.encode("utf-8", "replace")).hexdigest() else None


def _activity(job: dict[str, Any], view: dict[str, Any], live: dict[str, Any] | None) -> str | None:
    state = view["state"]
    if state in ("working", "blocked") and live is not None:
        lines = live.get("last_output") or []
        said = _shown(live.get("activity"), live.get("blocked_kind") if state == "blocked" else None)
        return said or live.get("status") or (_shown(lines[-1]) if lines else None)
    if state == "done":
        folder = Path(job.get("dir", ""))
        first = _report_line(folder / "report.md") or _report_line(folder / "last.md")
        if first:
            return f"Finished: {first}"
        if any(_not_read(folder / name) for name in ("report.md", "last.md")):
            return "Finished; the report could not be read"
        return "Finished; the report is in the job folder"
    if state == "unknown":  # only _job_view's unread exit file
        return "Its exit file could not be read, so how it ended is unknown"
    if state == "error":
        if job.get("exit") is not None:
            return f"Stopped with exit code {job['exit']}"
        return "Its terminal is gone without an exit code; the job folder keeps what it wrote"
    return None


def _review_view(org: dict[str, Any], job: dict[str, Any], last: dict[str, Any] | None,
                 names: dict[str, str]) -> dict[str, Any]:
    """Where a job stands in the review chain; `waiting_on` names who acts next (None: sent back, escalated, closed)."""
    co = company()
    reviewer, chief = co.reviewer_for(org, str(job["employee"])), co.chief_slug(org)
    stage = co.job_stage(last, reviewer, chief)
    # the builder took the Chief of Staff's seat after their lead accepted: nobody reviews their own job, so it is the CEO's
    if stage == co.AWAITING_AVERY and reviewer == co.CEO:
        stage = co.AWAITING_LEAD
    next_up = {co.AWAITING_LEAD: reviewer, co.AWAITING_AVERY: chief}.get(stage)
    waiting_on = "the CEO" if next_up == co.CEO else names.get(next_up, next_up) if next_up else None
    return {"stage": stage, "reviewer": reviewer, "waiting_on": waiting_on}


def _needs_you(reviews: dict[str, dict[str, Any]], jobs: dict[str, dict[str, Any]],
               names: dict[str, str]) -> list[dict[str, Any]]:
    """The jobs escalated to the CEO and not yet answered, oldest first. Nothing else is on his list."""
    co = company()
    items = []
    for name, last in reviews.items():
        if co.review_stage(last) != co.ESCALATED:
            continue
        job, slug, by = jobs.get(name, {}), str(last.get("slug")), co.review_author(last)
        items.append({"job": name, "slug": slug, "name": names.get(slug) or last.get("name") or slug,
                      "by": by, "by_name": names.get(by, by), "reason": _shown(last.get("escalate")) or "", "at": last.get("at"),
                      "task": _shown(_shown_task(job, _task_title(job), names)), "project": job.get("project")})
    return sorted(items, key=lambda item: co.parse_iso(item["at"]) or 0.0)


def pane_places(lanes_payload: Any) -> dict[str, dict[str, str | None]]:
    """Terminal address -> {project, lane} from the lanes join (GET /api/lanes' payload): a terminal in a lane's
    space (pinned, or named like the project) gets that lane and its project; a terminal in a space no lane owns
    gets none. Terminals the join does not list are left out (their place is unknown)."""
    places: dict[str, dict[str, str | None]] = {}
    if not isinstance(lanes_payload, dict):
        return places
    rows = lanes_payload.get("lanes")
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        for terminal in row.get("terminals") or []:
            address = terminal.get("address") if isinstance(terminal, dict) else None
            if isinstance(address, str) and address and address not in places:
                places[address] = {"project": row.get("project") or None, "lane": row.get("lane") or None}
    unmatched = lanes_payload.get("spaces_unmatched")
    for space in unmatched if isinstance(unmatched, list) else []:
        for terminal in (space.get("terminals") if isinstance(space, dict) else None) or []:
            address = terminal.get("address") if isinstance(terminal, dict) else None
            if isinstance(address, str) and address:
                places.setdefault(address, {"project": None, "lane": None})
    return places


def room_for(rooms: list[dict[str, Any]], project: str | None) -> str | None:
    """The room whose `projects` list holds the project (any case), first in the roster's order; else None."""
    if not project:
        return None
    key = str(project).casefold()
    for room in rooms:
        if isinstance(room, dict) and any(str(p).casefold() == key for p in room.get("projects") or []):
            return room.get("id")
    return None


def _chief(staff: list[dict[str, Any]]) -> str | None:
    """The Chief of Staff's slug: the chief-of-staff seat's holder, else whoever runs the orchestrator profile."""
    seat = next((p for p in staff if p.get("seat") == CHIEF_SEAT), None)
    if seat is None:
        seat = next((p for p in staff if p.get("agent_kind") == "profile" and p.get("agent_file") == CHIEF_PROFILE), None)
    return seat["slug"] if seat else None


def _where(space: str | None, tab: str | None) -> str:
    return f"{space} / {tab or 'main'}" if space else "Herdr"


def _chat_conversation(run: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "chat", "label": "Console chat", "state": "blocked" if run.get("status") == "waiting_for_approval" else "working",
            "activity": run.get("current") or None, "blocked_kind": None, "terminal": None, "run_id": run.get("run_id"),
            "session_id": run.get("session_id"), "project": None, "room": None, "space": None, "tab": None}


def _pane_conversation(visitor: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "herdr", "label": f"Hermes in {_where(visitor['space'], visitor['tab'])}", "state": visitor["state"],
            "activity": visitor["activity"], "blocked_kind": visitor["blocked_kind"], "terminal": visitor["terminal"], "run_id": None,
            "session_id": None, "project": visitor["project"], "room": visitor["room"], "space": visitor["space"], "tab": visitor["tab"]}


def _chief_desk(conversations: list[dict[str, Any]], busy: bool) -> tuple[str, str | None, dict[str, Any] | None] | None:
    """(status, activity, approval) from her conversations: one waiting on the CEO needs him, else one at work keeps
    her busy (the first in order: chat runs, then panes); the old busy flag still means at work. None: at rest."""
    waiting = next((c for c in conversations if c["state"] == "blocked"), None)
    if waiting is not None:
        if waiting["kind"] == "chat":
            return "blocked", "Waiting for your OK in the Console chat", None
        approval, said = None, _shown(waiting["activity"], waiting["blocked_kind"])
        if waiting["blocked_kind"]:
            # only Hermes panes are her conversations (_visitor)
            approval = {"terminal": waiting["terminal"], "kind": waiting["blocked_kind"],
                        "description": _shown(waiting["activity"]), "command": None,
                        "explain": approval_risks.explain_pane(waiting["activity"], waiting["blocked_kind"], HERMES)}
        return "blocked", said or f"Waiting for you in {_where(waiting['space'], waiting['tab'])}", approval
    working = next((c for c in conversations if c["state"] == "working"), None)
    if working is not None:
        if working["kind"] == "chat":
            return "working", _shown(working["activity"]) or "Turning the CEO's words into work", None
        return "working", _shown(working["activity"]) or f"Working in {_where(working['space'], working['tab'])}", None
    if busy:
        return "working", "Turning the CEO's words into work", None
    return None


def _visitor(row: dict[str, Any], job: dict[str, Any] | None, places: dict[str, dict[str, Any]], rooms: list[dict[str, Any]],
             chief: str | None, background: int = 0) -> dict[str, Any]:
    """A live agent no staff job explains: who started it, and where it belongs."""
    app = row.get("program") or row.get("kind") or None
    if job is not None:
        started_by, project = "chief_of_staff", job.get("project") or None
    else:
        started_by = "agent" if row.get("parent") else "you"
        project = (places.get(row["id"]) or {}).get("project")
    space, tab = row.get("workspace") or None, (row.get("tab") or None) if row.get("workspace") else None
    where = f" in {row['workspace']} / {row.get('tab') or 'main'}" if row.get("workspace") else ""
    conversation = started_by == "you" and app == HERMES and chief is not None
    state, activity = row.get("state") or "unknown", row.get("activity")
    if background and state in ("done", "idle", "unknown"):  # the turn ended but its background subagents still run
        state, activity = "working", background_label(background)
    return {"id": row["id"], "source": "herdr", "label": f"{row.get('program') or row.get('kind') or row.get('name') or 'agent'}{where}",
            "state": state, "activity": activity, "blocked_kind": row.get("blocked_kind"), "background_subagents": background,
            "terminal": row["id"], "app": app, "started_by": started_by, "project": project, "room": room_for(rooms, project),
            "space": space, "tab": tab, "conversation_of": chief if conversation else None}


def _events(ledger: list[dict[str, Any]], staff_jobs: list[dict[str, Any]], names: dict[str, str], chief: str | None,
            limit: int = 20) -> list[dict[str, Any]]:
    """The ticker, newest first. `by` is who gave a verdict (ceo, cli, a staff slug; `unknown` for verdicts recorded
    before company.py named their author), and null for every other event. The Chief of Staff's own work is signed
    Master Control, as in the team feed; a hire or a pause still names the person."""
    co = company()
    at_work = {**names, chief: approval_risks.MASTER_CONTROL} if chief else names
    events: list[tuple[float, dict[str, Any]]] = []

    # a ledger event is worded, and so masked, only once it is known to be among the newest `limit`
    def worded(template: str, e: dict[str, Any], name: Any, reviewer: str | None) -> str:
        return template.format(name=name, reason=_shown(e.get("reason")) or "no reason given",
                               title=e.get("title") or "staff", reviewer=reviewer, escalate=_shown(e.get("escalate")))

    for e in ledger:
        kind, name = e.get("event"), e.get("name") or names.get(str(e.get("slug")), e.get("slug") or "Someone")
        if kind == "renamed":
            text = f"The company was renamed from {e.get('old_name') or 'its old name'} to {e.get('new_name') or 'a new name'}"
            events.append((co.parse_iso(e.get("at")) or 0.0, {"at": e.get("at"), "text": text, "slug": None, "by": None}))
            continue
        by, reviewer = None, None
        if kind == "reviewed":
            by = co.review_author(e)
            reviewer = at_work.get(by)  # a lead or Avery; None for ceo, cli and unknown
            if chief and e.get("slug") == chief:
                name = approval_risks.MASTER_CONTROL
            template = (REVIEWER_TEXT if reviewer else VERDICT_TEXT).get(str(e.get("verdict")))
            if reviewer and e.get("escalate"):
                template = ESCALATED_TEXT
        else:
            template = EVENT_TEXT.get(str(kind))
        if not template:
            continue
        text = functools.partial(worded, template, e, name, reviewer)
        events.append((co.parse_iso(e.get("at")) or 0.0, {"at": e.get("at"), "text": text, "slug": e.get("slug"), "by": by}))
    for job in staff_jobs:
        name = at_work.get(str(job.get("employee")), str(job.get("employee")))
        where = job.get("project") or "a job"
        if job.get("started_at"):
            events.append((co.parse_iso(job["started_at"]) or 0.0,
                           {"at": job["started_at"], "text": f"{name} started a job on {where}", "slug": job.get("employee"), "by": None}))
        if job.get("exit") is not None and job.get("finished_at"):
            text = f"{name} finished a job on {where}" if job["exit"] == 0 else f"{name}'s job on {where} stopped with an error"
            events.append((co.parse_iso(job["finished_at"]) or 0.0,
                           {"at": job["finished_at"], "text": text, "slug": job.get("employee"), "by": None}))
    events.sort(key=lambda pair: pair[0], reverse=True)
    return [{**e, "text": e["text"]()} if callable(e["text"]) else e for _ts, e in events[:limit]]


@read_once
def build_office(company_dir: Path, dispatch_dir: Path, agents: dict[str, Any], *, orchestrator_busy: bool = False,
                 chat_runs: list[dict[str, Any]] | None = None, places: dict[str, dict[str, Any]] | None = None,
                 now: float | None = None, background: dict[str, int] | None = None,
                 tick_job: dict[str, Any] | None = {},  # noqa: B006 - only read; None means unreadable
                 merged: Callable[[dict[str, Any]], bool] | None = None) -> dict[str, Any]:
    """The Office document. `chat_runs` = the Console's chat runs (chat_runs.py summaries; the active ones are her
    Console chats); `places` = `pane_places(<the lanes join>)`, where each Herdr pane belongs; `background` =
    terminal -> running background subagents (background_agents.background_counts), which keeps a pane whose turn
    ended `working` until they finish; `tick_job` = Master Control's cron record (today.read_tick_job), which puts
    the Chief of Staff to work while it runs; `merged` says whether a job's work is on main."""
    co = company()
    now = time.time() if now is None else now
    generated = _iso(now)
    try:
        org = co.load_org(company_dir)
    except co.Problem as exc:
        return _empty(generated, f"The company roster could not be read: {exc.message}", can_start=False)
    if org is None:
        if (company_dir / "ledger.jsonl").exists():  # there was a company: its roster is gone, not never made
            return _empty(generated, "The company roster could not be read: org.json is missing, but the company's "
                                     "ledger is still there.", can_start=False)
        return _empty(generated, SETUP_HINT, can_start=True)
    places = places or {}
    rules = {"judge_after": int(org["rules"].get("judge_after", 10)), "done_hours": float(org["rules"].get("done_hours", 12))}
    jobs = co.list_jobs(dispatch_dir)
    ledger, ledger_problem = co.scan_ledger(company_dir)
    ledger_problem = ledger_problem or co.missing_ledger(company_dir, jobs)
    reviews = co.latest_reviews(ledger)
    escalations = _escalations(company_dir)
    rows = _herdr_rows(agents)
    by_name = {str(r.get("name")): r for r in rows if r.get("name")}
    by_id = {str(r["id"]): r for r in rows}
    roster = co.roster(org)
    rooms_in = [r for r in org["rooms"] if isinstance(r, dict)]
    chief = _chief(roster["staff"])

    # every job's terminal: by its name (a background terminal), else, for a Herdr tab, by the tab's terminal
    job_rows: dict[str, dict[str, Any]] = {}
    job_of_terminal: dict[str, dict[str, Any]] = {}
    for job in jobs:
        row = by_name.get(str(job["name"]))
        if row is None and isinstance(job.get("tab"), dict) and job.get("address"):
            row = by_id.get(str(job["address"]))
        if row is not None:
            job_rows[job["name"]] = row
            job_of_terminal[str(row["id"])] = job
    staff_jobs = [j for j in jobs if j.get("employee")]
    job_by_name = {str(j["name"]): j for j in jobs}

    viewers = viewer_terminals(jobs, rows)
    visitors = []
    for r in rows:
        job = job_of_terminal.get(str(r["id"])) or job_by_name.get(str(r.get("name")))
        if (job is not None and job.get("employee")) or r.get("role", "agent") != "agent" or _live(r) is None:
            continue
        if str(r["id"]) in viewers:
            continue
        visitors.append(_visitor(r, job, places, rooms_in, chief, (background or {}).get(str(r["id"]), 0)))
    conversations = [_chat_conversation(run) for run in chat_runs or []
                     if isinstance(run, dict) and (run.get("status") in CHAT_ACTIVE)]
    conversations += [_pane_conversation(v) for v in visitors if v["conversation_of"]]

    names = {a["slug"]: a["name"] for a in org["alumni"] if isinstance(a, dict) and a.get("slug")}
    names |= {s["slug"]: s["name"] for s in roster["staff"]}

    staff: list[dict[str, Any]] = []
    verdicts = co.reviews_by_job(ledger)
    for person in roster["staff"]:
        slug = person["slug"]
        mine = [j for j in staff_jobs if j.get("employee") == slug]
        job = _open_job(mine, reviews, job_rows, rules["done_hours"], now, jobs, merged)
        view, live, activity, approval = None, None, None, None
        if job is not None:
            view, live = _job_view(job, job_rows, now)
            view["task"] = _shown(_shown_task(job, view["task"], names))
            view |= _review_view(org, job, reviews.get(job["name"]), names)
            activity = _activity(job, view, live)
            if view["state"] == "blocked" and live is not None and live.get("blocked_kind"):
                approval = {"terminal": live["id"], "kind": live["blocked_kind"],
                            "description": _shown(live.get("activity")) or live.get("status"), "command": None,
                            "explain": approval_risks.explain_pane(live.get("activity"), live["blocked_kind"], live.get("program"),
                                                                   f"{person['name']} and any other agent sharing the same settings")}
                why = _escalation(escalations.get(str(job["name"])), live.get("activity"))
                if why:
                    approval["escalation"] = _shown(why)
        status = view["state"] if view is not None else "idle"
        is_chief = slug == chief
        if view is None and (is_chief or (person.get("agent_kind") == "profile" and orchestrator_busy)):
            desk = _chief_desk(conversations if is_chief else [], orchestrator_busy)
            if desk is not None:
                status, activity, approval = desk
        if is_chief and person.get("status") != "paused":
            tick = _tick_state(tick_job, now)
            if tick == "working" and status in ("idle", "done"):
                status, activity = tick, TICK_WORKING
            elif tick == "unknown" and status == "idle":
                status, activity = tick, TICK_UNKNOWN
        if person.get("status") == "paused":
            # a permission prompt too: nothing is answered from a paused desk, so nothing is sent back
            status, activity = "paused", _shown(activity) or "Paused by the CEO"
        card = co.scorecard(slug, jobs, ledger, rules["judge_after"], verdicts=verdicts)
        if view is not None and view["state"] == "blocked" and job is not None and not job.get("blocked_seen"):
            card["blocked"] += 1  # stuck right now counts, before dispatch.py has noticed it
            card["blocked_rate"] = round(card["blocked"] / card["jobs_started"], 2) if card["jobs_started"] else None
        staff.append({**person, "status": status, "activity": activity, "job": view, "approval": approval, "scorecard": card,
                      # masked only here: her desk above needs a permission prompt as it is, these rows are never sent back
                      "conversations": [{**c, "activity": _shown(c["activity"])} for c in conversations] if is_chief else []})
    holders = {s["seat"]: s["slug"] for s in staff}
    rooms = [{"id": r.get("id"), "name": r.get("name"), "kind": r.get("kind"), "description": r.get("description") or "",
              "head": holders.get(r.get("head_seat") or ""), "head_seat": r.get("head_seat"),
              "projects": list(r.get("projects") or []), "serves_all": bool(r.get("serves_all"))} for r in rooms_in]
    alumni = [{"slug": a.get("slug"), "name": a.get("name"), "title": a.get("title"), "seat": a.get("seat"),
               "agent_file": a.get("agent"), "left_at": a.get("left_at"), "reason": _shown(a.get("reason")),
               "rehired_at": a.get("rehired_at")} for a in org["alumni"] if isinstance(a, dict)]
    from .board_jobs import _unreadable_jobs  # board_jobs.py imports this module

    unread = [source for source, failed in (("ledger", ledger_problem), ("dispatch", _unreadable_jobs(dispatch_dir)),
                                            ("approvals log", approvals_log_unread(company_dir))) if failed]
    if ledger_problem:
        logger.warning("office: %s", ledger_problem)
    waiting = _needs_you(reviews, job_by_name, names)
    visitors = [{**v, "activity": _shown(v["activity"])} for v in visitors]
    return {"configured": True, "generated_at": generated, "setup_hint": None, "company": org.get("company"), "rules": rules,
            "rooms": rooms, "staff": staff, "vacancies": roster["vacancies"], "alumni": alumni, "visitors": visitors,
            "events": _events(ledger, staff_jobs, names, chief),
            # what a damaged ledger still says is listed; finding nothing in one is not "nothing to decide"
            "needs_you": None if ledger_problem and not waiting else waiting, "chief_of_staff": chief, "unread": unread,
            # only the CEO knows whether a missing record was lost, unless the next change made here may start it
            "record_missing": co.nothing_recorded(company_dir / "ledger.jsonl") and not co.never_recorded(org, dispatch_dir)}


# --------------------------------------------------------------------------- one job's whole report

def _report_names(meta: dict[str, Any]) -> tuple[str, str]:
    """Where a job's report is, first choice first: dispatch.py's report_file rule (a one-shot codex run's last message
    in last.md, else the captured output in report.md), then the other file."""
    if meta.get("runtime") == "codex" and meta.get("mode") != "session":
        return ("last.md", "report.md")
    return ("report.md", "last.md")


def _job_reviews(company_dir: Path | None, dispatch_dir: Path, name: str) -> tuple[list[dict[str, Any]], list[str]]:
    """The verdicts on one job, oldest first, with who gave each (`unknown` before company.py recorded it), and
    ``["ledger"]`` when the ledger was not read in full, or is gone after a staff job closed, so that no verdicts is
    not taken for none given."""
    if company_dir is None:
        return [], []
    co = company()
    events, problem = co.scan_ledger(company_dir)
    problem = problem or co.missing_ledger(company_dir, co.list_jobs(dispatch_dir))
    if problem:
        logger.warning("office: %s", problem)
    rows = [{"at": e.get("at"), "verdict": e.get("verdict"), "by": co.review_author(e), "note": e.get("note"),
             **({"escalate": e["escalate"]} if e.get("escalate") else {})}
            for e in events
            if e.get("event") == "reviewed" and e.get("job") == name and e.get("verdict") in VERDICTS]
    return rows, ["ledger"] if problem else []


def read_job_report(dispatch_dir: Path, name: str, company_dir: Path | None = None) -> dict[str, Any] | None:
    """One dispatch job's whole report and its meta (GET /api/office/jobs/{name}/report), or None when `name` is not a
    job of `dispatch_dir`: not a job name, no folder of that name directly inside it (a link is not one), or a
    meta.json that does not name it (dispatch.py's rule). Every file is read through the opened folder without
    following links; the report stops at REPORT_CAP bytes (`truncated`), never inside a character. `status` comes
    from the folder alone: done or error (the exit code), closed, or running. An exit or report file that is there and was
    not read is named in `unread` ("exit", "report"). The chat gateway's key is taken out of every text; raises
    tool_calls.RedactionUnavailable when it cannot be read."""
    from . import tool_calls  # here, because tool_calls imports this module

    if not JOB_RE.match(name or ""):
        return None
    try:
        folder = os.open(Path(dispatch_dir) / name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        found = _read_regular("meta.json", META_CAP, folder=folder)
        try:
            meta = json.loads(found[0]) if found is not None and len(found[0]) <= META_CAP else None
        except (ValueError, RecursionError):  # RecursionError: nested too deep
            meta = None
        if not isinstance(meta, dict) or meta.get("name") != name:
            return None
        exit_code, finished = None, meta.get("closed_at")  # company.list_jobs' rule
        lost: list[str] = []  # there and not read; asked before each read, so that a file just written is not one
        there = _is_there("exit", folder)
        ended = _read_regular("exit", 64, folder=folder)
        if ended is None and there:
            lost.append("exit")
        if ended is not None:
            try:
                exit_code, finished = int(ended[0].decode("ascii", "replace").strip()), _iso(ended[1].st_mtime)
            except ValueError:
                pass
        title = meta.get("task").strip()[:200] if isinstance(meta.get("task"), str) and meta["task"].strip() else None
        if title is None:
            task = _read_regular("task.md", 8192, folder=folder)
            title = (_head_line(task[0][:8192].decode("utf-8", "replace"), 200) if task is not None else None) or ""
        report = None
        for filename in _report_names(meta):
            there = _is_there(filename, folder)
            found = _read_regular(filename, REPORT_CAP, folder=folder)
            if found is None and there and "report" not in lost:
                lost.append("report")
            if found is not None and found[0].strip():
                report = (filename, *found)
                break
    finally:
        os.close(folder)
    text, truncated = None, False
    if report is not None:
        data = report[1]
        truncated = len(data) > REPORT_CAP
        text = codecs.getincrementaldecoder("utf-8")(errors="replace").decode(data[:REPORT_CAP], final=not truncated)
    if exit_code is not None:
        status = "done" if exit_code == 0 else "error"
    else:
        status = "closed" if meta.get("closed_at") else "running"
    reviews, unread = _job_reviews(company_dir, dispatch_dir, name)
    unread = [*lost, *unread]
    names, roster_unread, chief = _roster_names(company_dir)
    # the page signs these Master Control
    reviews = [{**row, "by_chief": True} if chief and row["by"] == chief else row for row in reviews]
    title = _shown_task({**meta, "dir": str(Path(dispatch_dir) / name)}, title, names)
    if roster_unread:
        unread = [*unread, "roster"]
    return tool_calls.without_gateway_key({
        "generated_at": _iso(time.time()), "name": name, "employee": meta.get("employee") or None,
        "project": meta.get("project") or None, "lane": meta.get("lane") or None, "runtime": meta.get("runtime") or None,
        "mode": meta.get("mode") or None, "task": title, "status": status, "exit": exit_code,
        "started_at": meta.get("started_at"), "finished_at": finished, "report": text,
        "report_file": report[0] if report else None, "report_bytes": report[2].st_size if report else None,
        "truncated": truncated, "reviews": reviews, "unread": unread})


def _masked_job(found: dict[str, Any]) -> dict[str, Any]:
    """A copy of read_job_report's answer for the page, with other secrets masked as in GET /api/tool-calls. Not in
    read_job_report: the feed reads the staff message from the text as written, and masks what it takes from it."""
    from . import tool_calls
    from .sources.hermes import masked

    tool_calls._redactor()  # first: `masked` would only withhold each text
    reviews = [{**row, **{key: masked(row[key]) for key in ("note", "escalate") if row.get(key)}} for row in found["reviews"]]
    return {**found, "task": masked(found["task"]), "report": _masked_report(found["report"] or "") or None, "reviews": reviews}


def _masked_report(text: str) -> str:
    """A report with its secrets masked. The staff message in it is masked as JSON: a rule that hides the rest of a line
    would take the closing quotes along, and the page could no longer read the message."""
    shown: list[str] = []
    plain: list[str] = []
    parts = FENCE_RE.split(text)  # every second part is a fence's line
    for at, part in enumerate(parts):
        labelled = at > 0 and at % 2 == 0 and parts[at - 1].strip().lstrip("`~").split()[:1] == ["heartbeat-message"]
        message = _masked_message(part) if labelled else None
        if message is None:
            plain.append(part)
        else:
            shown += [_masked_text("".join(plain)), message]
            plain = []
    return "".join([*shown, _masked_text("".join(plain))])


def _masked_message(text: str) -> str | None:
    """A JSON object with its texts masked, as it was when nothing in it is hidden; None when it is not one, or names a
    key twice (read as JSON, one of the two would vanish)."""
    from . import tool_calls

    def once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        if len(dict(pairs)) != len(pairs):
            raise ValueError("a key appears twice")
        return dict(pairs)

    try:
        data = json.loads(text, object_pairs_hook=once)
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    hidden = tool_calls._mask_value(data)
    return text if hidden == data else json.dumps(hidden, indent=2) + "\n"


def _masked_text(text: str) -> str:
    """tool_calls._mask for a text of any length: it leaves out the middle of a long one, so that gets pieces, cut at a
    blank line, else at a line's end or a space. A private key is hidden first, as it may be longer than a piece."""
    from . import tool_calls

    text, size = tool_calls._PRIVATE_KEY.sub(tool_calls.HIDDEN, text), 2 * tool_calls.CLIP
    shown: list[str] = []
    while len(text) > size:
        cut = next((at + 1 for mark in ("\n\n", "\n", " ") if (at := text.rfind(mark, 0, size)) > 0), size)
        shown.append(tool_calls._mask(text[:cut]))
        text = text[cut:]
    return "".join([*shown, tool_calls._mask(text)])


# --------------------------------------------------------------------------- action side

Runner = Callable[[list[str], float, dict[str, str]], "subprocess.CompletedProcess[str]"]


class StaffRequest(BaseModel):
    reason: str | None = None
    stop_live: bool = False
    note: str | None = None


class ReviewRequest(BaseModel):
    verdict: str | None = None
    note: str | None = None


def run_company_script(args: list[str], timeout: float, env: dict[str, str]) -> "subprocess.CompletedProcess[str]":
    """``scripts/company.py <args>`` with this interpreter (stdlib only), output captured."""
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=timeout,
                          stdin=subprocess.DEVNULL, check=False, env=env)


def get_runner() -> Runner:
    return run_company_script


def run_lanes_script(args: list[str], timeout: float, env: dict[str, str]) -> "subprocess.CompletedProcess[str]":
    """``scripts/lanes.py <args>`` with this interpreter (stdlib only), output captured."""
    return subprocess.run([sys.executable, str(LANES_SCRIPT), *args], capture_output=True, text=True, timeout=timeout,
                          stdin=subprocess.DEVNULL, check=False, env=env)


def get_lanes_runner() -> Runner:
    """Dependency: how "Show in Herdr" runs lanes.py (tests override it)."""
    return run_lanes_script


def _answer(slug: str | None, action: str, message: str, reason: str, status: int) -> JSONResponse:
    return JSONResponse({"ok": False, "slug": slug, "action": action, "message": message, "error": message, "reason": reason},
                        status_code=status)


def _script_result(stdout: str) -> dict[str, Any] | None:
    for line in reversed([line for line in (stdout or "").splitlines() if line.strip()]):
        try:
            value = json.loads(line)
        except ValueError:
            continue
        return value if isinstance(value, dict) else None
    return None


async def _run(request: Request, args: list[str], slug: str | None, action: str, runner: Runner, *,
               force_action: bool = False, timeout: float = TIMEOUT_S, cut_off: str = "; check `company.py roster`") -> JSONResponse:
    settings = request.app.state.settings
    env = {**os.environ, "HEARTBEAT_COMPANY_DIR": str(settings.company_dir), "HEARTBEAT_DISPATCH_DIR": str(settings.dispatch_dir),
           company().RECORD_AUTO: "1"}  # with the Office's own folders, company.py may start a record by itself
    try:
        done = await run_in_threadpool(runner, args, timeout, env)
    except subprocess.TimeoutExpired:
        return _answer(slug, action, f"company.py did not finish within {timeout:g} s{cut_off}", "timeout", 504)
    except OSError as exc:
        return _answer(slug, action, f"could not run company.py: {exc}", "script_error", 502)
    result = _script_result(done.stdout)
    if result is None:
        detail = output_end(done.stderr or done.stdout or "")
        return _answer(slug, action, f"company.py gave no result (exit {done.returncode}): {detail}", "script_error", 502)
    result.setdefault("slug", slug)
    if force_action:
        result["action"] = action  # the Office's own word for the button (company.py says init)
    result.setdefault("action", action)
    for key in ("ok", "message", "error", "reason"):
        result.setdefault(key, None)
    if not result.get("message"):
        result["message"] = result.get("error") or ("Done." if done.returncode == 0 else f"company.py stopped with exit code {done.returncode}.")
    return JSONResponse(without_key(result), status_code=STATUS_BY_EXIT.get(done.returncode, 502))


router = APIRouter()


class CompanyNameBody(BaseModel):
    name: Any = None


def business_name(raw: Any) -> str | None:
    """The name as company.py will keep it (spaces squeezed), or None when it is not 1 to 60 characters of text."""
    if not isinstance(raw, str) or any(unicodedata.category(ch) == "Cc" for ch in raw):
        return None
    name = " ".join(raw.split())
    return name if 0 < len(name) <= MAX_NAME else None


@router.post("/api/office/company")
async def start_company(request: Request, body: CompanyNameBody | None = None, runner: Runner = Depends(get_runner)) -> JSONResponse:
    """"Start my company": company.py init --name <name> (it refuses when a company exists)."""
    name = business_name((body or CompanyNameBody()).name)
    if name is None:
        return _answer(None, "start", NAME_HINT, "usage", 400)
    return await _run(request, ["init", f"--name={name}", "--json"], None, "start", runner, force_action=True)


@router.post("/api/office/company/rename")
async def rename_company(request: Request, body: CompanyNameBody | None = None, runner: Runner = Depends(get_runner)) -> JSONResponse:
    """"Rename": company.py rename --name <name>."""
    name = business_name((body or CompanyNameBody()).name)
    if name is None:
        return _answer(None, "rename", NAME_HINT, "usage", 400)
    return await _run(request, ["rename", f"--name={name}", "--json"], None, "rename", runner, force_action=True)


class RecordBody(BaseModel):
    recorded_before: Any = None


@router.post("/api/office/company/record")
async def start_record(request: Request, body: RecordBody | None = None, runner: Runner = Depends(get_runner)) -> JSONResponse:
    """"No, start the record": company.py found. Only on the CEO's plain no to "Has your company recorded anything
    before?"; guard.py lets only his page send it."""
    if body is None or body.recorded_before is not False:
        return _answer(None, "found", RECORD_HINT, "usage", 400)
    return await _run(request, ["found", "--json"], None, "found", runner)


@router.post("/api/office/staff/{slug}/{action}")
async def staff_action(slug: str, action: str, request: Request, body: StaffRequest | None = None,
                       runner: Runner = Depends(get_runner)) -> JSONResponse:
    if action not in ACTIONS:
        return _answer(slug, action, f"there is no {action!r} button: use fire, pause or resume", "unknown", 404)
    if not SLUG_RE.match(slug):
        return _answer(slug, action, f"{slug!r} is not a staff name", "usage", 400)
    body = body or StaffRequest()
    if action == "fire":
        reason = " ".join((body.reason or "").split())
        if not reason or len(reason) > MAX_REASON:
            return _answer(slug, action, f"Say why, in 1 to {MAX_REASON} characters.", "usage", 400)
        args = ["fire", slug, f"--reason={reason}", *(["--stop-live"] if body.stop_live else []), "--json"]
        return await _run(request, args, slug, action, runner, timeout=FIRE_TIMEOUT_S if body.stop_live else TIMEOUT_S,
                          cut_off=f". {FIRE_CUT_OFF}")
    elif action == "pause":
        note = " ".join((body.note or "").split())[:MAX_REASON]
        args = ["pause", slug, *([f"--note={note}"] if note else []), "--json"]
    else:
        args = ["resume", slug, "--json"]
    return await _run(request, args, slug, action, runner)


def _show_answer(terminal: str, message: str, reason: str, status: int) -> JSONResponse:
    return JSONResponse({"ok": False, "terminal": terminal, "action": None, "message": message, "error": message, "reason": reason},
                        status_code=status)


# what the CEO reads when the helper behind "Show in Herdr" breaks (the details go to the Console's log)
SHOW_BROKEN = "Herdr could not be asked just now. Try again in a moment; if it keeps happening, restart the Console."


@router.post("/api/office/show/{terminal:path}")
async def show_in_herdr(terminal: str, request: Request, runner: Runner = Depends(get_lanes_runner)) -> JSONResponse:
    """"Show in Herdr": bring one terminal into view in the Herdr window (scripts/lanes.py focus). Only on a click."""
    if not TERMINAL_RE.match(terminal):
        return _show_answer(terminal, "That is not something Herdr can show.", "usage", 400)
    settings = request.app.state.settings
    env = dict(os.environ)
    if settings.herdr_app_bin:
        env["HERDR_APP_BIN"] = str(settings.herdr_app_bin)
    try:
        done = await run_in_threadpool(runner, ["focus", terminal, "--json"], LANES_TIMEOUT_S, env)
    except subprocess.TimeoutExpired:
        return _show_answer(terminal, f"Herdr did not answer within {LANES_TIMEOUT_S:g} seconds; look at the Herdr window.", "timeout", 504)
    except OSError as exc:
        logger.warning("office: could not run lanes.py focus %s: %s", terminal, exc)
        return _show_answer(terminal, SHOW_BROKEN, "script_error", 502)
    result = _script_result(done.stdout)
    if result is None:
        detail = output_end(done.stderr or done.stdout or "")
        logger.warning("office: lanes.py focus %s gave no result (exit %s): %s", terminal, done.returncode, detail)
        return _show_answer(terminal, SHOW_BROKEN, "script_error", 502)
    result.setdefault("terminal", terminal)
    for key in ("ok", "action", "message", "error", "reason"):
        result.setdefault(key, None)
    if not result.get("message"):
        result["message"] = result.get("error") or "Herdr did not say what happened."
    return JSONResponse(without_key(result), status_code=LANES_STATUS_BY_EXIT.get(done.returncode, 502))


@router.post("/api/office/jobs/{name}/review")
async def review_job(name: str, request: Request, body: ReviewRequest | None = None,
                     runner: Runner = Depends(get_runner)) -> JSONResponse:
    body = body or ReviewRequest()
    if not JOB_RE.match(name):
        return _answer(None, "review", f"{name!r} is not a job name", "usage", 400)
    if body.verdict not in VERDICTS:
        return _answer(None, "review", f"the verdict is one of {', '.join(VERDICTS)}", "usage", 400)
    note = " ".join((body.note or "").split())[:MAX_REASON]
    args = ["review", name, body.verdict, f"--by={CEO}", *([f"--note={note}"] if note else []), "--json"]
    return await _run(request, args, None, "review", runner)


def _report_refusal(name: str, message: str, reason: str, status: int) -> JSONResponse:
    return JSONResponse({"ok": False, "name": name[:64], "message": message, "error": message, "reason": reason}, status_code=status)


@router.get("/api/office/jobs/{name}/report")
def job_report(name: str, request: Request):
    """A job's whole report and its meta (read_job_report): the desk shows a report's first line, this the rest.
    Secrets are masked (_masked_job). 400 `usage` for a name that is not a job name; 404 `unknown` when the dispatch dir
    holds no such job; 503 when what must be hidden is not known."""
    from . import tool_calls  # here, because tool_calls imports this module

    if not JOB_RE.match(name):
        return _report_refusal(name, f"{name[:64]!r} is not a job name", "usage", 400)
    settings = request.app.state.settings
    try:
        found = read_job_report(settings.dispatch_dir, name, settings.company_dir)
        if found is None:
            return _report_refusal(name, f"no dispatch job is called {name}", "unknown", 404)
        return _masked_job(found)
    except tool_calls.RedactionUnavailable as exc:  # its text is "<what> not shown: <why>"
        return JSONResponse({"error": f"the report is not shown: {str(exc).partition(': ')[2]}"}, status_code=503)
